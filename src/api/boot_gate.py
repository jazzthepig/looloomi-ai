"""重启一次,哪些开机重跑是白跑(S-988,2026-12-09)—— **只量,不跳过任何东西。**

每次部署所有循环从头再跑一遍。`elapsed_ms`(S-981)第一份读数:一次重启 126 条循环合计 4,282 秒,前 14 条占 75%,
12-09 部署了 17 次 —— 而这些活多数是「每天 / 每 6 小时一轮」的,开机那一轮算的是和几个小时前同一批输入。

判据(每条登记的循环,开机时):**上一次成功的那一轮比它最近一个该跑的时刻还新,而且那一轮跑的是同一份代码** ⇒ 这次开机重跑是白跑。
「同一份代码」= 该循环入口模块在 `src/` 内的静态 import 闭包(函数体里的 import 也算)+ `main.py` 里循环体自己的源码,取哈希。
闭包管不到的:`importlib` 动态加载、运行时读的数据文件 —— 所以**这一版只把结论写进 `loop_attempt`(`_boot_gate_loop`),
不让任何循环少跑一轮**。量够了、看过判错的代价,再决定要不要真的跳。
"""
from __future__ import annotations

import ast
import datetime as dt
import hashlib
from pathlib import Path
from typing import Any, Mapping, Optional

ROOT = Path(__file__).resolve().parents[2]
LOOP = "_boot_gate_loop"
MODE = "record_only"

#: 循环 → (入口模块…, 节拍)。节拍:("daily", 时, 分) = 每天这个 UTC 时刻;("every", 秒) = 每隔这么久。
#: 只登记节拍写死在 `main.py` 里、能从代码核对的(`tests/test_boot_gate.py` 对着源码验)。
SPECS: dict[str, dict[str, Any]] = {
    "_standard_outcomes_loop": {"modules": ("src.data.cis.standard_outcomes",), "cadence": ("daily", 7, 0)},
    "_cis_inputs_loop": {"modules": ("src.data.market.cis_inputs", "src.data.market.btc_cycle", "src.data.state.cycle_space"),
                         "cadence": ("daily", 0, 50)},
    "_chain_activity_loop": {"modules": ("src.data.market.chain_activity",), "cadence": ("daily", 0, 45)},
    "_cis_rebuild_loop": {"modules": ("src.data.cis.rebuild",), "cadence": ("every", 12 * 3600)},
    "_rr_matrix_loop": {"modules": ("src.data.evaluation.rr_matrix",), "cadence": ("every", 12 * 3600)},
    "_channels_loop": {"modules": ("src.data.channels.cg_channels",), "cadence": ("every", 24 * 3600)},
    "_delisting_watch_loop": {"modules": ("src.data.signals.delisting_watch", "src.data.signals.event_watch",
                                          "src.data.signals.attention_watch", "src.data.signals.crowding_watch"),
                              "cadence": ("every", 6 * 3600)},
    "_core_variants_loop": {"modules": ("src.data.signals.core_variants",), "cadence": ("every", 6 * 3600)},
    "_meta_allocator_loop": {"modules": ("src.data.signals.meta_allocator",), "cadence": ("every", 6 * 3600)},
    "_interpret_loop": {"modules": ("src.data.interpret.interpret",), "cadence": ("every", 6 * 3600)},
    "_signal_attribution_loop": {"modules": ("src.data.cis.signal_attribution",), "cadence": ("every", 6 * 3600)},
    "_token_holders_loop": {"modules": ("src.data.market.token_holders",), "cadence": ("every", 6 * 3600)},
}


# ── 代码指纹 ──────────────────────────────────────────────────────────────────
def module_file(mod: str, root: Path = ROOT) -> Optional[Path]:
    """`src.data.x` / `data.x`(仓库里两种写法都有,`src/` 在 sys.path 上)→ 文件;不在 `src/` 里 ⇒ None。"""
    parts = mod.split(".")
    if parts and parts[0] != "src":
        parts = ["src", *parts]
    base = root.joinpath(*parts)
    for cand in (base.with_suffix(".py"), base / "__init__.py"):
        if cand.is_file():
            return cand
    return None


def module_files(mod: str, root: Path = ROOT) -> list[Path]:
    """这个模块的文件,连同它每一层父包的 `__init__.py`(import 子模块时父包的 `__init__` 也会执行)。"""
    parts = mod.split(".")
    if parts and parts[0] != "src":
        parts = ["src", *parts]
    out = []
    for k in range(2, len(parts)):
        init = root.joinpath(*parts[:k]) / "__init__.py"
        if init.is_file():
            out.append(init)
    f = module_file(mod, root)
    return out + [f] if f is not None else []


def imports_of(path: Path, root: Path = ROOT) -> set[Path]:
    """这个文件静态 import 到的、在 `src/` 里的文件(函数体里的 import 也算;相对 import 按包解析)。"""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return set()
    pkg = list(path.relative_to(root).with_suffix("").parts[:-1])          # 这个文件所在的包
    out: set[Path] = set()

    def add(mod: str) -> None:
        out.update(module_files(mod, root))

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                add(a.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                up = pkg[:len(pkg) - (node.level - 1)] if node.level - 1 <= len(pkg) else []
                base = ".".join(up + ([node.module] if node.module else []))
            else:
                base = node.module or ""
            if not base:
                continue
            add(base)
            for a in node.names:                                         # `from pkg import 子模块`
                add(f"{base}.{a.name}")
    out.discard(path)
    return out


def closure(modules, root: Path = ROOT) -> list[Path]:
    """入口模块在 `src/` 内的静态 import 闭包(含入口自己),按路径排序。"""
    seen: set[Path] = set()
    todo = [f for m in modules for f in module_files(m, root)]
    while todo:
        f = todo.pop()
        if f in seen:
            continue
        seen.add(f)
        todo.extend(imports_of(f, root) - seen)
    return sorted(seen)


def loop_source(loop_name: str, main_text: str) -> str:
    """`main.py` 里这条循环自己的源码(没有 ⇒ 空串)。循环体里的胶水改了,也算代码变了。"""
    try:
        tree = ast.parse(main_text)
    except SyntaxError:
        return ""
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and node.name == loop_name:
            return "\n".join(main_text.splitlines()[node.lineno - 1:node.end_lineno])
    return ""


def fingerprint(loop_name: str, modules, root: Path = ROOT, main_text: Optional[str] = None) -> str:
    """这条循环「跑的是哪份代码」:闭包里每个文件的(相对路径, 内容)+ 循环体源码 → 12 位十六进制。"""
    h = hashlib.sha256()
    for f in closure(modules, root):
        h.update(str(f.relative_to(root)).encode())
        h.update(b"\0")
        h.update(f.read_bytes())
        h.update(b"\0")
    if main_text is None:
        try:
            main_text = (root / "src" / "api" / "main.py").read_text(encoding="utf-8")
        except OSError:
            main_text = ""
    h.update(loop_source(loop_name, main_text).encode())
    return h.hexdigest()[:12]


def fingerprints(specs: Mapping[str, Mapping[str, Any]] = SPECS, root: Path = ROOT) -> dict[str, str]:
    try:
        main_text = (root / "src" / "api" / "main.py").read_text(encoding="utf-8")
    except OSError:
        main_text = ""
    return {name: fingerprint(name, spec["modules"], root, main_text) for name, spec in specs.items()}


# ── 判据 ──────────────────────────────────────────────────────────────────────
def last_due(now: dt.datetime, cadence) -> dt.datetime:
    """最近一个「该跑」的时刻(≤ now)。每天定点 ⇒ 今天或昨天的那个时刻;每隔 N 秒 ⇒ now − N。"""
    if cadence[0] == "daily":
        t = now.replace(hour=int(cadence[1]), minute=int(cadence[2]), second=0, microsecond=0)
        return t if t <= now else t - dt.timedelta(days=1)
    return now - dt.timedelta(seconds=float(cadence[1]))


def verdict(now: dt.datetime, cadence, last_ok_at: Optional[dt.datetime], code_then: Optional[str], code_now: Optional[str]) -> dict:
    """纯函数。would_skip ⇔ 三件事都**知道**且都成立:上次成功的时刻、当时的代码、现在的代码。任何一件不知道 ⇒ 不算白跑。"""
    if last_ok_at is None:
        return {"would_skip": False, "why": "没有读到上一次成功的记录"}
    due = last_due(now, cadence)
    if last_ok_at < due:
        return {"would_skip": False, "why": f"上次成功 {last_ok_at:%m-%d %H:%M} 早于该跑的时刻 {due:%m-%d %H:%M} —— 本来就该跑"}
    if not code_now:
        return {"would_skip": False, "why": "现在的代码指纹算不出来"}
    if not code_then:
        return {"would_skip": False, "why": "上次成功那一轮的代码指纹没有记录(那个构建还没有这张表)"}
    if code_then != code_now:
        return {"would_skip": False, "why": f"代码变了({code_then} → {code_now})—— 该用新代码重跑"}
    return {"would_skip": True, "why": f"上次成功 {last_ok_at:%m-%d %H:%M} 晚于该跑的时刻 {due:%m-%d %H:%M},代码没变({code_now})"}


def _ts(v: Any) -> Optional[dt.datetime]:
    try:
        t = dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)
    except (TypeError, ValueError):
        return None


def plan(now: dt.datetime, specs: Mapping[str, Mapping[str, Any]], codes_now: Mapping[str, str],
         ok_rows: list[dict], gate_rows: list[dict]) -> dict:
    """纯函数。`ok_rows` = 各循环成功的 loop_attempt 行(loop_name, at, build, elapsed_ms);`gate_rows` = 本循环以前的回执
    (build, detail.codes)。→ 这次开机每条登记循环的裁决 + 合计「白跑的秒数」(按各自上一轮的 elapsed_ms)。"""
    codes_by_build: dict[str, dict] = {}
    for r in gate_rows:
        d = r.get("detail") if isinstance(r.get("detail"), dict) else {}
        if r.get("build") and isinstance(d.get("codes"), dict):
            codes_by_build.setdefault(str(r["build"]), d["codes"])
    latest: dict[str, dict] = {}
    for r in ok_rows:
        name, at = r.get("loop_name"), _ts(r.get("at"))
        if name in specs and at is not None and (name not in latest or at > latest[name]["at"]):
            latest[name] = {"at": at, "build": r.get("build"), "elapsed_ms": r.get("elapsed_ms")}
    would_skip, would_run, saved = [], {}, 0.0
    for name, spec in specs.items():
        last = latest.get(name)
        then = (codes_by_build.get(str(last["build"])) or {}).get(name) if last else None
        v = verdict(now, spec["cadence"], last["at"] if last else None, then, codes_now.get(name))
        if v["would_skip"]:
            would_skip.append(name)
            saved += float(last.get("elapsed_ms") or 0) / 1000.0
        else:
            would_run[name] = v["why"]
    return {"mode": MODE, "n": len(specs), "would_skip": sorted(would_skip), "would_run": would_run,
            "saved_s": round(saved, 1), "codes": dict(codes_now)}


async def run_once(now: Optional[dt.datetime] = None) -> dict:
    """开机后跑一次:算指纹(线程里)、读上一次成功的行与以前的回执、出裁决。**只读;不影响任何循环跑不跑。**"""
    import asyncio

    from src.data.style.header import _read_all
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    codes = await asyncio.to_thread(fingerprints)
    since = (now - dt.timedelta(hours=36)).isoformat()
    names = ",".join(sorted(SPECS))
    try:
        ok_rows = await _read_all("loop_attempt", {"select": "loop_name,at,build,elapsed_ms", "outcome": "eq.ok",
                                                   "loop_name": f"in.({names})", "at": f"gte.{since}", "order": "at.desc"})
        gate_rows = await _read_all("loop_attempt", {"select": "build,detail,at", "loop_name": f"eq.{LOOP}", "outcome": "eq.ok",
                                                     "at": f"gte.{since}", "order": "at.desc"})
    except Exception as e:                                               # noqa: BLE001
        return {"ok": False, "mode": MODE, "codes": codes, "why": f"读 loop_attempt 失败:{type(e).__name__}: {str(e)[:160]}"}
    out = plan(now, SPECS, codes, ok_rows or [], gate_rows or [])
    out["ok"] = True
    out["why"] = (f"{out['n']} 条登记的循环里,这次开机 {len(out['would_skip'])} 条是白跑(合计约 {out['saved_s']:.0f} 秒)"
                  f" —— 只记录,没有跳过任何一条")
    return out
