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


def test_the_gate_writes_per_test_time_and_the_profiler_reads_that_file():
    """S-984:门里最大的一行 pytest 自己把每个测试的耗时落文件 —— 不靠事后找人再跑一遍。仪表不能悄悄消失。"""
    from scripts.preflight_profile import JUNIT
    gate = (ROOT / "scripts" / "preflight.sh").read_text(encoding="utf-8")
    big = [ln for ln in gate.splitlines() if ln.startswith("python3 -m pytest tests/test_dossier_context.py ")]
    assert len(big) == 1
    assert f"--junitxml={JUNIT} || {{" in big[0], "大 pytest 行不再落 junit —— 每个测试花了多久又没人知道了"
    assert JUNIT.startswith("_reports/"), "落在不进仓的目录里"


def test_property_junit_totals_add_up_and_the_order_is_by_time():
    """随机生成一份 junit:① 每个测试都被数到,合计 = 各测试之和;② 两张表都按秒降序;③ 文件合计 = 该文件各测试之和;
    ④ 最慢的那个测试排第一,它所在的文件合计不小于它自己。"""
    import random
    from xml.sax.saxutils import quoteattr

    from scripts.preflight_profile import slowest_from_junit
    rng = random.Random(984)
    for _ in range(200):
        cases, truth = [], {}
        for i in range(rng.randint(1, 40)):
            f = f"tests.test_{rng.choice('abcdef')}"
            sec = round(rng.choice([0.0, 0.01, rng.random(), rng.random() * 400]), 3)
            name = f"test_{i}[{rng.choice(['x', 'a<b', '中文'])}]"
            cases.append(f"<testcase classname={quoteattr(f)} name={quoteattr(name)} time=\"{sec}\"/>")
            truth.setdefault(f.replace(".", "/") + ".py", []).append(sec)
        xml = "<testsuites><testsuite>" + "".join(cases) + "</testsuite></testsuites>"
        r = slowest_from_junit(xml, top=1000)
        assert r["n"] == len(cases)
        assert abs(r["total_s"] - sum(sum(v) for v in truth.values())) < 0.05
        secs = [s for s, _ in r["tests"]]
        assert secs == sorted(secs, reverse=True)
        fsecs = [s for s, _, _ in r["files"]]
        assert fsecs == sorted(fsecs, reverse=True)
        for s, f, n in r["files"]:
            assert n == len(truth[f]) and abs(s - sum(truth[f])) < 0.02
        top_s, top_name = r["tests"][0]
        assert abs(top_s - max(max(v) for v in truth.values())) < 0.006
        assert dict((f, s) for s, f, _ in r["files"])[top_name.split("::")[0]] >= top_s - 0.02


def test_property_the_network_record_groups_every_line_once():
    """S-987:记录器的 jsonl 读出来 —— ① 每个好行恰好数一次(按测试的合计 = 按主机的合计 = n);② 坏行只计数、不抛;
    ③ 同一个测试的 setup / call / teardown 归到同一个名字下;④ 两张表都按次数降序。"""
    import json
    import random

    from scripts.preflight_profile import network_attempts
    rng = random.Random(987)
    for _ in range(200):
        lines, good = [], 0
        for _i in range(rng.randint(0, 60)):
            if rng.random() < 0.1:
                lines.append(rng.choice(["{not json", "", "[]", '{"who": "x"}']))
                continue
            who = f"tests/test_{rng.choice('abc')}.py::test_{rng.randint(1, 3)} ({rng.choice(['setup', 'call', 'teardown'])})"
            lines.append(json.dumps({"who": who, "kind": rng.choice(["dns", "connect"]), "host": rng.choice(["a.example", "b.example", "10.0.0.1"])}))
            good += 1
        r = network_attempts("\n".join(lines))
        assert r["n"] == good == sum(c for c, _, _ in r["by_test"]) == sum(c for c, _ in r["by_host"])
        assert r["bad_lines"] == sum(1 for x in lines if x.strip() and x in ("{not json", "[]", '{"who": "x"}'))
        assert all(" (" not in w for _, w, _ in r["by_test"])
        assert [c for c, _, _ in r["by_test"]] == sorted((c for c, _, _ in r["by_test"]), reverse=True)
        for c, _w, hosts in r["by_test"]:
            assert c == sum(hosts.values())


def test_the_recorder_ignores_this_machine_and_names_everything_else():
    """本机地址(测试自己起的假服务、TestClient)不算往外打;其余一律记。记录器只在门模式下装,而且只记不拦。"""
    from tests import _net_note_target
    for local in (("127.0.0.1", 8080), ("127.9.9.9", 1), "localhost", "LOCALHOST", "testserver", "::1", ("::1", 80, 0, 0), None, "", b"localhost", "0.0.0.0"):
        assert _net_note_target(local) == "", local
    assert _net_note_target(("10.0.0.5", 443)) == "10.0.0.5"
    assert _net_note_target("Example.Supabase.co") == "example.supabase.co"
    assert _net_note_target(b"api.example.com") == "api.example.com"
    init = (ROOT / "tests" / "__init__.py").read_text(encoding="utf-8")
    tail = init.split("门里谁在往外打", 1)[1]
    assert "return _real_getaddrinfo(host, *args, **kwargs)" in tail and "return _real_connect(self, address)" in tail, "只记不拦"
    gate = (ROOT / "scripts" / "preflight.sh").read_text(encoding="utf-8")
    assert "rm -f _reports/preflight_network_attempts.jsonl" in gate, "每次开跑先清空,否则读到的是上一轮的"
