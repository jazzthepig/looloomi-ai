#!/usr/bin/env python3
"""哪些路径变了才需要重新部署(Jazz 2026-11-14;S-859)。

每次部署进程重启、进程内缓存清零,之后 5–8 分钟是冷的(量到一次请求 45 秒没回)。11-13 → 11-14 部署了二十多次,其中很多只改了
状态文件、任务卡、测试、研究文档 —— 运行着的服务根本不读它们。`railway.json` 的 `build.watchPatterns` 让 Railway 只在下面这些
路径变了才部署;**这份清单是唯一的源头**,`railway.json` 由它生成、测试核对两边相同。

清单按「运行时读不读」定,不按「重要不重要」定:
- `/src/**`、`/dashboard/**`(构建时要编前端)、`/strategies/**`(开源策略的代码接口直接读)、`/paper_trading/**`、`/data/**`
- `/scripts/` 下**只有** `RUNTIME_SCRIPTS` 点名的那几个(12-10,S-997):`src/` 里的代码 import 的、或写在代码字符串里的脚本路径。
  原来是整层 `/scripts/*.py`,理由「路由 import `scripts.compute_regime_fitness`」在 T-062 之后已经不成立;而门、执行器、运维的工具
  都放在这一层,改它们一行就重启一次生产(14 天 11 个这样的提交)。子目录里的机器人和 .sh 本来就不是运行时。
- `/docs/research/scenarios/**`(部署后 `ingest_repo` 把情景命题入账 —— 漏了它,合并进来的命题不会入账)
- 构建与启动:`/requirements.txt`、`/Procfile`、`/nixpacks.toml`、`/railway.json`
不在清单里、而运行时确实读的只有一处:每日摘要数 `PROJECT_STATE.md` 里未关闭风险的条数 —— 它会是上一次部署时的数。
把它放进清单等于每次改状态文件都重启,得不偿失;这一处单独记着。

「线上是不是最新」的判据也跟着变:**线上那一版与 HEAD 之间没有任何运行时路径的差别 ⇒ 就是最新**,不再要求两个 sha 相等。

用法:
    python3 scripts/deploy_paths.py --is-current <线上 sha> [<目标 sha,缺省 HEAD>]     # 退出码 0 = 是最新
    python3 scripts/deploy_paths.py --write-railway-json
"""
from __future__ import annotations

import ast
import fnmatch
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable, Optional

ROOT = Path(__file__).resolve().parent.parent
#: `src/` 里的代码点名的顶层脚本(S-997)。偏多不偏少:报错文案、给人看的命令行里提到的也算。清单之外的顶层脚本改了不部署。
#: `tests/test_deploy_paths.py` 每轮用 `runtime_script_refs()` 重扫 `src/`,扫到清单之外的就红 —— 把一个脚本接进运行时要先在这里登记。
RUNTIME_SCRIPTS = (
    "backfill_strategies.py", "build_btc_band_snapshot.py", "compute_cis_conviction.py", "fetch_hyperliquid_funding.py",
    "fetch_ohlcv_11yr_binance.py", "fetch_ohlcv_to_local.py", "regime_call.py", "regime_smoother.py",
    "supabase_forward_return_backfill.sql", "trending_collector.py",
)
PATTERNS = (
    "/src/**", "/dashboard/**", "/strategies/**", "/paper_trading/**", "/data/**",
    *(f"/scripts/{name}" for name in RUNTIME_SCRIPTS),
    "/docs/research/scenarios/**",
    "/requirements.txt", "/Procfile", "/nixpacks.toml", "/railway.json",
)
_SCRIPT_PATH = re.compile(r"(?<![\w/.-])scripts/([\w.-]+\.(?:py|sql))")


def _script_refs_in(source: str, scripts_dir: Path, sibling_imports: bool) -> set[str]:
    """一个 Python 源文件点名了哪些顶层脚本:`import scripts.x` / `from scripts.x import` / `from scripts import x`,
    以及不是文档字符串的字符串常量里的 `scripts/<名字>.py|.sql`。`sibling_imports`:文件自己就在 scripts/ 里时,`import x` 也算。"""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                docstrings.add(id(first.value))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                parts = a.name.split(".")
                if parts[0] == "scripts" and len(parts) > 1:
                    names.add(parts[1] + ".py")
                elif sibling_imports:
                    names.add(parts[0] + ".py")
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            parts = node.module.split(".")
            if parts[0] == "scripts":
                names |= {parts[1] + ".py"} if len(parts) > 1 else {a.name + ".py" for a in node.names}
            elif sibling_imports:
                names.add(parts[0] + ".py")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            names |= set(_SCRIPT_PATH.findall(node.value))
    return {n for n in names if (scripts_dir / n).is_file()}


def runtime_script_refs(root: Optional[Path] = None) -> dict[str, list[str]]:
    """扫 `src/`:{顶层脚本名: [点名它的文件]},再沿这些脚本彼此的 import 走到闭包(被点名的脚本 import 的兄弟脚本也算)。"""
    root = root or ROOT
    scripts_dir = root / "scripts"
    out: dict[str, set[str]] = {}
    for p in sorted((root / "src").rglob("*.py")):
        for n in _script_refs_in(p.read_text(encoding="utf-8", errors="ignore"), scripts_dir, False):
            out.setdefault(n, set()).add(p.relative_to(root).as_posix())
    todo = [n for n in out if n.endswith(".py")]
    while todo:
        n = todo.pop()
        for m in _script_refs_in((scripts_dir / n).read_text(encoding="utf-8", errors="ignore"), scripts_dir, True):
            if m not in out and m != n:
                todo.append(m)
            if m != n:
                out.setdefault(m, set()).add(f"scripts/{n}")
    return {k: sorted(v) for k, v in sorted(out.items())}


def matches(path: str, pattern: str) -> bool:
    """清单里只允许三种写法:`/目录/**`(目录下任何深度)、`/目录/*.后缀`(只这一层)、`/文件`(精确)。"""
    p, pat = path.lstrip("/"), pattern.lstrip("/")
    if pat.endswith("/**"):
        return p.startswith(pat[:-2])
    if "*" in pat:
        return p.count("/") == pat.count("/") and fnmatch.fnmatchcase(p, pat)
    return p == pat


def touches_runtime(paths: Iterable[str]) -> bool:
    return any(matches(p, pat) for p in paths for pat in PATTERNS)


#: 部署切换用的存活探针(S-989,Jazz 12-10)。Railway 等它回 2xx 才把流量切到新进程,旧进程在那之前继续接请求。
#: 必须是「进程能接请求就回 200」的路由 —— 不能是 `/health`(数据层降级时回 503,那样库一出问题连修复都部署不上去)。
HEALTHCHECK_PATH = "/livez"
#: 探针等多久算部署失败(秒)。开机到能接请求约 10–15 秒;失败 = 新版不上线,旧版继续跑。
HEALTHCHECK_TIMEOUT_S = 120
#: Railway 打探针时用的 Host 头(它的文档写明;按主机名限制入站的应用要放行它 —— 我们没有这种限制,测试里带着它打)。
HEALTHCHECK_HOST = "healthcheck.railway.app"


def railway_config() -> dict:
    return {"$schema": "https://railway.com/railway.schema.json", "build": {"watchPatterns": list(PATTERNS)},
            "deploy": {"healthcheckPath": HEALTHCHECK_PATH, "healthcheckTimeout": HEALTHCHECK_TIMEOUT_S}}


def changed_between(a: str, b: str = "HEAD", root: Optional[Path] = None) -> Optional[list[str]]:
    """a..b 之间变过的文件;git 读不出(不认识的 sha 等)⇒ None(调用方当作「不是最新」)。"""
    r = subprocess.run(["git", "--no-optional-locks", "diff", "--name-only", f"{a}..{b}"], cwd=root or ROOT,
                       capture_output=True, text=True)
    return None if r.returncode != 0 else [x for x in r.stdout.splitlines() if x.strip()]


def is_current(live_sha: str, want: str = "HEAD", root: Optional[Path] = None) -> bool:
    """线上那一版对 `want` 来说是不是最新:两者之间没有运行时路径的差别。"""
    if not live_sha:
        return False
    files = changed_between(live_sha, want, root)
    return files is not None and not touches_runtime(files)


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "--is-current":
        return 0 if is_current(argv[1], argv[2] if len(argv) > 2 else "HEAD") else 1
    if argv == ["--write-railway-json"]:
        (ROOT / "railway.json").write_text(json.dumps(railway_config(), indent=2) + "\n", encoding="utf-8")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
