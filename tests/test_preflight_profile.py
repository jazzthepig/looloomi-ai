"""preflight 计时(T-486 / S-980):空白归给打出下一行的那一步;加起来等于总时长;计时脚本不碰门本身。"""
import random
from pathlib import Path

from scripts.preflight_profile import gaps, summarize

ROOT = Path(__file__).resolve().parents[1]


def test_property_gaps_partition_the_run():
    """**性质**:每一行之前的等待 ≥ 0、按等待降序、全部加起来 = 最后一行有内容的输出出现的时刻(时间一秒不丢、不重)。"""
    rng = random.Random(980)
    for _ in range(300):
        t, stamped = 0.0, []
        for i in range(rng.randint(1, 80)):
            t += rng.choice([0.0, 0.01, 0.5, 3.0, 90.0])
            stamped.append((t, rng.choice(["\n", f"  ✓ step {i}\n", f"FAILED {i}\n", "   \n"])))
        g = gaps(stamped)
        last = max((x for x, line in stamped if line.strip()), default=0.0)
        assert all(w >= 0 for w, _, _ in g)
        assert [w for w, _, _ in g] == sorted((w for w, _, _ in g), reverse=True)
        assert abs(sum(w for w, _, _ in g) - last) < 1e-6 * max(1.0, last) + 0.02 * len(g)   # 每步四舍五入到 0.01
        assert len(g) == sum(1 for _, line in stamped if line.strip())


def test_the_slow_step_is_named_first():
    st = [(0.1, "start\n"), (5.1, "  ✓ a\n"), (5.2, "\n"), (65.2, "  ✓ slow\n"), (66.0, "PREFLIGHT PASSED\n")]
    assert gaps(st)[0] == (60.1, 65.2, "  ✓ slow")
    text = summarize(st, 2)
    assert "总时长 66 秒" in text and text.splitlines()[2].strip().startswith("60.1")


def test_the_profiler_runs_the_gate_as_is():
    src = (ROOT / "scripts" / "preflight_profile.py").read_text(encoding="utf-8")
    assert '["bash", "-c", script, "scripts/preflight.sh"]' in src, "与 seth_bot 同一个办法:整份读进内存再交给 bash"
    assert "write_text" not in src.split("def run(")[1].split("def main(")[0], "run() 里不写任何文件"
    assert 'preflight.sh").write' not in src


def test_property_the_child_environment_differs_only_in_the_three_keys():
    """S-984:--durations 只经环境变量加一个 pytest 选项。性质:任意环境、任意开关组合下,交给 preflight 的环境与调用者的
    只可能在 PREFLIGHT_ONLINE / INTERNAL_TOKEN / PYTEST_ADDOPTS 三个键上不同;不传 --durations 就一个字不加;调用者的环境不被改。"""
    import random

    from scripts.preflight_profile import child_env
    rng = random.Random(984)
    keys = ["PATH", "HOME", "SUPABASE_KEY", "INTERNAL_TOKEN", "PYTEST_ADDOPTS", "PREFLIGHT_ONLINE", "X"]
    for _ in range(400):
        base = {k: rng.choice(["", "1", "-q", "a b"]) for k in keys if rng.random() < 0.6}
        before = dict(base)
        online, n = rng.random() < 0.5, rng.choice([0, 0, 1, 25])
        env = child_env(base, online, n)
        assert base == before
        changed = {k for k in set(base) | set(env) if base.get(k) != env.get(k)}
        assert changed <= {"PREFLIGHT_ONLINE", "INTERNAL_TOKEN", "PYTEST_ADDOPTS"}, changed
        assert "INTERNAL_TOKEN" not in env
        if n == 0:
            assert env.get("PYTEST_ADDOPTS") == base.get("PYTEST_ADDOPTS")
        else:
            assert env["PYTEST_ADDOPTS"].endswith(f"--durations={n}")
            assert env["PYTEST_ADDOPTS"].startswith(base.get("PYTEST_ADDOPTS", "").strip())
        if online:
            assert env["PREFLIGHT_ONLINE"] == "1"
