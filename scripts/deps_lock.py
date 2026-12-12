#!/usr/bin/env python3
"""同一个提交,两次构建出来的东西必须相同:生产与 CI 按一份写下来的版本装(S-998)。

量到的(2026-12-10):`requirements.txt` 26 个依赖里 25 个只有下限(`>=`)。Railway 的依赖层缓存一旦没命中(那天早上就没命中),
构建装的是**当天**能解析出来的一整套 —— fastapi 0.166 / starlette 1.10 / pandas 3.1 / numpy 2.5 … 118 个包,没有任何提交与之对应,
出货的门也没有在这套版本上跑过(门在 Mac 上是 Python 3.14,生产是 3.12)。那次 `pip install` 用了 18 分 24 秒;装进去的 peewee 是
3.17.3 —— 一个没人指定的两年前的版本,PyPI 上它没有预编译包(3.19 起才有),只能现场从源码编:解析器回退过的痕迹。
11-02 已经付过一次:mcp 2.x 改了类名,没钉上限,`/mcp` 整个挂不上。

做法 —— 三个文件,一个方向:

    requirements.in     人写的:直接依赖 + 能接受的范围(原来 requirements.txt 的内容,一个字没改)
    requirements.lock   机器写的:生产实际装的 118 个版本(来自那次构建日志的「Successfully installed」)
    requirements.txt    由本脚本从上面两个生成,**不要手改**。Railway / CI / Mac 装的仍是它:
                          linux + 生产那个 Python 版本(生产与 CI)⇒ 每个包按 lock 的版本装,传递依赖也钉;
                          其它环境(Mac 上的 venv 是 3.14、沙盒)⇒ 按 .in 的范围装,和以前一样。

用环境标记而不是另起一个文件:Railway 的构建器在装依赖那一层只拷 `requirements.txt` 一个文件进去,引用别的文件会找不到。

    python3 scripts/deps_lock.py --check        requirements.txt 与两份来源对得上吗(门里的测试跑的就是这个)
    python3 scripts/deps_lock.py --write        重新生成 requirements.txt
    python3 scripts/deps_lock.py --from-log F   从一段构建日志(含「Successfully installed …」那一行)重写 requirements.lock

换一个版本 / 加一个依赖:改 `requirements.in`(必要时放宽或收紧范围)→ 在一个干净的 linux + 同版本 Python 环境里
`pip install -r requirements.in`,把它打印的「Successfully installed …」交给 `--from-log` → `--write` → 提交三个文件。
哪一步省了,`--check` 会说:lock 里缺直接依赖、钉的版本不在 .in 允许的范围里、requirements.txt 与生成结果不一致。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IN, LOCK, OUT, PYVER = "requirements.in", "requirements.lock", "requirements.txt", ".python-version"
HEADER = ("# 由 scripts/deps_lock.py 从 requirements.in(人写的范围)与 requirements.lock(生产实际装的版本)生成 —— 不要手改。\n"
          "# linux + Python {py}(生产与 CI)按 lock 的版本装;其它环境按 .in 的范围装。改法见 scripts/deps_lock.py 的文档。\n")
TRANSITIVE = "# —— 传递依赖:只在生产 / CI 上钉(别的环境由各自的解析器决定)——"


def norm(name: str) -> str:
    """PEP 503:名字比较不分大小写,`-` `_` `.` 等价。"""
    return re.sub(r"[-_.]+", "-", name).lower()


def py_minor(text: str) -> str:
    """`.python-version` 的内容 → `主.次`(`3.12` / `3.12.16` → `3.12`)。"""
    m = re.match(r"\s*(\d+)\.(\d+)", text)
    if not m:
        raise ValueError(f"读不懂 .python-version:{text!r}")
    return f"{m.group(1)}.{m.group(2)}"


def markers(py: str) -> tuple[str, str]:
    """(生产 / CI 的环境标记, 其余环境的标记)—— 两者互斥且穷尽。"""
    return (f'sys_platform == "linux" and python_version == "{py}"', f'sys_platform != "linux" or python_version != "{py}"')


def parse_lock(text: str) -> dict[str, tuple[str, str]]:
    """lock 的文本 → {规范化的名字: (原样的名字, 版本)}。重复、不是 `名字==版本` 的行都报错。"""
    out: dict[str, tuple[str, str]] = {}
    for i, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.fullmatch(r"([A-Za-z0-9][A-Za-z0-9._-]*)==([A-Za-z0-9][A-Za-z0-9.!+_-]*)", line)
        if not m:
            raise ValueError(f"{LOCK} 第 {i} 行不是「名字==版本」:{line!r}")
        if norm(m.group(1)) in out:
            raise ValueError(f"{LOCK} 第 {i} 行重复:{m.group(1)}")
        out[norm(m.group(1))] = (m.group(1), m.group(2))
    return out


def parse_in(text: str) -> list[tuple[str, str, str]]:
    """.in 的文本 → [(种类, 内容, 行尾注释)]:种类 `req`(内容 = 需求本身,如 `mcp[cli]>=1.6.0,<2`)或 `text`(注释 / 空行,原样)。"""
    out = []
    for line in text.splitlines():
        body, sep, comment = line.partition("#")
        if not body.strip():
            out.append(("text", line, ""))
        else:
            out.append(("req", body.strip(), (sep + comment).strip()))
    return out


def lock_from_log(log: str) -> list[tuple[str, str]]:
    """构建日志 → [(名字, 版本)]。取最后一段「Successfully installed a-1.0 b-2.0 …」;版本是最后一个 `-` 之后的部分。"""
    hits = re.findall(r"Successfully installed ([^\n]+)", log)
    if not hits:
        raise ValueError("日志里没有「Successfully installed …」")
    rows = []
    for tok in hits[-1].split():
        m = re.fullmatch(r"(.+)-([^-]+)", tok)
        if not m:
            raise ValueError(f"读不懂 {tok!r}")
        rows.append((m.group(1), m.group(2)))
    return sorted(rows, key=lambda r: norm(r[0]))


def generate(in_text: str, lock_text: str, py: str) -> str:
    """生成 requirements.txt 的全文。直接依赖已经写死版本的(`==`)原样一行;其余每个两行(生产钉版本 / 别处用范围);
    最后是 lock 里剩下的传递依赖,只带生产的标记。lock 里缺直接依赖 ⇒ ValueError。"""
    from packaging.requirements import Requirement
    lock = parse_lock(lock_text)
    prod, other = markers(py)
    lines, direct = [HEADER.format(py=py).rstrip("\n")], set()
    for kind, body, comment in parse_in(in_text):
        if kind == "text":
            lines.append(body)
            continue
        req = Requirement(body)
        key = norm(req.name)
        if key not in lock:
            raise ValueError(f"{LOCK} 里没有直接依赖 {req.name} —— 先按文档重写 lock")
        if key in direct:
            raise ValueError(f"{IN} 里 {req.name} 出现了两次")
        direct.add(key)
        extras = f"[{','.join(sorted(req.extras))}]" if req.extras else ""
        tail = f"   {comment}" if comment else ""
        if str(req.specifier) == f"=={lock[key][1]}" and not req.marker:
            lines.append(f"{body}{tail}")
            continue
        lines.append(f"{req.name}{extras}=={lock[key][1]} ; {prod}")
        lines.append(f"{body} ; {other}{tail}")
    lines.append(TRANSITIVE)
    lines += [f"{name}=={ver} ; {prod}" for key, (name, ver) in sorted(lock.items()) if key not in direct]
    return "\n".join(lines) + "\n"


def problems(in_text: str, lock_text: str, out_text: str, py: str) -> list[str]:
    """三份文件对不上的地方(空 = 对得上)。"""
    from packaging.requirements import InvalidRequirement, Requirement
    bad: list[str] = []
    try:
        lock = parse_lock(lock_text)
    except ValueError as e:
        return [str(e)]
    for kind, body, _ in parse_in(in_text):
        if kind != "req":
            continue
        try:
            req = Requirement(body)
        except InvalidRequirement as e:
            bad.append(f"{IN}: 读不懂 {body!r}({e})")
            continue
        got = lock.get(norm(req.name))
        if got is None:
            bad.append(f"{LOCK} 里没有直接依赖 {req.name}")
        elif not req.specifier.contains(got[1], prereleases=True):
            bad.append(f"{req.name}: lock 钉的是 {got[1]},不在 {IN} 允许的范围 {req.specifier} 里")
    if bad:
        return bad
    try:
        want = generate(in_text, lock_text, py)
    except ValueError as e:
        return [str(e)]
    if want != out_text:
        bad.append(f"{OUT} 与生成结果不一致 —— 跑 python3 scripts/deps_lock.py --write(不要手改 {OUT})")
    return bad


def installs(out_text: str, sys_platform: str, python_version: str) -> dict[str, str]:
    """在给定环境里,requirements.txt 会让 pip 装什么:{规范化的名字: 版本约束的写法}。同一个名字出现两次 ⇒ ValueError。"""
    from packaging.requirements import Requirement
    env = {"sys_platform": sys_platform, "python_version": python_version, "python_full_version": python_version + ".0",
           "platform_system": "Linux" if sys_platform == "linux" else "Darwin", "os_name": "posix", "implementation_name": "cpython",
           "platform_python_implementation": "CPython", "platform_machine": "x86_64"}
    out: dict[str, str] = {}
    for line in out_text.splitlines():
        body = line.partition("#")[0].strip()
        if not body:
            continue
        req = Requirement(body)
        if req.marker is not None and not req.marker.evaluate(env):
            continue
        if norm(req.name) in out:
            raise ValueError(f"{req.name} 在 {sys_platform} / {python_version} 下有两行同时生效")
        out[norm(req.name)] = str(req.specifier)
    return out


# ── 命令 ──────────────────────────────────────────────────────────────────────────────────────────

def _read(name: str, root: Path = ROOT) -> str:
    return (root / name).read_text(encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--from-log", metavar="FILE")
    a = ap.parse_args()
    py = py_minor(_read(PYVER))
    if a.from_log:
        rows = lock_from_log(Path(a.from_log).read_text(encoding="utf-8", errors="replace"))
        head = "".join(ln + "\n" for ln in _read(LOCK).splitlines() if ln.startswith("#"))
        (ROOT / LOCK).write_text(head + "\n".join(f"{n}=={v}" for n, v in rows) + "\n", encoding="utf-8")
        print(f"{LOCK}: {len(rows)} 个版本(开头的注释沿用旧的 —— 记得把来源那几行改成这次的构建)")
        return 0
    if a.write:
        (ROOT / OUT).write_text(generate(_read(IN), _read(LOCK), py), encoding="utf-8")
        print(f"{OUT} 已生成")
        return 0
    bad = problems(_read(IN), _read(LOCK), _read(OUT), py)
    for b in bad:
        print(f"  ✗ {b}")
    if not bad:
        n = len(parse_lock(_read(LOCK)))
        print(f"  ✓ requirements.txt 与 requirements.in / requirements.lock 对得上({n} 个版本,linux + Python {py} 按 lock 装)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
