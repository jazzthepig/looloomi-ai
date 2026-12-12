#!/usr/bin/env python3
"""每一次部署自己量切换:换构建的那几秒里,有没有请求没人答(S-989)。

为什么不靠人去量:12-09 / 12-10 我手动掐点量了四次,三次没赶上 —— 构建有时 40 秒有时 20 分钟,切换只有几秒。
而 12-10 那次从 Railway 自己的请求日志看,切换前后 4 分半里线上**一个请求都没有**:没有流量的时候,
「没看到失败」什么都不说明。所以每次部署都由这里主动问:`scripts/wait_for_deploy.sh` 一开始就在后台起本脚本,
每秒问两条入口各一次,直到新构建上线后再多采 20 秒:

    edge    https://looloomi.ai/api/v1/livez            用户与 agent 走的路(Cloudflare Pages 转发 /api → 后端)
    direct  https://web-production-0cdf76.up.railway.app/livez   Mac 推送、执行主机走的路

`/livez` 的回答里带 `build`,所以每一次采样都知道是哪个构建答的。**没人答** = 连不上 / 超时 / 5xx(边缘替一个不在的进程回的 502 / 503 也算)。
旧构建没有这条路由时回的 404 是一个活着的进程答的,不算失败。

结果:`_reports/deploy_switch.jsonl` 每次切换追加一行(不进仓);逐次采样在 `_reports/deploy_switch_raw.tsv`(只留最近一次)。

    python3 scripts/deploy_switch.py --watch <sha> --stop-file <路径>     wait_for_deploy.sh 用
    python3 scripts/deploy_switch.py --last [N]                          最近 N 次切换各一行(默认 5)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Iterable, Optional

ROOT = Path(__file__).resolve().parents[1]
#: 三个环境变量只给测试用(本机起一个假服务,不碰线上):DEPLOY_SWITCH_DIR / DEPLOY_SWITCH_TARGETS / DEPLOY_SWITCH_TAIL_S。
REPORTS = Path(os.environ.get("DEPLOY_SWITCH_DIR") or ROOT / "_reports")
RECORD = REPORTS / "deploy_switch.jsonl"
RAW = REPORTS / "deploy_switch_raw.tsv"
DEFAULT_TARGETS: tuple[tuple[str, str], ...] = (
    ("edge", "https://looloomi.ai/api/v1/livez"),
    ("direct", "https://web-production-0cdf76.up.railway.app/livez"),
)


def targets_from(raw: str) -> tuple[tuple[str, str], ...]:
    """纯函数。`"edge=URL,direct=URL"` → ((名字, 地址), …);空串 ⇒ 默认的两条。"""
    pairs = tuple((n.strip(), u.strip()) for n, _, u in (item.partition("=") for item in raw.split(",")) if n.strip() and u.strip())
    return pairs or DEFAULT_TARGETS


TARGETS = targets_from(os.environ.get("DEPLOY_SWITCH_TARGETS", ""))
INTERVAL_S = 1.0
TIMEOUT_S = 4.0
TAIL_S = float(os.environ.get("DEPLOY_SWITCH_TAIL_S") or 20.0)
#: wait_for_deploy.sh 写进停止文件的那个词:目标构建已经上线。
LIVE = "live"
UA = "cometcloud-deploy-switch/1"

Row = tuple[float, str, int, float, str]          # (时刻, 入口, 状态码(0 = 没连上 / 超时), 用时秒, 答的构建前 8 位或 "")


# ── 纯函数 ────────────────────────────────────────────────────────────────────────────────────────

def unanswered(status: int) -> bool:
    """没人答:没连上 / 超时(0),或 5xx(应用自己的 500,或边缘替不在的进程回的 502 / 503 / 504)。"""
    return status == 0 or status >= 500


def switched(rows: Iterable[Row], want: str) -> bool:
    """这段采样里发生过切换:目标构建答过,而且在它第一次答之前有别的进程答过(构建不同,或旧版不报构建)。"""
    rows = sorted(rows)
    firsts = [t for t, _, s, _, b in rows if b == want and not unanswered(s)]
    if not firsts:
        return False
    return any(t < firsts[0] and b != want and not unanswered(s) for t, _, s, _, b in rows)


def summarize(rows: Iterable[Row], want: str) -> dict:
    """采样 → 一行结论。对输入次序不敏感(内部按时刻排)。

    每条入口:n / failed(没人答的次数)/ longest_unanswered_s(连续没人答的最长一段:从这段之前最后一次有人答,
    到这段之后第一次有人答,量的是「最多有多久没人接请求」;这段在采样尽头没结束就量到最后一次采样)/
    builds(按时间出现的构建序列,相邻相同的合并 —— 来回跳会留在序列里)/ first_new_at / last_old_at /
    both_s(新构建第一次答之后,旧构建还答了多久;0 = 一刀切)。"""
    rows = sorted(rows)
    out: dict = {"want": want, "switched": switched(rows, want), "n": len(rows), "failed": 0, "targets": {}}
    if rows:
        out["from"], out["to"] = round(rows[0][0], 3), round(rows[-1][0], 3)
    for name in sorted({r[1] for r in rows}):
        mine = [r for r in rows if r[1] == name]
        failed = [r for r in mine if unanswered(r[2])]
        longest, run_start, last_ok = 0.0, None, None
        for t, _, s, _, _ in mine:
            if unanswered(s):
                if run_start is None:
                    run_start = last_ok if last_ok is not None else t
                longest = max(longest, t - run_start)
            else:
                if run_start is not None:
                    longest = max(longest, t - run_start)
                run_start, last_ok = None, t
        builds: list[str] = []
        for _, _, s, _, b in mine:
            if not unanswered(s) and (not builds or builds[-1] != (b or "?")):
                builds.append(b or "?")
        new = [t for t, _, s, _, b in mine if b == want and not unanswered(s)]
        old = [t for t, _, s, _, b in mine if b != want and not unanswered(s)]
        out["targets"][name] = {
            "n": len(mine), "failed": len(failed),
            "failed_at": [[round(t, 3), s] for t, _, s, _, _ in failed[:20]],
            "longest_unanswered_s": round(longest, 3),
            "max_latency_s": round(max((r[3] for r in mine), default=0.0), 3),
            "builds": builds,
            "first_new_at": round(new[0], 3) if new else None,
            "last_old_at": round(old[-1], 3) if old else None,
            "both_s": round(max(0.0, old[-1] - new[0]), 3) if new and old else 0.0,
            # 12-12:20 次切换里 5 次 direct 有一问超时,其中 3 次发生在新构建第一次回答之前 40 – 190 秒(旧构建照常在答)——
            # 与切换无关,是那一问自己慢(> TIMEOUT_S)。分开数,别把它记在部署头上。
            # 「切换之前」= 它之后旧构建还答过、而新构建还没答过;落在最后一次旧回答与第一次新回答之间的,正是切换本身。
            "failed_before_switch": sum(1 for t, _, s, _, _ in failed if old and t < old[-1] and (not new or t < new[0])),
        }
        out["failed"] += len(failed)
    return out


def one_line(s: dict) -> str:
    """一行人话。"""
    if not s.get("switched"):
        return f"· 切换:这段采样里没有换构建({s.get('n', 0)} 次采样)"
    parts = []
    for name, t in s["targets"].items():
        pre = t.get("failed_before_switch") or 0
        parts.append(f"{name} {t['n']} 问 {t['failed']} 没人答"
                     + (f"(最长 {t['longest_unanswered_s']:.1f} 秒)" if t["failed"] else "")
                     + (f"(其中 {pre} 问在切换之前、旧构建照常答着 —— 与部署无关)" if pre else "")
                     + (f"、新旧同时在答 {t['both_s']:.1f} 秒" if t["both_s"] else ""))
    during = s["failed"] - sum((t.get("failed_before_switch") or 0) for t in s["targets"].values())
    mark = "✓" if during == 0 else "✗"
    return f"{mark} 切换到 {s['want']}:" + ";".join(parts)


# ── 采样 ──────────────────────────────────────────────────────────────────────────────────────────

def fetch(url: str, timeout: float = TIMEOUT_S) -> tuple[int, str]:
    """问一次。→ (状态码, 答的构建);没连上 / 超时 → (0, "")。"""
    req = urllib.request.Request(f"{url}?t={int(time.time() * 1000)}", headers={"User-Agent": UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, body = r.status, r.read(4000)
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception:                                            # noqa: BLE001 —— 超时 / 断线 / DNS:都是「没人答」
        return 0, ""
    try:
        build = json.loads(body).get("build") or ""
    except (ValueError, AttributeError):
        build = ""
    return status, str(build)[:8]


def watch(want: str, *, stop: Callable[[], Optional[str]], max_seconds: float,
          fetch_: Callable[[str], tuple[int, str]] = fetch, clock: Callable[[], float] = time.time,
          sleep: Callable[[float], None] = time.sleep, on_row: Optional[Callable[[Row], None]] = None,
          targets: tuple[tuple[str, str], ...] = TARGETS, interval: float = INTERVAL_S, tail: float = TAIL_S) -> list[Row]:
    """每 `interval` 秒把每条入口问一遍。stop() 回 None = 继续;回 "live"(调用方确认目标构建已上线)⇒ 从那一刻起再采 `tail` 秒 ——
    调用方看到新构建的那一秒,这里最近一次采样可能还是旧的,所以不能凭「我还没见到切换」就停;
    回别的词(这次推送不部署 / 等超时)⇒ 没见过切换就立刻停,见过就同样再采 `tail` 秒。到了 `max_seconds` 无条件停。
    时钟、睡眠、取数都可以换掉(测试不联网、不真的等)。"""
    want = want[:8]
    rows: list[Row] = []
    started = clock()
    stop_at: Optional[float] = None
    while True:
        tick = clock()
        for name, url in targets:
            t0 = clock()
            status, build = fetch_(url)
            row = (t0, name, status, max(0.0, clock() - t0), build)
            rows.append(row)
            if on_row:
                on_row(row)
        now = clock()
        if now - started >= max_seconds:
            break
        if stop_at is None:
            why = stop()
            if why is not None:
                if why != LIVE and not switched(rows, want):
                    break
                stop_at = now + tail
        if stop_at is not None and now >= stop_at:
            break
        sleep(max(0.0, interval - (clock() - tick)))
    return rows


# ── 命令 ──────────────────────────────────────────────────────────────────────────────────────────

def cmd_watch(want: str, stop_file: str, max_seconds: float) -> int:
    REPORTS.mkdir(exist_ok=True)
    raw = RAW.open("w", encoding="utf-8")

    def on_row(r: Row) -> None:
        raw.write(f"{r[0]:.3f}\t{r[1]}\t{r[2]}\t{r[3]:.3f}\t{r[4]}\n")
        raw.flush()
    def stop() -> Optional[str]:
        try:
            return (Path(stop_file).read_text(encoding="utf-8").strip() or "stop") if stop_file else None
        except OSError:
            return None
    try:
        rows = watch(want, stop=stop, max_seconds=max_seconds, on_row=on_row)
    finally:
        raw.close()
    s = summarize(rows, want[:8])
    if s["switched"]:
        s["at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with RECORD.open("a", encoding="utf-8") as f:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")
    print(one_line(s))
    return 0


def cmd_last(n: int) -> int:
    try:
        lines = RECORD.read_text(encoding="utf-8").splitlines()
    except OSError:
        print("还没有记录(_reports/deploy_switch.jsonl 不存在)")
        return 0
    for line in lines[-n:]:
        s = json.loads(line)
        print(f"{s.get('at', '')}  {one_line(s)}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--watch", metavar="SHA")
    ap.add_argument("--stop-file", default="")
    ap.add_argument("--max-seconds", type=float, default=960)
    ap.add_argument("--last", nargs="?", const=5, type=int)
    a = ap.parse_args()
    if a.watch:
        return cmd_watch(a.watch, a.stop_file, a.max_seconds)
    return cmd_last(a.last or 5)


if __name__ == "__main__":
    sys.exit(main())
