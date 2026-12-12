import os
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
    assert f"-q --junitxml={JUNIT} || {{" in big[0], "大 pytest 行不再落 junit —— 每个测试花了多久又没人知道了"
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


def test_this_machine_is_local_and_everything_else_is_named():
    from tests import _net_note_target, net_who
    for local in (("127.0.0.1", 8080), ("127.9.9.9", 1), "localhost", "LOCALHOST", "testserver", "::1", ("::1", 80, 0, 0), None, "", b"localhost", "0.0.0.0"):
        assert _net_note_target(local) == "", local
    assert _net_note_target(("10.0.0.5", 443)) == "10.0.0.5"
    assert _net_note_target("Example.Supabase.co") == "example.supabase.co"
    assert _net_note_target(b"api.example.com") == "api.example.com"
    assert _net_note_target("test") == "test", "一个字的假主机名也算往外连 —— 12-09 那台机器的 DNS 把它解析到了公网地址"
    assert net_who("tests/test_a.py::test_b (call)", ["x"]) == "tests/test_a.py::test_b"
    assert net_who("tests/test_a.py::test_b[p (q)] (teardown)", ["x"]) == "tests/test_a.py::test_b[p"   # 名字里带括号的只影响它自己,且仍不在名单上
    assert net_who(None, ["/Users/x/Projects/looloomi-ai/tests/test_z.py"]) == "tests/test_z.py"
    assert net_who("", ["/usr/lib/python3/site-packages/pytest/__main__.py", "tests/a.py"]).endswith("pytest/__main__.py")
    assert net_who(None, []) == "(unknown)"


def test_the_two_lists_are_disjoint_written_and_point_at_real_tests():
    """名单是写下来的决定:① 两张不重叠;② ONLINE_BY_DESIGN 每一项都有成句的理由;③ 每一项指向的文件与测试函数真的存在
    (改名 / 删掉之后名单不许悄悄留着一个什么都不指的条目)。"""
    import re

    from tests import KNOWN_REACHERS, ONLINE_BY_DESIGN
    assert not set(ONLINE_BY_DESIGN) & set(KNOWN_REACHERS)
    assert len(set(KNOWN_REACHERS)) == len(KNOWN_REACHERS)
    assert all(len(why) >= 20 for why in ONLINE_BY_DESIGN.values())
    for who in list(ONLINE_BY_DESIGN) + list(KNOWN_REACHERS):
        path, _, fn = who.partition("::")
        f = ROOT / path
        assert f.exists(), who
        if fn:
            assert re.search(rf"^(async )?def {re.escape(fn)}\(", f.read_text(encoding="utf-8"), re.M), who
    assert len(KNOWN_REACHERS) <= 11, "只减不增(12-09 量到 18 个;修掉 1 个,6 个被默认关掉)"


def test_property_the_verdict_is_red_exactly_for_what_is_on_no_list():
    """随机生成一轮记录与两张名单:① ok ⇔ 没有名单外的测试往外连、且没有名单外的连接被放行;② new / online / blocked_known
    三组互不相交、并起来就是这一轮往外连的全部;③ 坏行不影响裁决;④ 空记录(没人往外连)= ok。"""
    import json
    import random

    from scripts.preflight_profile import network_verdict
    rng = random.Random(987)
    names = [f"tests/test_{c}.py::test_{i}" for c in "abcd" for i in range(3)] + [f"tests/test_m{i}.py" for i in range(4)]
    assert network_verdict("", names[:2], names[2:4])["ok"]
    for _ in range(400):
        online = set(rng.sample(names, rng.randint(0, 4)))
        known = set(rng.sample([n for n in names if n not in online], rng.randint(0, 5)))
        lines, seen, leaked = [], set(), set()
        for _i in range(rng.randint(0, 30)):
            if rng.random() < 0.1:
                lines.append(rng.choice(["{bad", "[]", ""]))
                continue
            who = rng.choice(names)
            blocked = who not in online if rng.random() < 0.9 else rng.choice([True, False])
            lines.append(json.dumps({"who": who + rng.choice(["", " (call)", " (setup)"]), "kind": "dns", "host": "h.example", "blocked": blocked}))
            seen.add(who)
            if blocked is False and who not in online:
                leaked.add(who)
        v = network_verdict("\n".join(lines), online, known)
        assert v["new"] == sorted(seen - online - known) and v["leaked"] == sorted(leaked)
        assert v["ok"] == (not v["new"] and not v["leaked"])
        groups = [set(v["new"]), set(v["online"]), set(v["blocked_known"])]
        assert set().union(*groups) == seen and sum(len(g) for g in groups) == len(seen)
        assert set(v["quiet_known"]) == known - seen


def test_the_gate_refuses_what_is_not_listed_and_lets_this_machine_through(tmp_path):
    """行为(另起一个门模式的进程,不碰真网络):① 名单外的测试查一个外部主机名 ⇒ 当场 gaierror,真的解析器一次都没被调到;
    ② 直接按 IP 连 ⇒ 当场 OSError;③ 本机的假服务照常连得上;④ 名单上的测试 ⇒ 请求原样交给真的解析器;
    ⑤ 每一次外部尝试都记了下来,带着是谁、有没有被拦;⑥ 不在门模式 ⇒ 什么都不装。"""
    import json
    import subprocess
    import sys
    code = r'''
import json, os, socket, sys, threading, http.server
sys.path.insert(0, os.environ["REPO"])
import tests
calls = []
out = {"installed": hasattr(tests, "_gated_connect")}
if out["installed"]:
    real = tests._real_getaddrinfo
    tests._real_getaddrinfo = lambda host, *a, **k: (calls.append(host) if host != "127.0.0.1" else None, real("127.0.0.1", 80))[1]
    tests._NET_LOG = os.environ["LOG"]
def tryit(fn):
    try:
        fn(); return "ok"
    except socket.gaierror: return "gaierror"
    except OSError: return "oserror"
def raw():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM); s.settimeout(3)
    try: s.connect(("10.255.255.1", 9))
    finally: s.close()
out["dns"] = tryit(lambda: socket.getaddrinfo("db.example.com", 443)) if out["installed"] else "skipped"
out["ip"] = tryit(raw) if os.environ.get("TRY_IP") == "1" else "skipped"
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler)
threading.Thread(target=srv.handle_request, daemon=True).start()
out["local"] = tryit(lambda: socket.create_connection(("127.0.0.1", srv.server_address[1]), timeout=3).close())
out["real_resolver_calls"] = calls
print(json.dumps(out))
'''
    repo = str(ROOT)

    def run(gate: bool, current: str, try_ip: bool = False):
        log = tmp_path / f"log_{gate}_{try_ip}_{len(current)}.jsonl"
        env = {k: v for k, v in os.environ.items() if k not in ("DISABLE_BACKGROUND_LOOPS", "PYTEST_CURRENT_TEST", "TRY_IP")}
        env.update({"REPO": repo, "LOG": str(log)})
        if gate:
            env["DISABLE_BACKGROUND_LOOPS"] = "1"
        if try_ip:
            env["TRY_IP"] = "1"
        if current:
            env["PYTEST_CURRENT_TEST"] = current
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, env=env, cwd=str(tmp_path))
        assert r.returncode == 0, r.stderr[-600:]
        rows = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
        return json.loads(r.stdout.strip().splitlines()[-1]), rows

    out, rows = run(True, "tests/test_someone.py::test_new (call)", try_ip=True)
    assert out == {"installed": True, "dns": "gaierror", "ip": "oserror", "local": "ok", "real_resolver_calls": []}, out
    assert [(r["who"], r["kind"], r["host"], r["blocked"]) for r in rows] == [
        ("tests/test_someone.py::test_new", "dns", "db.example.com", True),
        ("tests/test_someone.py::test_new", "connect", "10.255.255.1", True)], rows

    from tests import ONLINE_BY_DESIGN
    listed = next(k for k in ONLINE_BY_DESIGN if "::" in k)
    out, rows = run(True, listed + " (call)")
    assert out["dns"] == "ok" and out["local"] == "ok" and out["real_resolver_calls"] == ["db.example.com"], out
    assert rows and rows[0]["who"] == listed and rows[0]["blocked"] is False

    out, rows = run(False, "tests/test_someone.py::test_new (call)")
    assert out["installed"] is False and out["local"] == "ok" and rows == [], "不在门模式,测试包什么都不装"


def test_the_gate_times_its_own_commands():
    """S-984:门自己记每条命令的开始时刻。守:① 装在 `cd` 到仓库根之后(否则相对路径落到别处);② 它自己失败不让门失败;
    ③ 有 EXIT 收尾(否则最后一条命令没有终点);④ 每次开跑先清空;⑤ 记的是命令原文,不只是行号。"""
    gate = (ROOT / "scripts" / "preflight.sh").read_text(encoding="utf-8")
    assert gate.index('cd "$(dirname "$0")/.."') < gate.index("trap '_pf_step \"$LINENO\"' DEBUG"), "trap 必须在 cd 之后"
    traps = [ln for ln in gate.splitlines() if ln.lstrip().startswith("trap ")]
    assert len(traps) == 2 and traps[0].endswith("' DEBUG") and traps[1].endswith("' EXIT"), "门里没有别的 trap 会把这两个顶掉"
    body = gate.split("_pf_step() {", 1)[1].split("\n}", 1)[0]
    assert "BASH_COMMAND" in body and "2>/dev/null || true" in body and "2>/dev/null || true" in traps[1], "记录写不进去时门照常跑"
    assert "{ : > _reports/preflight_steps.tsv; } 2>/dev/null || true" in gate


def _trap_setup() -> str:
    gate = (ROOT / "scripts" / "preflight.sh").read_text(encoding="utf-8")
    a = gate.index("mkdir -p _reports 2>/dev/null || true")
    return gate[a:gate.index("' EXIT\n", a) + len("' EXIT\n")]


def test_the_trap_really_times_a_script_and_changes_nothing_else(tmp_path):
    """行为:把门里那几行原样装进一个小脚本(set -euo pipefail、失败后 `|| { …; exit 1; }`、循环、函数、多行命令),
    ① 输出与退出码和不装 trap 时一模一样;② 每条命令都留下了自己的原文;③ 最后一条是 EXIT;
    ④ 时刻有小数的 bash(5.x)上,睡 0.5 秒的那一条排第一。macOS 自带的 bash 3.2 只有整数秒,那里只验前三条。"""
    import subprocess

    from scripts.preflight_profile import steps_from_trace
    body = ('echo one\nsleep 0.5\nfor i in 1 2; do echo "loop $i"; done\nf() { echo in-f; }\nf\n'
            'false || {\n  echo handled; }\npython3 -c "import sys; sys.exit(3)" || {\n  echo "✗ step failed"; exit 1; }\necho never\n')
    plain = "set -euo pipefail\n" + body
    traced = "set -euo pipefail\n" + _trap_setup() + body
    r0 = subprocess.run(["bash", "-c", plain, "x"], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    r1 = subprocess.run(["bash", "-c", traced, "x"], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert (r1.returncode, r1.stdout, r1.stderr) == (r0.returncode, r0.stdout, r0.stderr)
    assert r0.returncode == 1 and "handled" in r0.stdout and "✗ step failed" in r0.stdout and "never" not in r0.stdout
    trace = (tmp_path / "_reports" / "preflight_steps.tsv").read_text(encoding="utf-8")
    rows = [ln.split("\t") for ln in trace.splitlines()]
    assert all(len(r) == 3 for r in rows), rows[:3]
    texts = [r[2] for r in rows]
    for want in ("echo one", "sleep 0.5", "false", "f"):
        assert want in texts, (want, texts)
    assert any(t.startswith("python3 -c") for t in texts) and "echo never" not in texts
    assert rows[-1][1:] == ["0", "(exit)"], rows[-1]
    out = steps_from_trace(trace, top=50)
    assert out["total_s"] >= 0 and out["n_records"] == len(rows)
    if "." in rows[0][0]:
        assert out["steps"][0][2] == "sleep 0.5" and 0.4 <= out["steps"][0][0] <= 3.0, out["steps"][:3]


def test_property_step_times_partition_the_run():
    """随机生成一份记录:① 各条命令耗时之和 = 首尾相隔;② 同一条命令多次执行合并、次数对;③ 按秒降序;
    ④ 坏行不影响结果;⑤ EXIT 那一条不出现在表里;⑥ 行号不参与归并(同一条命令在不同行号下仍是同一条)。"""
    import random

    from scripts.preflight_profile import steps_from_trace
    rng = random.Random(984)
    for _ in range(300):
        t, rows, want, count = 100.0, [], {}, {}
        for _i in range(rng.randint(1, 60)):
            cmd = f"python3 -m tests.test_{rng.randint(1, 12)}"
            rows.append(f"{t:.3f}\t{rng.randint(1, 2300)}\t{cmd}")
            if rng.random() < 0.1:
                rows.append(rng.choice(["garbage", "", "12.0\tx\tcmd"]))
            dt_ = round(rng.choice([0.0, 0.01, rng.random() * 5, rng.random() * 300]), 3)
            want[cmd] = want.get(cmd, 0.0) + dt_
            count[cmd] = count.get(cmd, 0) + 1
            t += dt_
        rows.append(f"{t:.3f}\t0\t(exit)")
        r = steps_from_trace("\n".join(rows), top=1000)
        assert abs(r["total_s"] - (t - 100.0)) < 0.02
        assert abs(sum(x[0] for x in r["steps"]) - r["total_s"]) < 0.01 * (len(r["steps"]) + 2)
        assert [x[0] for x in r["steps"]] == sorted((x[0] for x in r["steps"]), reverse=True)
        assert {x[2]: x[1] for x in r["steps"]} == count and "(exit)" not in {x[2] for x in r["steps"]}
        for sec, _n, text in r["steps"]:
            assert abs(sec - want[text]) < 0.02




def test_property_the_memoised_code_only_is_the_same_function():
    """S-984:`code_only` 加了按原文记忆。性质:对随机拼出来的源码(注释、docstring、语法错的、空的、带中文的),
    记忆版与原函数逐字相同;同一份源码调两次返回的是同一个结果;行数保持不变。"""
    import random

    from scripts._source import code_only
    raw = code_only.__wrapped__
    rng = random.Random(984)
    pieces = ['x = 1  # 注释', '"""模块 docstring"""', 'def f():\n    """doc"""\n    return "#不是注释"', "import os", "",
              "y = (1,\n     2)  # 多行", "class A:\n    'doc'\n    z = 2  # tail", "def broken(:", "# 只有注释", "s = 'a # b'"]
    for _ in range(300):
        src = "\n".join(rng.choice(pieces) for _i in range(rng.randint(0, 8)))
        a, b = code_only(src), raw(src)
        assert a == b and code_only(src) is a
        assert a.count("\n") == src.count("\n")
    real = (ROOT / "scripts" / "_source.py").read_text(encoding="utf-8")
    assert code_only(real) == raw(real) and "纯函数,按源码原文记忆" not in code_only(real)
