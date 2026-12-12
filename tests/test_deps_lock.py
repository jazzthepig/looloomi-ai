"""S-998:同一个提交两次构建出来的东西必须相同 —— 生产与 CI 按 requirements.lock 的版本装,别的环境按 requirements.in 的范围装。

12-10 那次冷构建装的是当天最新的一整套(118 个包,没有提交与之对应),其中 peewee 3.17.3 是解析器回退出来的、要现场从源码编。
这里钉住:三份文件对得上;生成的 requirements.txt 在生产环境里生效的恰好是 lock,在任何别的环境里生效的恰好是 .in;
以及这份文件自己就够了(Railway 的构建器在装依赖那一层只拷它一个文件)。
"""
from __future__ import annotations

import random
import re
from pathlib import Path

import pytest
from packaging.requirements import Requirement

from scripts import deps_lock as dl

ROOT = Path(__file__).resolve().parents[1]
IN, LOCK, OUT = ((ROOT / n).read_text(encoding="utf-8") for n in (dl.IN, dl.LOCK, dl.OUT))
PY = dl.py_minor((ROOT / dl.PYVER).read_text(encoding="utf-8"))


def _loose(in_text: str) -> dict[str, str]:
    return {dl.norm(Requirement(body).name): str(Requirement(body).specifier) for kind, body, _ in dl.parse_in(in_text) if kind == "req"}


def test_the_three_files_agree():
    assert dl.problems(IN, LOCK, OUT, PY) == []
    lock = dl.parse_lock(LOCK)
    assert len(lock) >= 100 and set(_loose(IN)) <= set(lock), "每个直接依赖都在 lock 里"
    assert dl.problems(IN, LOCK, OUT + "requests>=2\n", PY), "手改 requirements.txt 会被看见"
    assert dl.problems(IN, LOCK.replace("fastapi==", "fastapi==0.0.", 1), OUT, PY), "钉的版本不在 .in 允许的范围里会被看见"
    assert dl.problems(IN + "some-new-package>=1.0\n", LOCK, OUT, PY), "加了直接依赖没重写 lock 会被看见"


def test_production_installs_exactly_the_lock_and_everything_else_installs_the_declared_ranges():
    lock = {k: "==" + v[1] for k, v in dl.parse_lock(LOCK).items()}
    assert dl.installs(OUT, "linux", PY) == lock
    loose = _loose(IN)
    rng = random.Random(998)
    envs = [("darwin", "3.14"), ("darwin", PY), ("linux", "3.10"), ("linux", "3.11"), ("linux", "3.13"), ("win32", PY)]
    envs += [(rng.choice(["darwin", "linux", "win32", "freebsd13"]), f"3.{rng.randint(8, 15)}") for _ in range(60)]
    for plat, py in envs:
        if (plat, py) == ("linux", PY):
            continue
        assert dl.installs(OUT, plat, py) == loose, (plat, py)


def test_the_marker_follows_the_python_version_production_runs():
    prod, other = dl.markers(PY)
    assert f'python_version == "{PY}"' in prod and OUT.count(f" ; {prod}") >= 100 and other in OUT
    assert dl.py_minor("3.12.16\n") == "3.12" and dl.py_minor("3.12") == "3.12"
    with pytest.raises(ValueError):
        dl.py_minor("latest")


def test_the_generated_file_stands_alone():
    """Railway 的构建器装依赖时只拷 requirements.txt 一个文件:里面不能引用别的文件,也不能带 pip 的选项。"""
    for line in OUT.splitlines():
        body = line.partition("#")[0].strip()
        assert not body.startswith("-"), f"不许有选项行:{line}"
        if body:
            Requirement(body)
    assert "mcp[cli]>=1.6.0,<2" in OUT and "不要手改" in OUT.splitlines()[0]
    lock = dl.parse_lock(LOCK)
    assert int(lock["mcp"][1].split(".")[0]) < 2, "11-02:mcp 2.x 改了类名,/mcp 整个挂不上"


def test_property_generation_on_random_inputs():
    rng = random.Random(999)
    names = [f"pkg{i}" for i in range(12)] + ["Mixed_Case.Name", "dotted.name", "under_score"]
    for _ in range(200):
        direct = rng.sample(names, rng.randint(1, 8))
        trans = [n for n in names if n not in direct and rng.random() < 0.5]
        ver = {n: f"{rng.randint(1, 9)}.{rng.randint(0, 20)}.{rng.randint(0, 9)}" for n in direct + trans}
        lines, loose = ["# 头注释", ""], {}
        for n in direct:
            kind = rng.choice(["ge", "pin", "range", "extra"])
            major = int(ver[n].split(".")[0])
            spec = {"ge": ">=0.1", "pin": f"=={ver[n]}", "range": f">=0.1,<{major + 1}", "extra": ">=0.1"}[kind]
            lines.append(f"{n}{'[x]' if kind == 'extra' else ''}{spec}" + ("   # 说明" if rng.random() < 0.3 else ""))
            loose[dl.norm(n)] = str(Requirement(f"{n}{spec}").specifier)
            if rng.random() < 0.2:
                lines.append("# 夹在中间的注释")
        in_text = "\n".join(lines) + "\n"
        lock_text = "# 来源\n" + "\n".join(f"{n}=={ver[n]}" for n in rng.sample(direct + trans, len(direct + trans))) + "\n"
        out = dl.generate(in_text, lock_text, "3.12")
        assert dl.problems(in_text, lock_text, out, "3.12") == []
        assert dl.installs(out, "linux", "3.12") == {dl.norm(n): "==" + v for n, v in ver.items()}
        assert dl.installs(out, "darwin", "3.14") == loose and dl.installs(out, "linux", "3.11") == loose
        it = iter(out.splitlines())
        assert all(any(ln == o for o in it) for ln in lines if ln.startswith("#") or not ln.strip()), "注释与空行按原来的次序留在生成的文件里"
        missing = rng.choice(direct)
        with pytest.raises(ValueError):
            dl.generate(in_text, "\n".join(ln for ln in lock_text.splitlines() if not ln.startswith(missing + "==")) + "\n", "3.12")
    with pytest.raises(ValueError):
        dl.parse_lock("a==1.0\nA==2.0\n")
    with pytest.raises(ValueError):
        dl.parse_lock("a>=1.0\n")


def test_a_build_log_becomes_the_lock():
    log = ("pip install -r requirements.txt\nSuccessfully installed old-0.1\n...\n"
           "Successfully installed Pillow-13.0.0 nautilus_trader-1.231.0 py-rust-stemmers-0.1.8 qdldl-0.1.9.post1 zlib-ng-1.0.0 pytz-2026.6\ncopy / /app\n")
    assert dl.lock_from_log(log) == [("nautilus_trader", "1.231.0"), ("Pillow", "13.0.0"), ("py-rust-stemmers", "0.1.8"), ("pytz", "2026.6"),
                                     ("qdldl", "0.1.9.post1"), ("zlib-ng", "1.0.0")]
    with pytest.raises(ValueError):
        dl.lock_from_log("nothing here")
    rebuilt = "\n".join(f"{n}=={v}" for n, v in dl.lock_from_log("Successfully installed " + " ".join(f"{n}-{v}" for n, v in dl.parse_lock(LOCK).values())))
    assert dl.parse_lock(rebuilt) == dl.parse_lock(LOCK), "lock → 日志的写法 → lock,一个不差"
