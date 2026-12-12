#!/usr/bin/env python3
"""preflight 每一步花了多少秒(T-486 / S-980)。

为什么:12-09 一天排了 8 批提交,每批从入队到推上去 25 分钟出头,其中 20 分钟以上是 preflight ——
而它是 2,300 行、200 多次 `python3 -m …` 的顺序脚本,**没有人知道时间花在哪一步**。先量,再动。

做法:把 `scripts/preflight.sh` 原样交给 bash(与 seth_bot 同一个办法:整份读进内存,`bash -c`),
逐行读它的输出并记下每一行出现的时刻。**不改 preflight.sh,不改门。** 一行之前的那段空白 = 打出这一行的那一步花的时间
(各步都是「跑完才打 ✓ / ✗」)。

    python3 scripts/preflight_profile.py                  # 跑一遍,打印最慢的 40 步,TSV 落 _reports/
    python3 scripts/preflight_profile.py --online         # 带 PREFLIGHT_ONLINE=1(seth_bot 那道门的口径)
    python3 scripts/preflight_profile.py --durations 25   # 每次 pytest 调用另外报它最慢的 25 个测试(环境变量,不改门)
    python3 scripts/preflight_profile.py --parse x.tsv    # 只重读一份已有的 TSV
    python3 scripts/preflight_profile.py --junit          # 读门自己落的 _reports/preflight_big_pytest.xml:最慢的测试、按文件合计
    python3 scripts/preflight_profile.py --network        # 读 _reports/preflight_network_attempts.jsonl:门里哪个测试在往外打
    python3 scripts/preflight_profile.py --steps          # 读门自己记的 _reports/preflight_steps.tsv:每条命令花了多久
    python3 scripts/preflight_profile.py --network-check  # 门的最后一步:这一轮有没有名单之外的测试往外连(有 ⇒ 退出码 1)

只读、不推送。preflight 自己会改的生成物(棘轮基线等)它照样会改 —— 在自己的 worktree 里跑。
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def gaps(stamped: list[tuple[float, str]]) -> list[tuple[float, float, str]]:
    """纯函数。[(时刻, 行)] → [(这一行之前等了多久, 时刻, 行)],按等待降序。空行不算一步(并到下一行)。"""
    out, prev = [], 0.0
    for t, line in stamped:
        if not line.strip():
            continue
        out.append((round(t - prev, 2), round(t, 2), line.rstrip("\n")))
        prev = t
    return sorted(out, key=lambda r: -r[0])


def summarize(stamped: list[tuple[float, str]], top: int = 40) -> str:
    g = gaps(stamped)
    total = max((t for t, _ in stamped), default=0.0)
    lines = [f"总时长 {total:.0f} 秒 · {len(g)} 行有内容的输出",
             f"最慢的 {min(top, len(g))} 步(秒 · 累计占比 · 打出来的那一行):"]
    acc = 0.0
    for wait, _at, line in g[:top]:
        acc += wait
        lines.append(f"  {wait:7.1f}  {100 * acc / total if total else 0:5.1f}%  {line[:150]}")
    return "\n".join(lines)


JUNIT = "_reports/preflight_big_pytest.xml"


def slowest_from_junit(xml_text: str, top: int = 25) -> dict:
    """纯函数。pytest 的 junit XML → {"total_s", "n", "tests": [(秒, 文件::测试)], "files": [(秒, 文件, 测试数)]},都按秒降序。
    一个测试的时间 = call + setup + teardown(pytest 写进同一个 `time`)。"""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(xml_text)
    tests, per_file = [], {}
    for case in root.iter("testcase"):
        sec = float(case.get("time") or 0.0)
        parts = (case.get("classname") or "").split(".")
        cut = next((i for i, x in enumerate(parts) if x.startswith("test_")), len(parts) - 1)   # 测试类跟在模块名后面
        cls = "/".join(parts[:cut + 1])
        name = "::".join(parts[cut + 1:] + [case.get("name") or ""])
        tests.append((sec, f"{cls}.py::{name}"))
        tot, n = per_file.get(cls, (0.0, 0))
        per_file[cls] = (tot + sec, n + 1)
    tests.sort(key=lambda r: -r[0])
    files = sorted(((round(t, 2), f"{k}.py", n) for k, (t, n) in per_file.items()), key=lambda r: -r[0])
    return {"total_s": round(sum(t for t, _ in tests), 2), "n": len(tests),
            "tests": [(round(t, 2), k) for t, k in tests[:top]], "files": files[:top]}


NETWORK = "_reports/preflight_network_attempts.jsonl"
STEPS = "_reports/preflight_steps.tsv"


def steps_from_trace(trace: str, top: int = 40) -> dict:
    """纯函数。门的 DEBUG trap 记下的「时刻<TAB>行号<TAB>命令原文」→ 每条命令合计花了多久。

    一条记录 = 那条命令**开始**的时刻,它花的时间 = 下一条记录的时刻 − 它的时刻;最后一条(EXIT,行号 0)只当终点。
    同一条命令被执行多次(循环)合并。返回 {"total_s", "n_records", "steps": [(秒, 次数, 命令原文)]},按秒降序。
    坏行跳过;时刻倒退(不该发生)按 0 算,不让合计变负。按原文归并而不按行号:行号在 bash 3.2 的 `bash -c` 下差一行。"""
    recs = []
    for row in trace.splitlines():
        parts = row.split("\t", 2)
        try:
            recs.append((float(parts[0]), int(parts[1]), parts[2].strip() if len(parts) > 2 else f"L{int(parts[1])}"))
        except (ValueError, IndexError):
            continue
    per: dict[str, list] = {}
    for (t0, ln, text), (t1, _ln, _text) in zip(recs, recs[1:]):
        if ln <= 0:
            continue
        d = per.setdefault(text, [0.0, 0])
        d[0] += max(0.0, t1 - t0)
        d[1] += 1
    steps = sorted(((round(sec, 2), n, text) for text, (sec, n) in per.items()), key=lambda r: (-r[0], r[2]))
    total = (recs[-1][0] - recs[0][0]) if len(recs) >= 2 else 0.0
    return {"total_s": round(max(0.0, total), 2), "n_records": len(recs), "steps": steps[:top]}


def network_attempts(text: str) -> dict:
    """纯函数。记录器的 jsonl → {"n", "by_test": [(次数, 测试, {主机: 次数})], "by_host": [(次数, 主机)]},按次数降序。坏行跳过并计数。"""
    import json
    from collections import Counter, defaultdict
    by_test, by_host, per, bad, n = Counter(), Counter(), defaultdict(Counter), 0, 0
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            who, host = str(row["who"]).split(" (")[0], str(row["host"])
        except (ValueError, KeyError, TypeError):
            bad += 1
            continue
        n += 1
        by_test[who] += 1
        by_host[host] += 1
        per[who][host] += 1
    return {"n": n, "bad_lines": bad,
            "by_test": [(c, w, dict(per[w].most_common())) for w, c in by_test.most_common()],
            "by_host": [(c, h) for h, c in by_host.most_common()]}


def network_verdict(text: str, online, known) -> dict:
    """纯函数。记录器的 jsonl + 两张名单 → 这一轮的裁决。

    `new` = 往外连了、却不在任何一张名单上的测试(⇒ 红);`leaked` = 没被拦下、却不在 ONLINE_BY_DESIGN 上的(闸漏了 ⇒ 红);
    `quiet_known` = 在 KNOWN_REACHERS 上、这一轮没往外连的(只提示:凭证不全的机器上本来就连不出去,不能据此判它已经修好)。"""
    import json
    online, known = set(online), set(known)
    seen, unblocked = set(), set()
    for line in text.splitlines():
        try:
            row = json.loads(line)
            who = str(row["who"]).split(" (")[0]
        except (ValueError, KeyError, TypeError):
            continue
        seen.add(who)
        if row.get("blocked") is False:
            unblocked.add(who)
    new = sorted(seen - online - known)
    leaked = sorted(unblocked - online)
    return {"ok": not new and not leaked, "new": new, "leaked": leaked, "n_reaching": len(seen),
            "online": sorted(seen & online), "blocked_known": sorted(seen & known - online),
            "quiet_known": sorted(known - seen)}


def child_env(base: dict, online: bool, durations: int = 0) -> dict:
    """纯函数。交给 preflight 的环境:和调用者的只差三个键。
    `durations` > 0 ⇒ `PYTEST_ADDOPTS` 加 `--durations=N`:每次 pytest 调用在自己的输出末尾报最慢的 N 个测试。
    S-984:第一份 profile 里最大的一段(352 秒)只能定位到「72 个测试里的某一个」,行与行之间的空白分不到测试。"""
    env = dict(base)
    if online:
        env["PREFLIGHT_ONLINE"] = "1"
    env.pop("INTERNAL_TOKEN", None)
    if durations > 0:
        env["PYTEST_ADDOPTS"] = (env.get("PYTEST_ADDOPTS", "") + f" --durations={int(durations)}").strip()
    return env


def run(online: bool, timeout_s: int = 3000, durations: int = 0) -> tuple[int, list[tuple[float, str]]]:
    script = (ROOT / "scripts" / "preflight.sh").read_text(encoding="utf-8")
    env = child_env(os.environ, online, durations)
    t0 = time.monotonic()
    p = subprocess.Popen(["bash", "-c", script, "scripts/preflight.sh"], cwd=ROOT, env=env, text=True,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=1)
    stamped: list[tuple[float, str]] = []
    assert p.stdout is not None
    for line in p.stdout:
        stamped.append((time.monotonic() - t0, line))
        if time.monotonic() - t0 > timeout_s:
            p.kill()
            break
    return p.wait(), stamped


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--online", action="store_true")
    ap.add_argument("--parse")
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--durations", type=int, default=0)
    ap.add_argument("--junit", nargs="?", const=JUNIT)
    ap.add_argument("--network", nargs="?", const=NETWORK)
    ap.add_argument("--steps", nargs="?", const=STEPS)
    ap.add_argument("--network-check", action="store_true")
    a = ap.parse_args(argv)
    if a.network_check:
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from tests import KNOWN_REACHERS, ONLINE_BY_DESIGN
        f = ROOT / NETWORK
        v = network_verdict(f.read_text(encoding="utf-8") if f.exists() else "", ONLINE_BY_DESIGN, KNOWN_REACHERS)
        print(f"  {'✓' if v['ok'] else '✗'} 门里往外连的测试 {v['n_reaching']} 个:名单上照连的 {len(v['online'])},已知并被拦下的 {len(v['blocked_known'])}"
              f"(名单 {len(KNOWN_REACHERS)} 个,只减不增)")
        for w in v["new"]:
            print(f"      新的:{w} —— 给它接假的边界;确实要用真数据就写进 tests.ONLINE_BY_DESIGN 并说明理由")
        for w in v["leaked"]:
            print(f"      没被拦下:{w} —— 它不在 ONLINE_BY_DESIGN 上,闸却放它出去了")
        return 0 if v["ok"] else 1
    if a.steps:
        f = Path(a.steps) if Path(a.steps).is_absolute() else ROOT / a.steps
        r = steps_from_trace(f.read_text(encoding="utf-8"), a.top)
        print(f"{f.name}(写于 {time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(f.stat().st_mtime))} UTC):"
              f"{r['n_records']} 条记录,首尾相隔 {r['total_s']:.0f} 秒")
        acc = 0.0
        for sec, n, text in r["steps"]:
            acc += sec
            print(f"  {sec:8.1f}  {100 * acc / r['total_s'] if r['total_s'] else 0:5.1f}%  {'×' + str(n) + ' ' if n > 1 else ''}{text[:120]}")
        return 0
    if a.network:
        f = Path(a.network) if Path(a.network).is_absolute() else ROOT / a.network
        if not f.exists():
            print(f"{f.name} 不存在 —— 这一轮门里没有测试往外打(或者门还没跑过)")
            return 0
        r = network_attempts(f.read_text(encoding="utf-8"))
        print(f"{f.name}(写于 {time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(f.stat().st_mtime))} UTC):{r['n']} 次对外的 DNS / 连接尝试,{len(r['by_test'])} 个测试")
        for c, h in r["by_host"][:a.top]:
            print(f"  {c:6d}  {h}")
        print("按测试:")
        for c, w, hosts in r["by_test"][:a.top]:
            print(f"  {c:6d}  {w}  {hosts}")
        return 0
    if a.junit:
        f = Path(a.junit) if Path(a.junit).is_absolute() else ROOT / a.junit
        r = slowest_from_junit(f.read_text(encoding="utf-8"), a.top)
        print(f"{f.name}(写于 {time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(f.stat().st_mtime))} UTC):{r['n']} 个测试合计 {r['total_s']:.0f} 秒")
        print("最慢的测试:")
        for sec, name in r["tests"]:
            print(f"  {sec:8.2f}  {name}")
        print("按文件合计:")
        for sec, name, n in r["files"]:
            print(f"  {sec:8.2f}  {name}({n} 个)")
        return 0
    if a.parse:
        stamped = []
        for row in Path(a.parse).read_text(encoding="utf-8").splitlines():
            t, _, line = row.partition("\t")
            try:
                stamped.append((float(t), line))
            except ValueError:
                continue
        print(summarize(stamped, a.top))
        return 0
    code, stamped = run(a.online, durations=a.durations)
    out_dir = ROOT / "_reports"
    out_dir.mkdir(exist_ok=True)
    tsv = out_dir / f"preflight_profile_{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.tsv"
    tsv.write_text("".join(f"{t:.2f}\t{line if line.endswith(chr(10)) else line + chr(10)}" for t, line in stamped), encoding="utf-8")
    print(f"python {sys.version.split()[0]} · exit {code} · online={a.online} · durations={a.durations} · TSV → {tsv.relative_to(ROOT)}")
    print(summarize(stamped, a.top))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
