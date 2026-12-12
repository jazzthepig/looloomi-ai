"""只在运行时用得到的路径变了才部署(S-859;Jazz 11-14)。清单只有一份(`scripts/deploy_paths.py`),`railway.json`、等部署的脚本、提交机器人都跟它走。"""
import importlib.util
import json
import pathlib
import re
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


dp = _load("deploy_paths", "scripts/deploy_paths.py")


def test_railway_json_says_exactly_what_the_list_says():
    assert json.loads((ROOT / "railway.json").read_text(encoding="utf-8")) == dp.railway_config()
    for pat in dp.PATTERNS:
        assert pat.startswith("/") and (pat.endswith("/**") or "*" not in pat or re.fullmatch(r"/[\w./-]+/\*\.\w+", pat)), f"只允许三种写法:{pat}"


def test_what_restarts_the_service_and_what_does_not():
    yes = ["src/api/main.py", "src/data/market/crowd_clock.py", "dashboard/dist/assets/app-1.js", "dashboard/src/App.jsx",
           "strategies/open_source/BreakoutStrategy.py", "paper_trading/specs/x.json", "scripts/trending_collector.py",
           "scripts/regime_call.py", "docs/research/scenarios/lane-a-T-375.json", "docs/research/scenarios/settlements/s.json",
           "requirements.txt", "Procfile", "nixpacks.toml", "railway.json"]
    no = ["PROJECT_STATE.md", "PROJECT_STATE_LOG.md", "MEMORY.md", "CLAUDE.md", "tasks/T-378.json", "tasks/BOARD.md",
          "tests/test_public_cache.py", "docs/research/s852_watch_v2.py", "docs/research/s852_results.json", "docs/SPINE.md",
          "migrations/2026-11-13_x.sql", "scripts/preflight.sh", "scripts/seth_bot/seth_bot.py", "scripts/lane_bot/lane_bot.py",
          "scripts/docs_gate.py", "scripts/deploy_switch.py", "scripts/preflight_profile.py", "scripts/lane_tokens.py", "scripts/deploy_paths.py",
          "scripts/deps_lock.py", "scripts/compute_regime_fitness.py", "scripts/supabase_all_tables.sql", "scripts/new_tool.py",
          "requirements.in", "requirements.lock",
          ".claude/skills/deploy-workflow/SKILL.md", "functions/api/[[path]].js", "deploy/executor/write_env.sh", "src_backup/x.py"]
    for p in yes:
        assert dp.touches_runtime([p]), f"该触发部署:{p}"
    for p in no:
        assert not dp.touches_runtime([p]), f"不该触发部署:{p}"
    assert dp.touches_runtime(["PROJECT_STATE.md", "src/api/swr.py"]) and not dp.touches_runtime([])


def test_every_repo_path_the_running_service_reads_is_on_the_list():
    """清单按「运行时读不读」定。情景文件由部署后的入账循环读;路由 import 的 scripts 模块要跟着部署。"""
    from src.data.evaluation import scenario_ledger as sl
    assert dp.touches_runtime([sl.SCENARIO_DIR + "/x.json"]) and dp.touches_runtime([sl.SETTLE_DIR + "/x.json"])
    mods = set()
    for p in (ROOT / "src" / "api").rglob("*.py"):
        mods |= set(re.findall(r"^\s*(?:from|import)\s+scripts\.([A-Za-z_]\w*)", p.read_text(encoding="utf-8", errors="ignore"), flags=re.M))
    assert mods, "前提:路由确实 import 了 scripts 下的模块"
    for m in mods:
        assert dp.touches_runtime([f"scripts/{m}.py"]), f"scripts/{m}.py 被运行时 import,必须在清单里"


def test_the_scripts_on_the_deploy_list_are_exactly_the_ones_the_running_code_names():
    """S-997:清单里不再有整层 `/scripts/*.py`。每轮重扫 `src/`(import + 代码字符串里的脚本路径,沿脚本彼此的 import 到闭包):
    扫到而清单里没有 ⇒ 那个脚本改了生产不会跟着部署;清单里有而没人点名 ⇒ 改它白白重启一次。两头都红。"""
    refs = dp.runtime_script_refs()
    assert "trending_collector.py" in refs and any(f.startswith("src/api/") for f in refs["trending_collector.py"])
    missing = sorted(set(refs) - set(dp.RUNTIME_SCRIPTS))
    assert not missing, f"运行时点名了、清单里没有:{ {m: refs[m][:2] for m in missing} } —— 加进 scripts/deploy_paths.RUNTIME_SCRIPTS"
    stale = sorted(set(dp.RUNTIME_SCRIPTS) - set(refs))
    assert not stale, f"清单里有、已经没有代码点名:{stale} —— 从 RUNTIME_SCRIPTS 里删掉"
    assert not any("*" in p for p in dp.PATTERNS if p.startswith("/scripts/")), "scripts 下不许再有通配"
    for name in dp.RUNTIME_SCRIPTS:
        assert (ROOT / "scripts" / name).is_file() and dp.touches_runtime([f"scripts/{name}"]), name


def test_the_scan_sees_imports_and_code_strings_but_not_docstrings_or_comments(tmp_path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "src" / "pkg").mkdir(parents=True)
    for n in ("a_imported.py", "b_from.py", "c_string.py", "d_doc_only.py", "e_comment_only.py", "f_sibling.py", "g.sql", "h_unused.py"):
        (tmp_path / "scripts" / n).write_text("", encoding="utf-8")
    (tmp_path / "scripts" / "a_imported.py").write_text("import f_sibling\nfrom os import path\n", encoding="utf-8")
    (tmp_path / "src" / "pkg" / "m.py").write_text(
        '"""文档里提到 scripts/d_doc_only.py 不算。"""\n'
        "import scripts.a_imported\n"
        "def f():\n"
        '    """函数文档:scripts/d_doc_only.py"""\n'
        "    from scripts import b_from\n"
        "    # 注释里的 scripts/e_comment_only.py 不算\n"
        '    cmd = "python3 scripts/c_string.py --x"\n'
        '    sql = f"见 scripts/g.sql"\n'
        '    other = "myscripts/h_unused.py 与 scripts/nope.py 都不是"\n'
        "    return cmd, sql, other\n", encoding="utf-8")
    refs = dp.runtime_script_refs(tmp_path)
    assert sorted(refs) == ["a_imported.py", "b_from.py", "c_string.py", "f_sibling.py", "g.sql"], refs
    assert refs["f_sibling.py"] == ["scripts/a_imported.py"], "被点名的脚本自己 import 的兄弟脚本也要跟着部署"


def _git(cwd, *a):
    # S-903:带着 GIT_DIR / GIT_WORK_TREE 时 cwd 不起作用 —— 下面的 init / add -A / commit 会打在真仓库上
    # (11-23 就是这个函数在本地 main 上落了提交)。被测的 deploy_paths 也起 git 子进程 ⇒ 就地删变量,不只是传 env。
    from tests._git_env import scrub_git_env
    scrub_git_env()
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def test_is_current_means_no_runtime_path_differs(tmp_path):
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "t@t")
    _git(tmp_path, "config", "user.name", "t")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "code")
    live = _git(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "PROJECT_STATE.md").write_text("state\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "docs")
    assert dp.is_current(live, "HEAD", tmp_path), "只多了一个状态文件:线上那一版就是最新"
    (tmp_path / "src" / "a.py").write_text("x = 2\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "code2")
    assert not dp.is_current(live, "HEAD", tmp_path), "运行时路径变了:线上落后"
    assert not dp.is_current("0" * 40, "HEAD", tmp_path) and not dp.is_current("", "HEAD", tmp_path), "认不出的 sha 不算最新"


def test_divergent_lineages_are_judged_on_the_two_trees_not_the_merge_base(tmp_path):
    """两条血统分叉时,判「线上是不是最新」只看**两棵树的运行时内容差在哪**。

    **不许把 `changed_between` 改成三点**(`merge-base..want`)。三点只问「目标从分叉点起
    改了什么」,会把线上那一版多出来的运行时内容从比较里抹掉 —— 于是门会报「不用部署」,
    而线上跑的根本不是目标树的代码。**那是说谎,不是省事。**
    完整诊断(Q1「这次推送要不要部署」与 Q2「线上是不是最新」被混成一个问题、
    11-19 ~ 11-20 的假失败、待 Jazz 拍的拆分方案)见 `docs/DEPLOY_CHECK.md`。
    这里钉的正是这个语义:分叉时线上带的运行时内容必须被看见。
    """
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "t@t")
    _git(tmp_path, "config", "user.name", "t")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "base")
    base = _git(tmp_path, "rev-parse", "HEAD")
    # 血统一:线上那一版 —— 改了运行时
    (tmp_path / "src" / "a.py").write_text("x = 2\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "live-side")
    live = _git(tmp_path, "rev-parse", "HEAD")
    # 血统二:目标 —— 从分叉点起只改了状态文件
    _git(tmp_path, "checkout", "-q", base)
    (tmp_path / "PROJECT_STATE.md").write_text("state\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "target-side")
    want = _git(tmp_path, "rev-parse", "HEAD")
    # 两棵树直接比 ⇒ 线上多的那段运行时内容看得见 ⇒ 线上不是目标树的那一版
    diff = dp.changed_between(live, want, tmp_path)
    assert diff is not None and "src/a.py" in diff, "线上带的运行时改动必须在差集里(三点会把它抹掉 ⇒ 门会说谎)"
    assert not dp.is_current(live, want, tmp_path), "线上那棵树带运行时内容、目标树没有 ⇒ 不是最新"
    # 目标从分叉点起碰了运行时路径 ⇒ 更不是最新
    (tmp_path / "src" / "b.py").write_text("y = 1\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "target-runtime")
    want2 = _git(tmp_path, "rev-parse", "HEAD")
    assert not dp.is_current(live, want2, tmp_path), "目标改了运行时路径:线上落后,要部署"
    # 线上就是目标的祖先时(常态):两点列出目标自己改过的那些文件
    _git(tmp_path, "checkout", "-q", want2)
    (tmp_path / "src" / "c.py").write_text("z = 1\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "target-more")
    want3 = _git(tmp_path, "rev-parse", "HEAD")
    assert dp.changed_between(want2, want3, tmp_path) == ["src/c.py"], "线上是目标的祖先时:只列目标自己改过的文件"
    assert not dp.is_current(want2, want3, tmp_path), "目标改了运行时路径 ⇒ 线上落后"


def test_the_bot_commits_runtime_changes_last_and_the_wait_script_uses_the_same_rule():
    bot = _load("seth_bot_for_test", "scripts/seth_bot/seth_bot.py")
    jobs = [{"paths": ["src/api/swr.py"]}, {"paths": ["PROJECT_STATE.md"]}, {"paths": ["dashboard/dist"]}, {"paths": ["tasks/T-1.json"]}]
    order = sorted(range(len(jobs)), key=lambda k: bot._touches_runtime(jobs[k]["paths"]))
    assert order == [1, 3, 0, 2], "不碰运行时的先提交,碰的在后;各自内部顺序不变;目录路径(dashboard/dist)算碰"
    src = (ROOT / "scripts/seth_bot/seth_bot.py").read_text(encoding="utf-8")
    assert "live = sorted(live, key=lambda k: _touches_runtime(" in src
    for rel in ("scripts/wait_for_deploy.sh", "scripts/postdeploy_verify.sh"):
        assert "deploy_paths.py --is-current" in (ROOT / rel).read_text(encoding="utf-8"), rel
    assert "_runtime_current(live)" in (ROOT / "scripts/deploy_health_gate.py").read_text(encoding="utf-8")


def test_the_deploy_healthcheck_is_a_liveness_route_not_a_data_health_route(monkeypatch):
    """S-989:Railway 等探针回 2xx 才把流量切到新进程;超时 = 这次部署失败、旧版继续跑。所以探针必须是
    「进程能接请求就回 200」:① 它是真路由(不是被 SPA 兜底接住的页面);② 带着 Railway 探针的 Host 头也回 200;
    ③ **数据层降级、`/health` 回 503 的时候它仍然回 200** —— 否则库一出问题,连修复都部署不上去;④ 不被限流。"""
    from fastapi.testclient import TestClient

    import src.api.main as main
    from src.api.middleware import rate_limit
    cfg = dp.railway_config()["deploy"]
    assert cfg == {"healthcheckPath": dp.HEALTHCHECK_PATH, "healthcheckTimeout": dp.HEALTHCHECK_TIMEOUT_S}
    assert 30 <= dp.HEALTHCHECK_TIMEOUT_S <= 300, "太短 = 慢一点的开机被判失败;超过 300 没有意义(Railway 的默认上限)"
    assert dp.HEALTHCHECK_PATH not in ("/health", "/api/v1/health"), "这两条在数据层降级时回 503"
    assert rate_limit._is_exempt(dp.HEALTHCHECK_PATH), "探针被限流 = 部署失败"
    routes = {getattr(r, "path", None) for r in main.app.routes}
    assert dp.HEALTHCHECK_PATH in routes, "探针路径不是一条注册的路由"

    c = TestClient(main.app)
    monkeypatch.setattr(main, "_health_with_data_layer", lambda: {"status": "degraded", "why": "test"})
    assert c.get("/health").status_code == 503
    r = c.get(dp.HEALTHCHECK_PATH, headers={"host": dp.HEALTHCHECK_HOST})
    assert r.status_code == 200 and r.json()["ok"] is True
    assert r.headers["content-type"].startswith("application/json"), "回的是页面而不是探针 —— 被 SPA 兜底接住了"


def test_the_probe_says_which_build_answered_on_both_roads(monkeypatch):
    """每次部署的切换测量(scripts/deploy_switch.py)靠探针回答里的 `build` 分辨新旧进程:
    它必须与 loop_attempt 记的构建是同一个值;经 Cloudflare 的那条路(/api/v1/livez)回答相同、同样不被限流。"""
    from fastapi.testclient import TestClient

    import src.api.main as main
    from scripts import deploy_switch as ds
    from src.api import loop_beat
    from src.api.middleware import rate_limit
    monkeypatch.setenv("RAILWAY_GIT_COMMIT_SHA", "0123456789abcdef0123")
    c = TestClient(main.app)
    monkeypatch.setattr(main, "_health_with_data_layer", lambda: {"status": "degraded", "why": "test"})
    for name, url in ds.DEFAULT_TARGETS:
        path = "/" + url.split("/", 3)[3]
        assert rate_limit._is_exempt(path), f"{name}:{path} 每秒被问一次,不能进限流"
        r = c.get(path)
        assert r.status_code == 200 and r.json() == {"ok": True, "build": "01234567"} == {"ok": True, "build": loop_beat.build_sha()}, name
    proxied = {p.name for p in (ROOT / "functions").iterdir() if p.is_dir()}
    edge = dict(ds.DEFAULT_TARGETS)["edge"]
    assert edge.startswith("https://looloomi.ai/") and edge.split("/")[3] in proxied, "经 Cloudflare 的那条路必须落在 Pages 转发的前缀下,否则问到的是首页"


def test_the_gate_probes_the_same_path_railway_will():
    smoke = (ROOT / "scripts" / "smoke_test.py").read_text(encoding="utf-8")
    assert "from scripts.deploy_paths import HEALTHCHECK_HOST, HEALTHCHECK_PATH" in smoke
    assert "client.get(HEALTHCHECK_PATH" in smoke and "h.status_code == 200" in smoke, "开机冒烟不再打部署探针"
