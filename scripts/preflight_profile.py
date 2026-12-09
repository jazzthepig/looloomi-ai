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
    a = ap.parse_args(argv)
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
