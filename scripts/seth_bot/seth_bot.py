"""Seth 的 Mac 侧执行器(S-500)—— 把「Jazz 粘贴交接块」这一跳换成一个有关卡的进程。

为什么:Seth 在 Cowork 沙箱里,不能碰 git 索引(硬规则 4:FUSE 删不掉 .git/index.lock)。
所以每一次提交、合并、推送后核对,都要 Jazz 把命令块粘进终端,再把输出粘回来 ——
每个改动要过 Jazz 的手三次(S-500)。这个进程在 Mac 上、用 Jazz 的 git 身份,执行 Seth 放进队列的
**三种**动作,每一种都先过和手动时完全一样的关卡:

    commit   指定路径(绝不 -A)→ preflight → add → commit → check_commit_imports → push → 等部署 → GET 核对
    merge    lane 分支 → 范围检查 → 临时 worktree 里合并 → preflight(合并后的树)→ push → 快进主目录
    fetch    只 git fetch origin(让沙箱能用 --no-optional-locks 读 origin/lane-*)

它**不**做的事:执行队列里的任意命令;推送 Seth 以外的任务;碰 Shadow/、.env、本地专用文件;
在主工作目录 reset/checkout(主目录有未提交的改动,那是 S-334 的伤口)。

队列:<repo>/.seth_bot/queue/*.json(gitignored)。结果:.seth_bot/done/<id>.json + .seth_bot/log.txt。
暂停:touch .seth_bot/PAUSE。安装/卸载:scripts/seth_bot/install.sh。
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from typing import Optional
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BOT = ROOT / ".seth_bot"
QUEUE, DONE, LOG = BOT / "queue", BOT / "done", BOT / "log.txt"
BASE = os.environ.get("COMETCLOUD_BASE", "https://web-production-0cdf76.up.railway.app")

# 永不经执行器提交的路径(硬规则 + 交接块里一直手写的「永不 stage」清单)。
# S-501:仓库是 public,这四份不入库(PRIVATE_DOCS)。
PRIVATE_DOCS = ("REFUTATION_LEDGER.md", "STRATEGY_PLAYBOOK.md", "DECISIONS.md", "docs/DECISIONS.md")
# S-902:由私有文档派生的拷贝(台账 R 段的逐字快照、策略报告)同样不入库 —— T-056 曾把它们合进公开仓库,
# 当时的永不提交清单只认上面四个文件名。文件留在主目录,合并 / lane 的 worktree 软链回来。
PRIVATE_DERIVED = ("docs/strategy_sources/REFUTATION_LEDGER.snapshot.md", "docs/strategy_sources/sidecars/")
DENY = ("Shadow/", ".env", ".seth_bot/", ".lane_bot/", "MINIMAX_SYNC", "WEEKLY_REVIEW.md", "docs/reading/",
        "scripts/lesson_enforcement_baseline.txt", "paper_trading/specs/eth_ls_walkforward_v1.json") + PRIVATE_DOCS + PRIVATE_DERIVED
DENY_SUFFIX = (".pptx",)
MAX_PATHS = 80
# gitignored、但 Mac 侧 preflight 要读的东西:合并用的临时 worktree 里软链回主目录(S-500 / S-501)。
# dashboard/node_modules 在这里的原因:preflight 的 vite 新鲜度守卫(v2, 2026-11-20)量的是
# 「当前 src 编出来的产物 vs 已提交的 dist」—— 合并 worktree 里没有 node_modules 就量不到,
# 只能退回提交时间比较,而那条尺子在「src 提交不改产物」时永远指红 ⇒ 合并被误挡。
LOCAL_ONLY = ("_data", "dashboard/node_modules") + PRIVATE_DOCS + tuple(p.rstrip("/") for p in PRIVATE_DERIVED)
# 私有快照:不入公开仓库的文档,每轮有变化就提交进一个本地私有 git 仓库(带历史,可恢复)。
PRIVATE_REPO = Path(os.environ.get("SETH_BOT_PRIVATE_REPO", str(ROOT.parent / "looloomi-private")))
SNAPSHOT = PRIVATE_DOCS + ("MINIMAX_SYNC.md", "MINIMAX_SYNC_ARCHIVE.md", "WEEKLY_REVIEW.md", "PROJECT_STATE_LOG.md", "docs/reading") \
    + tuple(p.rstrip("/") for p in PRIVATE_DERIVED)
APPEND_ONLY = ("REFUTATION_LEDGER.md",)
SHRINK_TOLERANCE = 2048          # 台账只追加;比上一份快照短 2KB 以上 = 被旧版本覆盖或截断,不快照、报警
LANES = ("a", "b", "c")
REGENERATED = {"tasks/BOARD.md", "scripts/lesson_enforcement_baseline.txt"}   # 生成物:冲突可自动解
LANE_BRANCH = re.compile(r"^lane-[abc]/T-\d{3}(?:-[A-Za-z0-9._-]+)?$")
VERIFY_PATH = re.compile(r"^/[A-Za-z0-9_\-./?=&%,:]*$")


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(msg: str) -> None:
    BOT.mkdir(exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{now()} {msg}\n")


def run(cmd: list[str], cwd: Path = ROOT, timeout: int = 1800) -> tuple[int, str]:
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr)


def git(*args: str, cwd: Path = ROOT) -> tuple[int, str]:
    return run(["git", *args], cwd=cwd, timeout=300)


def notify(title: str, text: str) -> None:
    """通知是锦上添花,不能挡队列:osascript 偶尔不返回(11-06 07:59 起整队卡住 20+ 分钟,日志停在最后一个 ✗),所以限时、吞错。"""
    if sys.platform == "darwin":
        safe = text.replace('"', "'")[:200]
        try:
            subprocess.run(["osascript", "-e", f'display notification "{safe}" with title "{title}"'],
                           capture_output=True, timeout=15)
        except Exception:  # noqa: BLE001 —— 通知失败只丢通知
            pass



def _clear_index_lock(min_age_s: float = 120.0) -> bool:
    """沙箱留下的 index.lock 在 Mac 侧清掉(硬规则 4)。只在 `.git` 是目录时做:合并用的临时 worktree 里
    `.git` 是指针文件,直接拼路径会 NotADirectoryError —— 10-19 两次合并就死在 preflight 跑 test_seth_bot 这一步。

    **年龄护栏(11-19):** 原来无条件删 ⇒ 一个**活着的** git 进程(正在 add/commit/merge)会被抽掉锁,
    两个进程同时写 index ⇒ 索引损坏。只删「存在、且比 `min_age_s` 老」的锁:写索引只需几秒,
    活着的进程不会拿着一个两分钟没动过的锁;沙箱(FUSE)留下的那种锁永远不会被刷新。
    **残留风险(明说):** 一个卡住超过 `min_age_s` 的 git 进程仍会被误清 —— 概率极低,
    代价是那一轮 git 自己报错(而不是索引损坏)。

    返回是否真的删掉了(测试用)。"""
    git_dir = ROOT / ".git"
    if not git_dir.is_dir():
        return False
    lock = git_dir / "index.lock"
    if not lock.exists():
        return False
    try:
        age = time.time() - lock.stat().st_mtime
    except OSError:
        return False
    if age < min_age_s:
        return False
    try:
        lock.unlink()
        return True
    except OSError:
        return False

def path_problems(paths: list[str]) -> list[str]:
    """纯函数:commit 的路径清单本身合不合法。测试直接调。"""
    out = []
    if not paths:
        out.append("paths 为空")
    if len(paths) > MAX_PATHS:
        out.append(f"paths 超过 {MAX_PATHS} 个 —— 拆成几个提交")
    for p in paths:
        if p in ("", ".", "-A", "--all") or p.startswith(("/", "-")) or ".." in Path(p).parts:
            out.append(f"非法路径 {p!r}")
        elif any(p == d.rstrip("/") or p.startswith(d) for d in DENY) or p.endswith(DENY_SUFFIX):
            out.append(f"{p} 在永不提交清单里")
    return out


def untrack_problems(paths: list[str]) -> list[str]:
    """`untrack` 只许停止跟踪【已被 .gitignore 忽略、磁盘上还在、当前被跟踪】的文件 —— 内容一字不丢。"""
    out = []
    for p in paths:
        if p.startswith(("/", "-")) or ".." in Path(p).parts:
            out.append(f"非法路径 {p!r}")
        elif not (ROOT / p).is_file():
            out.append(f"{p} 磁盘上不在 —— untrack 不能用来删文件")
        elif git("check-ignore", "-q", "--no-index", "--", p)[0] != 0:
            out.append(f"{p} 没有被 .gitignore 忽略 —— 先把它写进 .gitignore")
        elif git("ls-files", "--error-unmatch", "--", p)[0] != 0:
            out.append(f"{p} 本来就没被跟踪")
    return out


def failure_digest(out: str) -> str:
    """preflight 的失败原因:挑出 ✗ / FAILED / Traceback 行,再附最后几行。只截尾 4000 字时,
    真正的失败行常被后面的测试日志淹没(10-08 T-058 合并失败,尾巴里全是无关的 403 打印)。"""
    import re as _re
    lines = out.splitlines()
    hits = [l for l in lines if _re.search(r"✗|FAILED|Traceback|AssertionError|🔴", l)][-15:]
    return "\n".join(["[失败行]", *hits, "[最后几行]", *lines[-6:]])[-4000:]


def preflight(cwd: Path) -> tuple[bool, str]:
    env = dict(os.environ, PREFLIGHT_ONLINE="1")     # 线上 schema-drift 只在这道门上跑(lane 与 CI 跳过)
    env.pop("INTERNAL_TOKEN", None)
    # 11-08:bash 是边执行边读脚本的 —— 跑到一半有人往 preflight.sh 里加了一行注册,后面的字节整体错位,
    # 01:04 那一批三个提交全红在「books: command not found」。先把整份读进内存再交给 bash -c($0 照旧是脚本路径,
    # 脚本第 18 行靠它 cd 回仓库根),跑的过程中文件怎么改都不影响这一轮。
    script = (cwd / "scripts" / "preflight.sh").read_text(encoding="utf-8")
    p = subprocess.run(["bash", "-c", script, "scripts/preflight.sh"], cwd=cwd, capture_output=True, text=True,
                       timeout=2400, env=env)
    out = p.stdout + p.stderr
    return p.returncode == 0 and "PREFLIGHT PASSED" in out, out


def docs_only(paths: list[str]) -> bool:
    """这批提交的每一个路径都只是状态文档(清单在 scripts/docs_gate.py)⇒ True,走短闸。
    清单读不到、路径不规整、差任何一个 ⇒ False,走全闸。"""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("docs_gate", ROOT / "scripts" / "docs_gate.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return bool(m.eligible(paths))
    except Exception:                                                    # noqa: BLE001
        return False


def preflight_docs(cwd: Path) -> tuple[bool, str]:
    """短闸(Jazz 12-10,S-996):只跑全闸里读状态文档的那几条。约 10 秒。"""
    p = subprocess.run(["python3", "scripts/docs_gate.py", "--run"], cwd=cwd, capture_output=True, text=True,
                       timeout=900, env=dict(os.environ))
    out = p.stdout + p.stderr
    return p.returncode == 0 and "DOCS GATE PASSED" in out, out


def verify_after_deploy(paths: list[str], sha: str) -> dict:
    env = dict(os.environ, WANT_SHA=sha)
    p = subprocess.run(["bash", "scripts/wait_for_deploy.sh"], cwd=ROOT, capture_output=True, text=True,
                       timeout=1000, env=env)
    code, out = p.returncode, p.stdout + p.stderr
    res: dict = {"deploy": out.strip().splitlines()[-1] if out.strip() else "", "deploy_ok": code == 0}
    if code != 0:
        return res
    for p in paths[:10]:
        if not VERIFY_PATH.match(p):
            res[p] = "拒绝:只接受本站相对路径的 GET"
            continue
        try:
            with urllib.request.urlopen(BASE + p, timeout=30) as r:
                res[p] = r.read(6000).decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001 — 结果原样记录,不吞
            res[p] = f"ERROR {type(e).__name__}: {e}"
    return res


def behind_origin() -> int:
    git("fetch", "--quiet", "origin")
    _, n = git("rev-list", "--count", "HEAD..origin/main")
    return int(n.strip() or 0)


def unpushed_on_main() -> Optional[str]:
    """commit 推的是 `git push origin main` —— 本地 main 上任何未推送的提交都会被一起带上去。
    11-23 08:05:一个不明进程在主目录 .git/config 写了 core.worktree=/tmp/wt2 与 user t@t,
    在本地 main 上留下 f7e235ee「code」(99 个文件,含 *.orig、禁区路径)。merge 早有这道门,commit 没有。"""
    _, ahead = git("rev-list", "--count", "origin/main..HEAD")
    if int((ahead or "0").strip() or 0):
        return "本地 main 有未推送的提交 —— 执行器不替任何人推;先处理(git log origin/main..HEAD)"
    return None


def sync_main() -> Optional[str]:
    """本地 main 落后 origin 时快进。返回 None = 已同步;否则返回原因。

    看板是生成物:主目录里重生过的 BOARD.md 会挡住快进(10-08 合并 T-007 后,下一个提交因此被拒)。
    先把它还原成 HEAD 的版本、快进、再按本地卡片重生 —— 不丢任何人的改动(卡片才是源头)。
    其他文件的本地改动若与合进来的提交冲突,ff-only 会拒绝,原样报告,不硬来。"""
    # 11-19:先清陈旧的 index.lock,再做任何碰索引的动作。
    # 沙箱(FUSE)留下的锁会让 `git merge --ff-only` 直接失败,报的是
    # 「快进失败(本地改动与合进来的提交冲突):…index.lock': File exists.」
    # —— 那不是本地改动冲突,是锁。T-228 的合并就死在这里(11-17,连挂两次)。
    _clear_index_lock()
    if not behind_origin():
        return None
    board, regen = ROOT / "tasks" / "BOARD.md", False
    if git("diff", "--quiet", "--", "tasks/BOARD.md")[0] != 0:
        head = subprocess.run(["git", "show", "HEAD:tasks/BOARD.md"], cwd=ROOT, capture_output=True, text=True)
        if head.returncode == 0:
            board.write_text(head.stdout, encoding="utf-8")
            regen = True
    code, out = ff_until_clear()
    if regen:
        run(["python3", "scripts/task_board.py"], timeout=120)
    return None if code == 0 else f"快进失败(本地改动与合进来的提交冲突):{out[-300:]}"


def ff_until_clear(root: Optional[Path] = None) -> tuple[int, str]:
    """快进 main;被挡就让路再试。10-15:git 一次只报一类挡路的文件(先「已跟踪的本地改动」、让路后才报「未跟踪的副本」),
    只让一次的话第二类照样挡住(T-093 合并后:卡是已跟踪改动、fixup 脚本是未跟踪副本)。"""
    root = root or ROOT
    code, out = git("merge", "--ff-only", "--quiet", "origin/main", cwd=root)
    for _ in range(4):
        if code == 0 or "would be overwritten" not in out:
            break
        code, out = _ff_through_local_edits(blocking_files(out), root=root)
    return code, out


def blocking_files(out: str) -> list[str]:
    """纯函数。从 git 的「would be overwritten by merge」消息里取出挡住快进的文件。"""
    files, on = [], False
    for line in out.splitlines():
        if "would be overwritten" in line:
            on = True
            continue
        if on:
            if line.startswith(("\t", "        ")) and line.strip():
                files.append(line.strip())
            elif line.strip():
                break
    return files


def _ff_through_local_edits(files: list[str], root: Optional[Path] = None) -> tuple[int, str]:
    """10-08:合并时 fixup 带进去的文件,主目录里的内容与合进来的版本**完全一样**,ff-only 照样拒绝。
    对每个挡路的文件做三方合并(base = HEAD,ours = 主目录,theirs = origin/main):全部无冲突 ⇒
    先还原成 HEAD、快进、再写回合并结果 —— 谁的改动都不丢;任何一个有冲突 ⇒ 一个都不动,原样报告。
    root 每一处都显式传(git() 的默认 cwd 在定义时就绑死了 ROOT,补丁 ROOT 管不到它 —— 10-15 测试因此快进了真仓库)。"""
    root = root or ROOT
    merged: dict[str, str] = {}
    untracked_same: list[str] = []
    for f in files:
        if subprocess.run(["git", "cat-file", "-e", f"HEAD:{f}"], cwd=root, capture_output=True).returncode != 0:
            # 10-15:合并的 fixup 从主目录拷进来的**新**文件,主目录里是一份未跟踪的同内容副本 ⇒ 快进被拒。
            # 内容与合进来的版本逐字节相同才让路(快进后它就是被跟踪的同一份);不同 ⇒ 一个都不动。
            r = subprocess.run(["git", "show", f"origin/main:{f}"], cwd=root, capture_output=True)
            if r.returncode != 0 or (root / f).read_bytes() != r.stdout:
                return 1, f"{f}:未跟踪的本地文件与合进来的版本不同,不动"
            untracked_same.append(f)
            continue
        texts = []
        for rev in ("HEAD", "origin/main"):
            r = subprocess.run(["git", "show", f"{rev}:{f}"], cwd=root, capture_output=True, text=True)
            if r.returncode != 0:
                return 1, f"{f}:读不到 {rev} 的版本,不动"
            texts.append(r.stdout)
        mine = (root / f).read_text(encoding="utf-8")
        if mine.startswith(texts[1]):          # 主目录 = 合进来的版本(+ 在它末尾追加)⇒ 主目录已经包含它
            merged[f] = mine
            continue
        with tempfile.TemporaryDirectory() as td:
            base, theirs, ours = Path(td) / "base", Path(td) / "theirs", Path(td) / "ours"
            base.write_text(texts[0], encoding="utf-8")
            theirs.write_text(texts[1], encoding="utf-8")
            ours.write_text((root / f).read_text(encoding="utf-8"), encoding="utf-8")
            r = subprocess.run(["git", "merge-file", "-p", str(ours), str(base), str(theirs)],
                               capture_output=True, text=True)
            if r.returncode != 0:
                return 1, f"{f}:主目录的改动与合进来的提交有真冲突,不动"
            merged[f] = r.stdout
    tracked = [f for f in files if f not in untracked_same]
    if tracked:
        git("checkout", "HEAD", "--", *tracked, cwd=root)
    for f in untracked_same:
        (root / f).unlink()
    code, out = git("merge", "--ff-only", "--quiet", "origin/main", cwd=root)
    for f, text in merged.items():
        (root / f).write_text(text, encoding="utf-8")
    return code, out


def do_commit(job: dict) -> dict:
    paths = list(job.get("paths") or [])
    bad = path_problems(paths)
    if bad:
        return {"ok": False, "stage": "validate", "detail": bad}
    if not (job.get("message") or "").strip():
        return {"ok": False, "stage": "validate", "detail": "message 为空"}
    why = sync_main()
    if why:
        return {"ok": False, "stage": "sync", "detail": why}
    why = unpushed_on_main()
    if why:
        return {"ok": False, "stage": "sync", "detail": why}
    if git("diff", "--cached", "--quiet")[0] != 0:
        return {"ok": False, "stage": "index", "detail": "索引里已有别人 stage 的东西;执行器不替任何人提交"}
    untrack = list(job.get("untrack") or [])
    bad = untrack_problems(untrack)
    if bad:
        return {"ok": False, "stage": "validate", "detail": bad}
    if untrack:                      # 先于 preflight:守卫看的是索引,要看到「已不跟踪」的状态
        code, out = git("rm", "--cached", "--quiet", "--", *untrack)
        if code != 0:
            return {"ok": False, "stage": "untrack", "detail": out}
    short = not untrack and docs_only(paths)
    ok, out = (preflight_docs if short else preflight)(ROOT)
    if not ok:
        if untrack:
            git("reset", "--quiet", "--", *untrack)
        return {"ok": False, "stage": "preflight", "detail": failure_digest(out), "gate": "docs" if short else "full"}
    _clear_index_lock()
    code, out = git("add", "--", *paths)
    if code != 0:
        return {"ok": False, "stage": "add", "detail": out}
    _, staged = git("diff", "--cached", "--name-only")
    allowed = paths + untrack
    extra = [f for f in staged.splitlines() if not any(f == p or f.startswith(p.rstrip("/") + "/") for p in allowed)]
    if extra or not staged.strip():
        git("reset", "--quiet", "--", *allowed)
        return {"ok": False, "stage": "add", "detail": f"stage 结果与清单不符:多出 {extra}" if extra else "没有任何改动"}
    with tempfile.NamedTemporaryFile("w", delete=False, suffix=".txt", encoding="utf-8") as f:
        f.write(job["message"].rstrip() + f"\n\nCommitted-by: seth_bot (job {job['id']})\n")
    code, out = git("commit", "-q", "-F", f.name)
    os.unlink(f.name)
    if code != 0:
        return {"ok": False, "stage": "commit", "detail": out}
    code, out = run(["python3", "scripts/check_commit_imports.py"], timeout=120)
    if code != 0:
        return {"ok": False, "stage": "commit_imports", "detail": out + "\n(已提交未推送 —— 补上缺的文件后再推)"}
    code, out = git("push", "origin", "main")
    if code != 0:
        return {"ok": False, "stage": "push", "detail": out}
    sha = git("rev-parse", "HEAD")[1].strip()
    return {"ok": True, "stage": "pushed", "sha": sha, "verify": verify_after_deploy(job.get("verify") or [], sha),
            "gate": "docs" if short else "full"}


def batches(jobs: list[tuple[Path, Optional[dict]]]) -> list[list[tuple[Path, Optional[dict]]]]:
    """纯函数。按队列顺序切组:**连续的**普通提交任务(by=seth、op=commit、没有 untrack)合成一组;
    其他任务(合并、fetch、带 untrack 的提交、读不出的 JSON)各自单独一组。顺序不变。"""
    def batchable(j: Optional[dict]) -> bool:
        return isinstance(j, dict) and j.get("by") == "seth" and j.get("op") == "commit" and not j.get("untrack")
    out: list[list[tuple[Path, Optional[dict]]]] = []
    for item in jobs:
        if out and batchable(item[1]) and batchable(out[-1][-1][1]):
            out[-1].append(item)
        else:
            out.append([item])
    return out


def _touches_runtime(paths: list[str]) -> bool:
    """清单在 scripts/deploy_paths.py(唯一源头);读不到就当作碰了(宁可多部署一次)。目录路径按前缀算。"""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("deploy_paths", ROOT / "scripts" / "deploy_paths.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return bool(m.touches_runtime(paths) or any(
            pat.lstrip("/").startswith(p.rstrip("/") + "/") for p in paths for pat in m.PATTERNS))
    except Exception:                                                    # noqa: BLE001
        return True


def do_commit_batch(jobs: list[dict]) -> list[dict]:
    """几个提交共用**一次** preflight、一次推送、一次部署核对(Jazz 10-19「每次都 preflight 效率很低」)。

    门没有变窄:单个提交的 preflight 本来就跑在**整个主工作目录**上(未提交的别人的改动也在里面),
    这里跑的是同一个工作目录、同一个脚本。变的只是次数:N 个提交 = 1 次 preflight + 1 次部署,
    而不是 N 次 —— 10-19 三个提交排队,光等就是 3 × (7 分钟 preflight + 部署),每次部署还把各循环的启动延时重置一遍。
    每件事仍是**一个**提交(规则:一个提交一件事);check_commit_imports 看的是推送前的 HEAD,即整批。"""
    res: list[dict] = [{} for _ in jobs]
    live = []
    for k, job in enumerate(jobs):
        paths = list(job.get("paths") or [])
        bad = path_problems(paths)
        if bad:
            res[k] = {"ok": False, "stage": "validate", "detail": bad}
        elif not (job.get("message") or "").strip():
            res[k] = {"ok": False, "stage": "validate", "detail": "message 为空"}
        else:
            live.append(k)
    if not live:
        return res

    def fail_all(stage: str, detail: str, ks: list[int]) -> list[dict]:
        for k in ks:
            res[k] = {"ok": False, "stage": stage, "detail": detail, "batch": len(jobs)}
        return res
    why = sync_main() or unpushed_on_main()
    if why:
        return fail_all("sync", why, live)
    if git("diff", "--cached", "--quiet")[0] != 0:
        return fail_all("index", "索引里已有别人 stage 的东西;执行器不替任何人提交", live)
    # 12-10(S-996):整批只动状态文档 ⇒ 短闸;只要有一个路径不在清单上(或有 untrack)就是全闸。
    short = all(not jobs[k].get("untrack") for k in live) and docs_only([p for k in live for p in (jobs[k].get("paths") or [])])
    ok, out = (preflight_docs if short else preflight)(ROOT)
    if not ok:
        return fail_all("preflight", failure_digest(out), live)
    _clear_index_lock()
    committed = []
    # 11-14(S-859):一批里碰运行时路径的提交排在最后 —— Railway 按 watch patterns 决定部不部署;
    # 让这次推送的 HEAD 落在一个会触发部署的提交上,不依赖它是看整次推送还是只看最后一个提交。顺序只在这两类之间调,各自内部不变。
    live = sorted(live, key=lambda k: _touches_runtime(list(jobs[k].get("paths") or [])))
    for k in live:
        job, paths = jobs[k], list(jobs[k].get("paths") or [])
        code, out = git("add", "--", *paths)
        if code != 0:
            git("reset", "--quiet", "--", *paths)
            res[k] = {"ok": False, "stage": "add", "detail": out}
            continue
        _, staged = git("diff", "--cached", "--name-only")
        extra = [f for f in staged.splitlines() if not any(f == p or f.startswith(p.rstrip("/") + "/") for p in paths)]
        if extra or not staged.strip():
            git("reset", "--quiet", "--", *paths)
            res[k] = {"ok": False, "stage": "add",
                      "detail": f"stage 结果与清单不符:多出 {extra}" if extra else "没有任何改动(可能已被同批前一个提交带走)"}
            continue
        with tempfile.NamedTemporaryFile("w", delete=False, suffix=".txt", encoding="utf-8") as f:
            f.write(job["message"].rstrip() + f"\n\nCommitted-by: seth_bot (job {job['id']}, batch of {len(jobs)})\n")
        code, out = git("commit", "-q", "-F", f.name)
        os.unlink(f.name)
        if code != 0:
            git("reset", "--quiet", "--", *paths)
            res[k] = {"ok": False, "stage": "commit", "detail": out}
            continue
        committed.append((k, git("rev-parse", "HEAD")[1].strip()))
    if not committed:
        return res
    ks = [k for k, _ in committed]
    code, out = run(["python3", "scripts/check_commit_imports.py"], timeout=120)
    if code != 0:
        return fail_all("commit_imports", out + "\n(整批已提交未推送 —— 补上缺的文件后再推)", ks)
    code, out = git("push", "origin", "main")
    if code != 0:
        return fail_all("push", out, ks)
    head = git("rev-parse", "HEAD")[1].strip()
    verify = verify_after_deploy([p for k in ks for p in (jobs[k].get("verify") or [])], head)
    for k, sha in committed:
        res[k] = {"ok": True, "stage": "pushed", "sha": sha, "pushed_head": head, "batch": len(jobs), "verify": verify,
                  "gate": "docs" if short else "full"}
    return res


def reload_job(jf: Path, job: Optional[dict]) -> Optional[dict]:
    """快照之后改过的任务以文件为准;文件已经不在(撤掉 / 被别的任务取代)⇒ None。

    11-07:一轮开始时 `batches()` 一次读入所有任务,之后改过的 paths / message 在成批提交里不生效(单个任务的
    `process()` 本来就重读)—— 1100h 按旧 paths 提交、删掉的 1251 照样被执行并报 validate 失败。"""
    if not jf.exists():
        return None
    try:
        return json.loads(jf.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — 读不出就用快照里的那份
        return job


def process_batch(items: list[tuple[Path, dict]]) -> None:
    fresh = []
    for jf, job in items:
        j = reload_job(jf, job)
        if j is None:
            log(f"· {jf.stem} 已不在队列(撤掉或被取代)—— 跳过")
            continue
        fresh.append((jf, j))
    items = fresh
    if not items:
        return
    jobs = []
    for jf, job in items:
        job.setdefault("id", jf.stem)
        jobs.append(job)
    try:
        results = do_commit_batch(jobs)
    except Exception as e:  # noqa: BLE001 — 一批崩了也要每个任务出结果、出队
        results = [{"ok": False, "stage": "exception", "detail": f"{type(e).__name__}: {e}"} for _ in jobs]
    DONE.mkdir(parents=True, exist_ok=True)
    for (jf, _), job, res in zip(items, jobs, results):
        res.update({"id": job["id"], "op": "commit", "finished_at": now()})
        (DONE / f"{job['id']}.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        jf.unlink(missing_ok=True)
        line = (f"{'✓' if res['ok'] else '✗'} {job['id']} commit → {res['stage']} {res.get('sha', '')[:8]} (batch {len(jobs)})"
                + (" · 短闸" if res.get("gate") == "docs" else ""))
        log(line)
        notify("seth_bot", line)


def do_merge(job: dict) -> dict:
    br = job.get("branch") or ""
    if not LANE_BRANCH.match(br):
        return {"ok": False, "stage": "validate", "detail": f"只合并 lane-{{a,b,c}}/T-NNN 分支,收到 {br!r}"}
    # 10-08:lane 交了新测试,但 preflight.sh 不在它的卡里 —— 注册那一行只能由 Seth 加,而先单独提交注册
    # 会让 main 的 preflight 去跑一个还不存在的文件。fixup_paths = Seth 主目录里的这几个文件随合并一起进同一个提交。
    fix = list(job.get("fixup_paths") or [])
    bad = path_problems(fix) if fix else []
    missing = [f for f in fix if not (ROOT / f).is_file()]
    if bad or missing:
        return {"ok": False, "stage": "validate", "detail": {"fixup_paths": bad, "missing": missing}}
    why = sync_main()
    if why:
        return {"ok": False, "stage": "sync", "detail": why}
    _, ahead = git("rev-list", "--count", "origin/main..HEAD")
    if int(ahead.strip() or 0):
        return {"ok": False, "stage": "sync", "detail": "本地 main 有未推送的提交 —— 先处理"}
    code, out = run(["python3", "scripts/check_pr_scope.py", "--branch", br, "--base", "origin/main",
                     "--head", f"origin/{br}"], timeout=60)
    if code != 0:
        return {"ok": False, "stage": "scope", "detail": out}
    wt = Path(tempfile.mkdtemp(prefix="sethbot-merge-"))
    shutil.rmtree(wt)
    sha = ""
    try:
        code, out = git("worktree", "add", "--detach", str(wt), "origin/main")
        if code != 0:
            return {"ok": False, "stage": "worktree", "detail": out}
        msg = (job.get("message") or f"merge {br}").rstrip() + f"\n\nCommitted-by: seth_bot (job {job['id']})"
        code, out = git("merge", "--no-ff", "-m", msg, f"origin/{br}", cwd=wt)
        if code != 0:
            conflicted = set(git("diff", "--name-only", "--diff-filter=U", cwd=wt)[1].split())
            # 10-15:fixup_paths 里的文件(Seth 已把两边合好的卡)冲突时以 fixup 为准 —— 下面会整份覆盖
            if not conflicted or not conflicted <= (REGENERATED | set(fix)):
                git("merge", "--abort", cwd=wt)
                return {"ok": False, "stage": "merge", "detail": out[-3000:]}
            # 只有生成物冲突:看板由卡片重生;棘轮基线取 main 那份(preflight 自己会再抬)。10-07 T-006 就卡在这里。
            if "scripts/lesson_enforcement_baseline.txt" in conflicted:
                git("checkout", "--ours", "--", "scripts/lesson_enforcement_baseline.txt", cwd=wt)
            if "tasks/BOARD.md" in conflicted:
                git("checkout", "--ours", "--", "tasks/BOARD.md", cwd=wt)
            git("add", "--", *sorted(conflicted), cwd=wt)
            code, out = git("commit", "--no-edit", "-q", cwd=wt)
            if code != 0:
                git("merge", "--abort", cwd=wt)
                return {"ok": False, "stage": "merge", "detail": out[-3000:]}
        if fix:
            for f in fix:
                (wt / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / f, wt / f)
            git("add", "--", *fix, cwd=wt)
            git("commit", "--amend", "--no-edit", "-q", cwd=wt)
        # 合并后看板一律按合并后的卡片重生 —— 两边各改不同的卡时没有冲突,但看板会过期,preflight 会红。
        run(["python3", "scripts/task_board.py"], cwd=wt, timeout=120)
        if git("diff", "--quiet", "--", "tasks/BOARD.md", cwd=wt)[0] != 0:
            git("add", "--", "tasks/BOARD.md", cwd=wt)
            git("commit", "--amend", "--no-edit", "-q", cwd=wt)
        for name in LOCAL_ONLY:          # gitignored 本机产物,Mac 侧 preflight 要读(S-500)
            if (ROOT / name).exists() and not (wt / name).exists():
                (wt / name).parent.mkdir(parents=True, exist_ok=True)
                (wt / name).symlink_to(ROOT / name)
        ok, out = preflight(wt)
        if not ok:
            return {"ok": False, "stage": "preflight(merged tree)", "detail": failure_digest(out)}
        sha = git("rev-parse", "HEAD", cwd=wt)[1].strip()
        # 从主目录推这个提交(worktree 共用对象库):pre-push 钩子只放主工作目录推 main(S-421),
        # 在临时 worktree 里推会被它拦下(S-502 发现,S-500 的模拟里没装钩子所以没暴露)。
        code, out = git("push", "origin", f"{sha}:refs/heads/main")
        if code != 0:
            return {"ok": False, "stage": "push", "detail": out}
    finally:
        for name in LOCAL_ONLY:
            if (wt / name).is_symlink():
                (wt / name).unlink()
        git("worktree", "remove", "--force", str(wt))
    why = sync_main()
    ff = "主目录已快进" if not why else f"主目录没能快进 —— {why}"
    res = {"ok": True, "stage": "pushed", "sha": sha, "main_worktree": ff}
    res["verify"] = verify_after_deploy(job.get("verify") or [], sha)
    return res


def _load(job_file: Path) -> Optional[dict]:
    try:
        j = json.loads(job_file.read_text(encoding="utf-8"))
        return j if isinstance(j, dict) else None
    except Exception:  # noqa: BLE001 — 读不出的任务不进批,交给 process() 出结果
        return None


def process(job_file: Path) -> None:
    if not job_file.exists():
        log(f"· {job_file.stem} 已不在队列(撤掉或被取代)—— 跳过")
        return
    try:
        job = json.loads(job_file.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        job = {"id": job_file.stem, "op": "?", "_error": str(e)}
    job.setdefault("id", job_file.stem)
    try:
        if job.get("by") != "seth":
            res = {"ok": False, "stage": "validate", "detail": "只执行 by=seth 的任务"}
        elif job.get("op") == "commit":
            res = do_commit(job)
        elif job.get("op") == "merge":
            res = do_merge(job)
        elif job.get("op") == "fetch":
            code, out = git("fetch", "--quiet", "--prune", "origin")
            res = {"ok": code == 0, "stage": "fetched", "detail": out}
        else:
            res = {"ok": False, "stage": "validate", "detail": f"未知 op {job.get('op')!r}(只有 commit / merge / fetch)"}
    except Exception as e:  # noqa: BLE001 — 一个任务崩了要出结果、出队,不能每轮重放
        res = {"ok": False, "stage": "exception", "detail": f"{type(e).__name__}: {e}"}
    res.update({"id": job["id"], "op": job.get("op"), "finished_at": now()})
    DONE.mkdir(parents=True, exist_ok=True)
    (DONE / f"{job['id']}.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    job_file.unlink(missing_ok=True)
    line = (f"{'✓' if res['ok'] else '✗'} {job['id']} {job.get('op')} → {res['stage']} {res.get('sha', '')[:8]}"
            + (" · 短闸" if res.get("gate") == "docs" else ""))
    log(line)
    notify("seth_bot", line)


def snapshot_private() -> str:
    """把不入公开仓库的文档提交进本地私有仓库。台账变短 = 被覆盖,不快照、报警(S-501)。"""
    PRIVATE_REPO.mkdir(parents=True, exist_ok=True)
    if not (PRIVATE_REPO / ".git").exists():
        git("init", "-q", "-b", "main", cwd=PRIVATE_REPO)
    refused = []
    for rel in SNAPSHOT:
        src, dst = ROOT / rel, PRIVATE_REPO / rel
        if not src.exists():
            continue
        if rel in APPEND_ONLY and dst.exists() and src.stat().st_size + SHRINK_TOLERANCE < dst.stat().st_size:
            refused.append(f"{rel} {dst.stat().st_size}→{src.stat().st_size} 字节")
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            shutil.copy2(src, dst)
    if refused:
        msg = "台账变短,疑似被旧版本覆盖 —— 没有快照;从 looloomi-private 恢复:" + "; ".join(refused)
        log("✗ " + msg)
        notify("seth_bot ⚠", msg)
    git("add", "-A", cwd=PRIVATE_REPO)
    if git("diff", "--cached", "--quiet", cwd=PRIVATE_REPO)[0] == 0:
        return "unchanged"
    git("-c", "user.name=seth_bot", "-c", "user.email=seth_bot@localhost", "commit", "-q", "-m",
        f"snapshot {now()}", cwd=PRIVATE_REPO)
    if git("remote", cwd=PRIVATE_REPO)[1].strip():
        code, out = git("push", "-q", "origin", "main", cwd=PRIVATE_REPO)
        if code != 0:
            log(f"✗ 私有仓库推送失败:{out[-200:]}")
    return "committed"


def ensure_lane_links() -> None:
    """lane worktree 里没有私有文档 → 软链到主目录那份(唯一一份)。已有文件(旧分支还在跟踪)不动。"""
    for lane in LANES:
        wt = ROOT.parent / f"looloomi-ai-lane-{lane}"
        if not wt.is_dir():
            continue
        for rel in PRIVATE_DOCS + tuple(p.rstrip("/") for p in PRIVATE_DERIVED):
            link = wt / rel
            if not link.exists() and not link.is_symlink() and (ROOT / rel).exists() and link.parent.is_dir():
                link.symlink_to(ROOT / rel)


def stash_is_main(msg: str) -> bool:
    """纯函数。stash 的 reflog 消息是不是在 main 上做的(「WIP on main: …」/「On main: …」)。"""
    m = (msg or "").strip()
    return m.startswith("WIP on main:") or m.startswith("On main:")


def worktree_override(root: Path = ROOT) -> str:
    """主仓库 .git/config 里 core.worktree 的值(没设 = 空串)。

    S-903(11-23 08:05):一条带着 `GIT_DIR` / `GIT_WORK_TREE` 的测试命令把 `core.worktree = /tmp/wt2` 写进了主仓库 ——
    之后主目录里每一条 git 都打在一个 Mac 上不存在的工作区上,`add` 失败、`commit` 用的是别处的树。
    有值 = 本轮什么都不做;执行器不自己改 .git/config(修:`git config --unset core.worktree`)。

    **直接读文件,不问 git**:那个路径的上级目录都不存在时,连 `git config --get` 自己都以 `fatal: Invalid path` 退出
    (11-23 在临时仓库里实测)—— 用 git 去问「git 是不是坏了」,坏的时候问不出来。"""
    try:
        text = (root / ".git" / "config").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    section = ""
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("["):
            section = line.strip("[]").split()[0].lower() if line.strip("[]").split() else ""
            continue
        if section == "core" and "=" in line:
            k, v = line.split("=", 1)
            if k.strip().lower() == "worktree":
                return v.strip().strip('"')
    return ""


def main_dir_guard() -> bool:
    """主目录必须在 main;有人在主目录 stash 了,立刻留下恢复指令。返回 False = 本轮不执行任务。

    10-08:lane-c 的自动轮次在**主目录**里 `switch -c lane-c/T-036` → `stash push`(消息写着
    「not mine」)→ `switch main`,把 Seth 17 个未提交的文件(含 Jazz 的 pptx)收进了 stash。
    执行器当时没看 HEAD 在哪 —— 如果那几分钟里有任务,提交会落在 lane 的分支上。"""
    code, br = git("symbolic-ref", "--short", "-q", "HEAD")
    ok = code == 0 and br.strip() == "main"
    wt_cfg = worktree_override()
    if wt_cfg:                                             # S-903:git 命令没打在主目录上 ⇒ 全停
        line = (f"✗ 主仓库 .git/config 里 core.worktree = {wt_cfg} —— git 命令没打在主目录上;本轮不执行任何任务"
                "(修:git config --unset core.worktree)")
        log(line)
        notify("seth_bot", line)
        return False
    if not ok:
        line = f"✗ 主目录 HEAD 在 {br.strip() or '(detached)'},不在 main —— 有人在主目录切了分支;本轮不执行任何任务"
        log(line)
        notify("seth_bot", line)
    code, sha = git("rev-parse", "-q", "--verify", "refs/stash")
    sha = sha.strip() if code == 0 else ""
    seen_f = BOT / "stash_seen"
    seen = seen_f.read_text(encoding="utf-8").strip() if seen_f.exists() else ""
    if sha and sha != seen:
        _, msg = git("log", "-g", "-1", "--format=%gs", "refs/stash")
        if stash_is_main(msg):
            line = (f"⚠️ 主目录出现新的 stash {sha[:10]}「{msg.strip()[:120]}」—— 被收走的未提交改动在这里;"
                    f"恢复:git stash apply {sha[:10]}")
            notify("seth_bot", line)
        else:
            # refs/stash 是整个仓库共用的:lane 在自己的 worktree 里 stash 也会出现在这里(10-10 两次假警报)。
            line = (f"ⓘ lane worktree 的 stash {sha[:10]}「{msg.strip()[:120]}」(不在 main 上,不是主目录被收走);"
                    f"需要时:git stash apply {sha[:10]}")
        log(line)
    if sha != seen:
        seen_f.write_text(sha + "\n", encoding="utf-8")
    return ok


def main() -> int:
    BOT.mkdir(exist_ok=True)
    QUEUE.mkdir(exist_ok=True)
    (BOT / "heartbeat").write_text(now() + ("  PAUSED" if (BOT / "PAUSE").exists() else "") + "\n", encoding="utf-8")
    if (BOT / "PAUSE").exists():
        return 0
    lock = BOT / "lock"
    try:
        lock.mkdir()
    except FileExistsError:
        if dt.datetime.now().timestamp() - lock.stat().st_mtime < 3600:
            return 0
        log("stale lock (>1h) cleared")
        shutil.rmtree(lock, ignore_errors=True)
        lock.mkdir()
    try:
        jobs = sorted(QUEUE.glob("*.json")) if main_dir_guard() else []
        if not jobs:
            git("fetch", "--quiet", "--prune", "origin")
        for group in batches([(jf, _load(jf)) for jf in jobs]):
            if len(group) > 1:
                process_batch(group)
            else:
                process(group[0][0])
        for step in (snapshot_private, ensure_lane_links):
            try:
                step()
            except Exception as e:  # noqa: BLE001 — 快照失败不能挡住合并,但必须留痕
                log(f"✗ {step.__name__}: {type(e).__name__}: {e}")
    finally:
        shutil.rmtree(lock, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
