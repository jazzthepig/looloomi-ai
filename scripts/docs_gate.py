#!/usr/bin/env python3
"""只改状态文档的提交走短闸(Jazz 12-10「是的,只改文档可以走短闸」;S-996)。

全闸在 Mac 上约 350 秒。一天里好几次提交只动 `PROJECT_STATE.md` 的头部或一张任务卡 —— Railway 本来就不为它们部署
(`scripts/deploy_paths.py`),却每次都等完整的一轮。短闸只跑**全闸里读这些文件的那几条**,在 Mac 上约 10 秒。

三件事都只有这一份清单:

    ELIGIBLE_*   哪些路径算状态文档。一批提交的每一个路径都在这里,seth_bot 才走短闸;差一个就是全闸。
    COMMANDS     短闸跑什么。每一条都必须是全闸里的原样一行,或全闸那条大 pytest 行里的一个文件 —— 短闸不可能跑全闸不跑的东西。
    读者是谁     不是猜的。12-10 在一份完整的树上把全闸的 211 条命令各跑一遍,用审计钩子记下谁打开了哪个文件:
                 读这些文档的只有下面 8 条。之后由全闸自己盯着:门模式下 `tests/__init__.py` 把每一次对状态文档的读
                 记到 `_reports/preflight_doc_reads.jsonl`,全闸最后一步 `--readers-check --enforce` 对这份清单 ——
                 出现清单之外的读者,就是短闸漏跑了一条,全闸红。

短闸不替代全闸:任何带代码、测试、配置、其它文档的提交仍是全闸;合并 lane 分支永远全闸。

    python3 scripts/docs_gate.py --eligible 路径 …     这批路径是不是只有状态文档(退出码 0 = 是)
    python3 scripts/docs_gate.py --run                 跑短闸
    python3 scripts/docs_gate.py --readers-check       全闸用:这一轮里有没有清单之外的测试读了状态文档
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import posixpath
import re
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ELIGIBLE_FILES = ("PROJECT_STATE.md", "PROJECT_STATE_LOG.md", "MEMORY.md", "WEEKLY_REVIEW.md", "tasks/BOARD.md")
ELIGIBLE_GLOBS = ("tasks/T-*.json",)
COMMANDS = (
    "python3 -m tests.test_cold_start_contract",
    "python3 -m tests.test_task_cards",
    "python3 -m tests.test_private_docs_untracked",
    "python3 -m tests.test_no_secrets_in_tracked_files",
    "python3 -m pytest tests/test_lane_bot.py -q",
    "python3 -m pytest tests/test_lessons.py -q",
    "python3 -m tests.test_handoff_commands_are_runnable",
    "python3 -m pytest tests/test_no_secrets_in_tree.py -q",
)
RECORD = ROOT / "_reports" / "preflight_doc_reads.jsonl"
PASSED = "DOCS GATE PASSED"


# ── 纯函数 ────────────────────────────────────────────────────────────────────────────────────────

def eligible_file(rel: str) -> bool:
    """一个相对仓库根的路径是不是状态文档。写法不规整的(绝对路径、带 `..`、`./` 开头、反斜杠、目录)一律不是 ——
    这个判断决定跑哪道闸,拿不准就走全闸。"""
    if not isinstance(rel, str) or not rel or rel != rel.strip() or "\\" in rel or rel.startswith(("/", "./", "~")):
        return False
    if posixpath.normpath(rel) != rel or ".." in rel.split("/"):
        return False
    return rel in ELIGIBLE_FILES or any(fnmatch.fnmatchcase(rel, g) and rel.count("/") == g.count("/") for g in ELIGIBLE_GLOBS)


def eligible(paths) -> bool:
    """一批提交的全部路径都只是状态文档(空的不算)。"""
    paths = list(paths or [])
    return bool(paths) and all(eligible_file(p) for p in paths)


def reader_file(command_or_who: str) -> str:
    """一条命令、或一条读记录里的「谁」→ 它是哪个测试文件(`tests/test_x.py`);认不出回原样。
    `python3 -m tests.test_x` / `python3 -m pytest tests/test_x.py -q` / `tests/test_x.py::test_y` / `tests/test_x.py`。"""
    m = re.search(r"tests[./]([A-Za-z0-9_]+?)(?:\.py)?(?:::|\s|$)", command_or_who)
    return f"tests/{m.group(1)}.py" if m else command_or_who


def covered_readers() -> set[str]:
    return {reader_file(c) for c in COMMANDS}


def full_gate_commands(preflight_text: str) -> set[str]:
    """全闸里能找到的命令:原样的行,加上那些 pytest 行里的每个文件各自成一条 `python3 -m pytest <文件> -q`。"""
    out: set[str] = set()
    for line in preflight_text.splitlines():
        line = line.strip()
        if not line.startswith(("python3 ", "bash scripts/")):
            continue
        out.add(re.sub(r"\s*(\|\|\s*\{.*|\|\|\s*exit.*|\\)\s*$", "", line).strip())
        if line.startswith("python3 -m pytest "):
            out |= {f"python3 -m pytest {tok} -q" for tok in line.split() if tok.startswith("tests/") and tok.endswith(".py")}
    return out


def unexpected_readers(record_lines) -> dict[str, list[str]]:
    """读记录(每行 {"who", "path"})→ {清单之外的测试文件: 它读了哪些状态文档}。读不懂的行不算。"""
    cov, out = covered_readers(), {}
    for line in record_lines:
        try:
            row = json.loads(line)
            who, path = reader_file(str(row["who"])), str(row["path"])
        except (ValueError, KeyError, TypeError):
            continue
        if eligible_file(path) and who not in cov:
            out.setdefault(who, [])
            if path not in out[who]:
                out[who].append(path)
    return out


# ── 命令 ──────────────────────────────────────────────────────────────────────────────────────────

def run(root: Path = ROOT, commands=COMMANDS) -> int:
    env = dict(os.environ, DISABLE_BACKGROUND_LOOPS="1")
    env.pop("INTERNAL_TOKEN", None)
    for cmd in commands:
        p = subprocess.run(shlex.split(cmd), cwd=root, env=env, capture_output=True, text=True, timeout=600)
        if p.returncode != 0:
            print((p.stdout + p.stderr)[-3000:])
            print(f"✗ FAILED 短闸:{cmd}(退出码 {p.returncode})")
            return 1
        print(f"  ✓ {cmd}")
    print(f"\n✅ {PASSED} —— 只动状态文档的提交,跑了全闸里读它们的 {len(commands)} 条。")
    return 0


def readers_check(record: Path = RECORD, enforce: bool = False) -> int:
    try:
        lines = record.read_text(encoding="utf-8").splitlines()
    except OSError:
        print("  · 状态文档的读记录不存在(这一轮没有在门模式下跑过测试)—— 不判")
        return 0
    bad = unexpected_readers(lines)
    if not bad:
        print(f"  ✓ 读状态文档的测试都在短闸里({len({reader_file(json.loads(x)['who']) for x in lines if x.strip()})} 个读者,{len(lines)} 条记录)")
        return 0
    for who, paths in sorted(bad.items()):
        print(f"  {'✗' if enforce else '⚠'} {who} 读了 {', '.join(paths)},而它不在 scripts/docs_gate.COMMANDS 里 —— 短闸漏跑了这一条")
    return 1 if enforce else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--eligible", nargs="*", metavar="路径")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--readers-check", action="store_true")
    ap.add_argument("--enforce", action="store_true")
    a = ap.parse_args()
    if a.eligible is not None:
        return 0 if eligible(a.eligible) else 1
    if a.readers_check:
        return readers_check(enforce=a.enforce)
    if a.run:
        return run()
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
