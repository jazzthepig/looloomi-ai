"""每一次部署自己量切换(S-989):换构建的那几秒里有没有请求没人答。

为什么有这个文件:这个量我手动掐点量了四次,三次没赶上;而 12-10 那次从 Railway 的请求日志看,
切换前后 4 分半里线上一个请求都没有 —— 「没看到失败」什么都不说明。现在由 `scripts/wait_for_deploy.sh`
在每次推送后自己起采样器(`scripts/deploy_switch.py`)。这里钉住:结论怎么从采样算出来、什么时候停、
以及 shell 那一层真的把它起起来又收得了尾(最后一条用本机的一个假服务把整条链跑一遍)。
"""
from __future__ import annotations

import json
import os
import random
import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from scripts import deploy_switch as ds

ROOT = Path(__file__).resolve().parents[1]
OLD, NEW = "0ld0ld0l", "8c21b342"


def _reference_longest(rows, name):
    """另一种写法的「最长没人答」:先切出每一段连续的失败,再量它两侧。"""
    mine = sorted(r for r in rows if r[1] == name)
    best, i = 0.0, 0
    while i < len(mine):
        if not ds.unanswered(mine[i][2]):
            i += 1
            continue
        j = i
        while j + 1 < len(mine) and ds.unanswered(mine[j + 1][2]):
            j += 1
        left = mine[i - 1][0] if i > 0 else mine[i][0]
        right = mine[j + 1][0] if j + 1 < len(mine) else mine[j][0]
        best = max(best, right - left)
        i = j + 1
    return best


def _random_rows(rng):
    rows, t = [], 1_800_000_000.0
    flip = rng.randint(0, 40)
    for k in range(rng.randint(0, 60)):
        t += rng.choice([0.5, 1.0, 1.0, 4.2])
        for name in ("edge", "direct")[: rng.randint(1, 2)]:
            status = rng.choice([200, 200, 200, 200, 200, 404, 0, 502, 503])
            build = "" if status != 200 else (NEW if k >= flip and rng.random() < 0.9 else rng.choice([OLD, OLD, ""]))
            rows.append((t + (0.3 if name == "direct" else 0.0), name, status, rng.random() * 4, build))
    return rows


def test_what_counts_as_nobody_answering():
    assert all(ds.unanswered(s) for s in (0, 500, 502, 503, 504))
    assert not any(ds.unanswered(s) for s in (200, 204, 301, 401, 404, 429)), "旧构建没有这条路由时回的 404 是一个活着的进程答的"


def test_property_the_summary_counts_and_measures_exactly_what_the_samples_show():
    rng = random.Random(989)
    for _ in range(400):
        rows = _random_rows(rng)
        s = ds.summarize(rows, NEW)
        shuffled = rows[:]
        rng.shuffle(shuffled)
        assert ds.summarize(shuffled, NEW) == s, "结论不依赖采样写进来的次序"
        assert s["n"] == len(rows) and s["failed"] == sum(ds.unanswered(r[2]) for r in rows)
        assert s["failed"] == sum(t["failed"] for t in s["targets"].values())
        for name, t in s["targets"].items():
            mine = sorted(r for r in rows if r[1] == name)
            assert t["n"] == len(mine) and t["failed"] == sum(ds.unanswered(r[2]) for r in mine)
            assert abs(t["longest_unanswered_s"] - _reference_longest(rows, name)) < 2e-3
            assert (t["failed"] == 0) == (t["failed_at"] == []) and (t["failed"] > 0 or t["longest_unanswered_s"] == 0)
            assert all(a != b for a, b in zip(t["builds"], t["builds"][1:])), "相邻相同的构建合并"
            assert set(t["builds"]) == {r[4] or "?" for r in mine if not ds.unanswered(r[2])}
            assert t["both_s"] >= 0
        firsts = [r[0] for r in rows if r[4] == NEW and not ds.unanswered(r[2])]
        want_switched = bool(firsts) and any(r[0] < min(firsts) and r[4] != NEW and not ds.unanswered(r[2]) for r in rows)
        assert s["switched"] == want_switched


def test_the_gap_measured_on_12_09_reads_as_three_unanswered_requests_and_fifteen_seconds():
    """12-09 16:04 UTC 那次(没有探针):每 0.7 秒一问,连续三个请求各等满超时 —— 约 15 秒没有进程接请求。"""
    t0, rows = 1_800_000_000.0, []
    for k in range(5):
        rows.append((t0 + 0.7 * k, "edge", 200, 0.3, OLD))
    last_ok = rows[-1][0]
    for k in range(3):
        rows.append((last_ok + 0.7 + 4.7 * k, "edge", 0, 4.0, ""))
    back = last_ok + 0.7 + 4.7 * 3
    for k in range(5):
        rows.append((back + 0.7 * k, "edge", 200, 0.3, NEW))
    s = ds.summarize(rows, NEW)
    e = s["targets"]["edge"]
    assert s["switched"] and s["failed"] == 3 and e["builds"] == [OLD, NEW] and e["both_s"] == 0
    assert abs(e["longest_unanswered_s"] - (back - last_ok)) < 1e-6 and 14 < e["longest_unanswered_s"] < 16
    assert ds.one_line(s).startswith("✗") and "3 没人答" in ds.one_line(s)
    clean = [r for r in rows if r[2] == 200]
    assert ds.one_line(ds.summarize(clean, NEW)).startswith("✓")
    assert "没有换构建" in ds.one_line(ds.summarize([r for r in rows if r[4] == OLD], NEW)) and ds.one_line(ds.summarize([], NEW))


class _World:
    """假的时钟 + 假的服务:第 flip 秒起由新构建答;down 里的秒数没人答。"""

    def __init__(self, flip: float, down=(), latency: float = 0.05):
        self.t, self.flip, self.down, self.latency, self.asked = 1000.0, 1000.0 + flip, {1000.0 + d for d in down}, latency, 0

    def clock(self):
        return self.t

    def sleep(self, s):
        self.t += s

    def fetch(self, url):
        self.asked += 1
        self.t += self.latency
        if int(self.t) in {int(d) for d in self.down}:
            return 0, ""
        return 200, (NEW if self.t >= self.flip else OLD)


def test_told_the_build_is_live_the_sampler_keeps_going_for_the_tail_even_if_it_has_not_seen_the_switch_yet():
    """调用方看到新构建上线的那一秒,采样器最近一次问到的可能还是旧的 —— 这时停下,这次切换就没有记录。"""
    w = _World(flip=3.5)
    rows = ds.watch(NEW, stop=lambda: ds.LIVE if w.t >= 1002 else None, max_seconds=600, fetch_=w.fetch, clock=w.clock, sleep=w.sleep, tail=10)
    assert ds.switched(rows, NEW), "停的那一刻(第 2 秒)还没见到新构建;尾巴里见到了"
    assert 11.5 <= rows[-1][0] - 1000 <= 13.5, "从被告知起再采 10 秒"
    s = ds.summarize(rows, NEW)
    assert s["failed"] == 0 and s["targets"]["edge"]["builds"] == [OLD, NEW]


def test_a_push_that_deploys_nothing_stops_at_once_and_a_dropped_second_is_counted():
    w = _World(flip=10 ** 9)
    rows = ds.watch(NEW, stop=lambda: "nodeploy" if w.t >= 1002 else None, max_seconds=600, fetch_=w.fetch, clock=w.clock, sleep=w.sleep)
    assert not ds.switched(rows, NEW) and rows[-1][0] - 1000 < 3.5, "不部署 ⇒ 不拖 20 秒的尾巴"
    w = _World(flip=5.0, down=(4,))
    rows = ds.watch(NEW, stop=lambda: ds.LIVE if w.t >= 1006 else None, max_seconds=600, fetch_=w.fetch, clock=w.clock, sleep=w.sleep, tail=3)
    s = ds.summarize(rows, NEW)
    assert s["switched"] and s["failed"] >= 1 and max(t["longest_unanswered_s"] for t in s["targets"].values()) > 1
    w = _World(flip=10 ** 9)
    rows = ds.watch(NEW, stop=lambda: None, max_seconds=30, fetch_=w.fetch, clock=w.clock, sleep=w.sleep)
    assert 29 <= rows[-1][0] - 1000 <= 31.5, "没人叫停也会在 max_seconds 停"
    assert all(abs((b[0] - a[0]) - 1.0) < 0.2 for a, b in zip(rows[::2], rows[2::2])), "一秒一轮"


def test_targets_parse_and_default():
    assert ds.targets_from("") == ds.DEFAULT_TARGETS and ds.targets_from(" , ") == ds.DEFAULT_TARGETS
    assert ds.targets_from("edge=http://127.0.0.1:9/a, direct=http://127.0.0.1:9/b") == (("edge", "http://127.0.0.1:9/a"), ("direct", "http://127.0.0.1:9/b"))
    assert {n for n, _ in ds.DEFAULT_TARGETS} == {"edge", "direct"}


def test_the_shell_script_reports_its_reason_before_its_last_line_and_the_bot_waits_long_enough():
    sh = (ROOT / "scripts" / "wait_for_deploy.sh").read_text(encoding="utf-8")
    assert sh.index("deploy_switch.py --watch") < sh.index("while ["), "采样器要在开始等之前起"
    for reason, line in (("live", 'echo "✅ live = ${WANT:0:8}"'), ("nodeploy", "这次推送不触发部署"), ("timeout", 'echo "✗ ')):
        assert sh.index(f"switch_done {reason}") < sh.index(line), f"{reason}:先收尾、再打最后一行(seth_bot 记的是最后一行)"
    assert sh.count("exit 0") == 2 and sh.count("exit 1") == 1, "多了一条出口 ⇒ 给它也接上 switch_done"
    bot = (ROOT / "scripts" / "seth_bot" / "seth_bot.py").read_text(encoding="utf-8")
    budget = int(re.search(r'\["bash", "scripts/wait_for_deploy\.sh"\].*?timeout=(\d+)', bot, re.S).group(1))
    assert budget >= 900 + ds.TAIL_S + 4 * ds.TIMEOUT_S + 20, "seth_bot 等 wait_for_deploy 的时间要装得下 900 秒 + 尾巴"


def test_end_to_end_the_real_shell_script_against_a_local_stand_in(tmp_path):
    """真的 `bash scripts/wait_for_deploy.sh` + 真的采样器进程,对着本机一个假服务:build-state 说目标构建已上线;
    两条入口各先由旧进程答一次,edge 中间有一次 503,之后新进程答。要看到:退出码 0、最后一行仍是「✅ live」、
    记录文件里多了一行(切换了、edge 一次没人答、direct 没有)、停止文件收走了。"""
    want = "8c21b342" + "0" * 32
    hits: dict[str, int] = {}
    lock = threading.Lock()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            path = self.path.split("?")[0]
            with lock:
                hits[path] = hits.get(path, 0) + 1
                n = hits[path]
            if path == "/internal/build-state":
                code, body = 200, {"git_sha": want}
            elif path == "/api/v1/livez" and n == 2:
                code, body = 503, {"error": "no process"}
            elif path in ("/livez", "/api/v1/livez"):
                code, body = 200, {"ok": True, "build": OLD if n == 1 else want[:8]}
            else:
                code, body = 404, {}
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    env = {k: v for k, v in os.environ.items() if not k.startswith("DEPLOY_SWITCH")}
    env.update(COMETCLOUD_BASE=base, WANT_SHA=want, WAIT_SECONDS="30", TMPDIR=str(tmp_path), DEPLOY_SWITCH_DIR=str(tmp_path / "rep"),
               DEPLOY_SWITCH_TARGETS=f"edge={base}/api/v1/livez,direct={base}/livez", DEPLOY_SWITCH_TAIL_S="2.5",
               PATH=os.path.dirname(sys.executable) + os.pathsep + env.get("PATH", ""))
    try:
        p = subprocess.run(["bash", "scripts/wait_for_deploy.sh"], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    finally:
        srv.shutdown()
    lines = p.stdout.strip().splitlines()
    assert p.returncode == 0 and lines[-1] == "✅ live = 8c21b342", (p.returncode, p.stdout, p.stderr)
    assert any("切换到 8c21b342" in ln and "edge" in ln for ln in lines[:-1]), p.stdout
    rec = [json.loads(ln) for ln in (tmp_path / "rep" / "deploy_switch.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rec) == 1 and rec[0]["switched"] and rec[0]["want"] == "8c21b342"
    assert rec[0]["targets"]["edge"]["failed"] == 1 and rec[0]["targets"]["direct"]["failed"] == 0 and rec[0]["failed"] == 1
    assert rec[0]["targets"]["direct"]["builds"] == [OLD, "8c21b342"]
    assert not list(tmp_path.glob("deploy_switch_stop.*")) and not list(tmp_path.glob("deploy_switch_out.*")), "停止文件与输出文件收走了"
    assert (tmp_path / "rep" / "deploy_switch_raw.tsv").read_text(encoding="utf-8").count("\n") == rec[0]["n"]


def test_a_slow_answer_while_the_old_build_is_still_serving_is_not_blamed_on_the_deploy():
    """12-12:20 次切换里 5 次 direct 一问超时;3 次在新构建第一次回答之前 40 – 190 秒(之后旧构建照常答)。
    性质:旧构建在它之后还答过 ⇒ 记在「切换之前」,一行结论不打 ✗;落在最后一次旧回答与第一次新回答之间的仍是切换本身。"""
    t0, rows = 1_800_000_000.0, []
    rows.append((t0, "direct", 200, 0.3, OLD))
    rows.append((t0 + 1, "direct", 0, 4.0, ""))                 # 旧构建在答的时候,这一问慢了
    for k in range(2, 6):
        rows.append((t0 + k, "direct", 200, 0.3, OLD))
    for k in range(6, 10):
        rows.append((t0 + k, "direct", 200, 0.3, NEW))
    s = ds.summarize(rows, NEW)
    assert s["targets"]["direct"]["failed"] == 1 and s["targets"]["direct"]["failed_before_switch"] == 1
    line = ds.one_line(s)
    assert line.startswith("✓") and "与部署无关" in line
    during = [r for r in rows if r[0] != t0 + 1] + [(t0 + 5.5, "direct", 0, 4.0, "")]
    s2 = ds.summarize(during, NEW)
    assert s2["targets"]["direct"]["failed_before_switch"] == 0 and ds.one_line(s2).startswith("✗")
