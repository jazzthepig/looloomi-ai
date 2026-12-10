"""S-996:只改状态文档的提交走短闸(Jazz 12-10)。短闸比全闸少跑两百条,所以这里钉的是「它不可能少跑该跑的」:

- 资格:只有清单上的状态文档;差一个路径、写法不规整,都是全闸;清单上的文件没有一个会触发部署;
- 命令:短闸的每一条都是全闸里的原样一行,或全闸 pytest 行里的一个文件;
- 读者:12-10 用审计钩子在完整的树上量到的读者,都在短闸里;以后全闸自己每轮再量一遍(`--readers-check`);
- seth_bot:整批都只动状态文档才走短闸;合并永远全闸。
"""
from __future__ import annotations

import json
import random
import re
from pathlib import Path

from scripts import deploy_paths
from scripts import docs_gate as dg

ROOT = Path(__file__).resolve().parents[1]

#: 12-10 的量法:把全闸的 211 条命令在一份完整的树上各跑一遍(门模式),审计钩子记下每个进程打开的仓库内 .md / .json / .txt。
#: 读状态文档的测试只有这些(键 = 文档,值 = 读它的测试文件)。
MEASURED_2026_12_10 = {
    "PROJECT_STATE.md": {"tests/test_cold_start_contract.py", "tests/test_private_docs_untracked.py", "tests/test_no_secrets_in_tracked_files.py",
                         "tests/test_lessons.py", "tests/test_handoff_commands_are_runnable.py", "tests/test_no_secrets_in_tree.py"},
    "PROJECT_STATE_LOG.md": {"tests/test_cold_start_contract.py", "tests/test_private_docs_untracked.py", "tests/test_no_secrets_in_tracked_files.py",
                             "tests/test_lessons.py", "tests/test_no_secrets_in_tree.py"},
    "MEMORY.md": {"tests/test_cold_start_contract.py", "tests/test_private_docs_untracked.py", "tests/test_no_secrets_in_tracked_files.py",
                  "tests/test_no_secrets_in_tree.py"},
    "tasks/": {"tests/test_task_cards.py", "tests/test_private_docs_untracked.py", "tests/test_no_secrets_in_tracked_files.py",
               "tests/test_lane_bot.py", "tests/test_no_secrets_in_tree.py"},
}


def test_only_the_listed_state_documents_take_the_short_gate():
    for ok in ("PROJECT_STATE.md", "PROJECT_STATE_LOG.md", "MEMORY.md", "WEEKLY_REVIEW.md", "tasks/BOARD.md", "tasks/T-486.json"):
        assert dg.eligible_file(ok), ok
    for no in ("CLAUDE.md", "docs/SPINE.md", "docs/research/T-483.md", "REFUTATION_LEDGER.md", "railway.json", "requirements.txt",
               "tasks/readme.md", "tasks/T-1.json.bak", "tasks/sub/T-1.json", "tasks/T-1.py", "src/api/main.py", "scripts/docs_gate.py",
               "tests/test_docs_gate.py", "./PROJECT_STATE.md", "/abs/PROJECT_STATE.md", "tasks/../src/api/main.py", "tasks/",
               "PROJECT_STATE.md ", " MEMORY.md", "project_state.md", "tasks\\T-1.json", "~/MEMORY.md", "", "tasks/T-*.json/../x"):
        assert not dg.eligible_file(no), no
    assert dg.eligible(["PROJECT_STATE.md", "tasks/T-486.json", "tasks/BOARD.md"])
    assert not dg.eligible([]) and not dg.eligible(None) and not dg.eligible(["PROJECT_STATE.md", "src/api/main.py"])
    assert not dg.eligible(["PROJECT_STATE.md", 7]) and not dg.eligible_file(None)


def test_property_one_path_off_the_list_sends_the_whole_batch_to_the_full_gate():
    rng = random.Random(996)
    good = list(dg.ELIGIBLE_FILES) + [f"tasks/T-{n}.json" for n in (1, 59, 486, 1000)]
    bad = ["CLAUDE.md", "src/api/main.py", "docs/SPINE.md", "tasks/notes.md", "scripts/preflight.sh", "tests/test_x.py", "../PROJECT_STATE.md",
           "railway.json", "dashboard/dist/index.html", "tasks/T-9.json/", "MEMORY.md/x"]
    for _ in range(300):
        batch = rng.sample(good, rng.randint(1, len(good)))
        assert dg.eligible(batch)
        k = rng.randint(1, 3)
        mixed = batch + rng.sample(bad, k)
        rng.shuffle(mixed)
        assert not dg.eligible(mixed), mixed


def test_no_state_document_can_trigger_a_build():
    samples = list(dg.ELIGIBLE_FILES) + ["tasks/T-1.json", "tasks/T-486.json"]
    assert not deploy_paths.touches_runtime(samples), "走短闸的文件必须是 Railway 不为之部署的文件"
    for f in samples:
        assert not deploy_paths.touches_runtime([f]), f


def test_every_short_gate_command_is_something_the_full_gate_runs():
    full = dg.full_gate_commands((ROOT / "scripts" / "preflight.sh").read_text(encoding="utf-8"))
    for cmd in dg.COMMANDS:
        assert cmd in full, f"短闸里有全闸不跑的东西:{cmd}"
    assert len(set(dg.COMMANDS)) == len(dg.COMMANDS)
    for cmd in dg.COMMANDS:
        f = ROOT / dg.reader_file(cmd)
        assert f.is_file(), f
        if "pytest" in cmd:
            assert re.search(r"^(async )?def test_", f.read_text(encoding="utf-8"), re.M), f"{cmd}:用 pytest 调的文件里要有 test_ 函数(S-244)"


def test_the_measured_readers_are_all_in_the_short_gate():
    cov = dg.covered_readers()
    for doc, readers in MEASURED_2026_12_10.items():
        assert readers <= cov, f"{doc}:量到的读者 {sorted(readers - cov)} 不在短闸里"
    assert dg.reader_file("python3 -m tests.test_task_cards") == "tests/test_task_cards.py"
    assert dg.reader_file("python3 -m pytest tests/test_lane_bot.py -q") == "tests/test_lane_bot.py"
    assert dg.reader_file("tests/test_lessons.py::test_x[1]") == "tests/test_lessons.py" and dg.reader_file("tests/test_cold_start_contract.py") == "tests/test_cold_start_contract.py"


def test_a_reader_outside_the_list_is_named(tmp_path, capsys):
    rec = tmp_path / "reads.jsonl"
    rows = [{"who": "tests/test_cold_start_contract.py", "path": "PROJECT_STATE.md"},
            {"who": "tests/test_lane_bot.py::test_x", "path": "tasks/T-1.json"},
            {"who": "tests/test_new_thing.py::test_reads_state", "path": "PROJECT_STATE.md"},
            {"who": "tests/test_new_thing.py::test_reads_state", "path": "MEMORY.md"},
            {"who": "tests/test_other.py", "path": "docs/SPINE.md"}]                      # 不是状态文档:不算
    rec.write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n", encoding="utf-8")
    assert dg.unexpected_readers(rec.read_text(encoding="utf-8").splitlines()) == {"tests/test_new_thing.py": ["PROJECT_STATE.md", "MEMORY.md"]}
    assert dg.readers_check(rec) == 0 and "tests/test_new_thing.py" in capsys.readouterr().out, "先只报"
    assert dg.readers_check(rec, enforce=True) == 1
    rec.write_text(json.dumps(rows[0]) + "\n", encoding="utf-8")
    assert dg.readers_check(rec, enforce=True) == 0 and dg.readers_check(tmp_path / "missing.jsonl", enforce=True) == 0


def test_the_short_gate_stops_at_the_first_failure_and_says_passed_only_when_all_pass(tmp_path, capsys):
    ok = "python3 -c \"print('one')\""
    bad = "python3 -c \"import sys; print('boom'); sys.exit(3)\""
    never = f"python3 -c \"open(r'{tmp_path / 'ran'}', 'w').write('x')\""
    assert dg.run(tmp_path, (ok, ok)) == 0 and dg.PASSED in capsys.readouterr().out
    assert dg.run(tmp_path, (ok, bad, never)) == 1
    out = capsys.readouterr().out
    assert dg.PASSED not in out and "boom" in out and "FAILED" in out and not (tmp_path / "ran").exists()


def test_the_recorder_resolves_paths_against_the_repo_and_ignores_everything_outside():
    import tests as t
    root = "/repo/"
    assert t.doc_read_rel("/repo/PROJECT_STATE.md", root, "/anywhere") == "PROJECT_STATE.md"
    assert t.doc_read_rel("tasks/T-1.json", root, "/repo") == "tasks/T-1.json"
    assert t.doc_read_rel("../PROJECT_STATE.md", root, "/repo/tests") == "PROJECT_STATE.md"
    assert t.doc_read_rel("/elsewhere/PROJECT_STATE.md", root, "/repo") is None and t.doc_read_rel("/repository/MEMORY.md", root, "/") is None
    src = (ROOT / "tests" / "__init__.py").read_text(encoding="utf-8")
    assert "addaudithook(_doc_hook)" in src and "preflight_doc_reads.jsonl" in src
    pf = (ROOT / "scripts" / "preflight.sh").read_text(encoding="utf-8")
    assert pf.index("rm -f _reports/preflight_doc_reads.jsonl") < pf.index("python3 scripts/docs_gate.py --readers-check") < pf.rindex("PREFLIGHT PASSED")
    assert "python3 scripts/docs_gate.py --readers-check --enforce || {" in pf, "全闸对清单之外的读者是拦,不是只报"


def test_seth_bot_takes_the_short_gate_only_for_a_batch_of_state_documents_and_never_for_a_merge():
    import scripts.seth_bot.seth_bot as sb
    assert sb.docs_only(["PROJECT_STATE.md", "tasks/BOARD.md"]) and not sb.docs_only(["PROJECT_STATE.md", "src/api/main.py"]) and not sb.docs_only([])
    src = (ROOT / "scripts" / "seth_bot" / "seth_bot.py").read_text(encoding="utf-8")
    assert src.count("(preflight_docs if short else preflight)(ROOT)") == 2, "单个提交与成批提交各一处"
    assert len(re.findall(r"\bpreflight_docs\b", src)) == 3, "短闸只有一个定义、两处选用,别处没有入口"
    batch = src[src.index("def do_commit_batch"):src.index("def do_commit_batch") + 3000]
    assert 'all(not jobs[k].get("untrack") for k in live) and docs_only(' in batch
    merge = src[src.index("ok, out = preflight(wt)") - 200:src.index("ok, out = preflight(wt)") + 60]
    assert "preflight_docs" not in merge, "合并 lane 分支永远全闸"
    assert '"DOCS GATE PASSED" in out' in src and dg.PASSED == "DOCS GATE PASSED"
