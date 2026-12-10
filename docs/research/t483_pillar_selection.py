#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""T-483 —— CIS 五个分项 (F / M / O / S / A) 各自对等权加密面板的挑选力。

量法(写死,不允许在跑完后再改):
  * 截面:每个信号日 d,取当日加密宇宙里 outcome 已到期的名字(有 d→d+30 收益)。
  * 每个分项的当日分数 → 排序 → 顶 1/3 与底 1/3(等权组)。
  * 每个名字的「对面板 30 天超额」excess = a_ret − panel_fwd_30d(同日加密等权面板)。
  * 每日统计量 = mean(顶组 excess) − mean(底组 excess)。
  * 段内统计量 = 每日统计量的等权平均(全段口径)。
  * 重建段另按**不重叠的 30 天窗**取样:窗值 = 窗内每日统计量均值 → 均值 / t / 正窗占比。
  * regime 分段:用**打分表自带的 regime**(重建段 = cis_rebuild_daily v1.3 的 regime;官方段 =
    cis_official_daily 的 regime);每 regime ≥ 6 个有效窗才报。regime_daily 只留作「有标签/无标签」
    两段的**探索性**切分。
  * 零分布(本底)**四条并列**(每条 ≥ 500 抽,同一 seed 家族):
      (1) 逐日打乱:每天在名字之间打乱该分项分数(保留每日分布);
      (2) 名字级固定置换:抽一个**名字级置换,全段每天同一个** —— 强加**完全持久的名次**
          (拆掉名字↔分数的对应,但每个名字的名次全段钉死);
      (3) 整列一次性:整条列的格子在**全段所有日子之间**一次性打乱;
      (4) 名字级**序列互换**(Seth 12-09 指定的判语口径):名字 j 拿名字 π(j) 的**整条**分数序列,
          分数自己的时间变化原样保留 —— 拆掉的是「这条分数序列属于哪个名字」。
    分位用 apparatus.percentile_of。**判语按序列互换那行写**(另三行并列报出来)。
  * regime 分段出**两套**:①**打分表自带**的 regime(主口径)②**regime_daily 当日标签**
    (卡上字面的标签源)—— 两套并排,并报两套标签的逐日一致率。
  * 判据(写死):某臂「全段分位 ≥ 0.95」且「至少两个**已报**的 regime 里实际值与全段同号」⇒ 这一项有挑的信息。

用法:
  python3 docs/research/t483_pillar_selection.py --selftest
  python3 docs/research/t483_pillar_selection.py --run     # 拉数 + 算;产物落 Mac 数据根
  python3 docs/research/t483_pillar_selection.py --merge   # 中间产物 → 仓库里的结果 JSON

读库只经 anon PostgREST(SUPABASE_URL / SUPABASE_KEY)。不写任何生产表,不改 src/。
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(os.path.dirname(_HERE))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)

from src.data.evaluation.apparatus import (  # noqa: E402  (零分布 / 分位只许用 apparatus)
    NoOpNull,
    newey_west_t,
    null_distribution,
    percentile_of,
    shuffle_within,
)

# ─────────────────────────────────────────────────────────────────────────────
# HOUSE_RULES
# ─────────────────────────────────────────────────────────────────────────────
HOUSE_RULES = {
    "layer": "② 面板内倾斜(CIS 的活就在这一层)的**分项解剖**;不新增 sleeve、不新增敞口,"
             "只回答「CIS 的哪一根分项在面板内挑得动」。层 ① 的 beta 与 ③④ 的敞口/pure-alpha 都没碰。",
    "ruler": "对每个分项:每日截面顶 1/3 组 − 底 1/3 组的 30 天超额(对同日等权加密面板),"
             "全段均值 / 不重叠 30 天窗的 t 与正窗占比 / 随机标签本底的分位(≥500 次)。"
             "判据写死:全段分位 ≥ 0.95 且至少两个 regime 里同号 ⇒ 有挑的信息。",
    "uses": ["EXPOSURE"],  # 只读历史截面,不下单;结论喂回 ② 的分项权重问题
    "varies": {
        "读的是分项而不是综合分": "T-483:S-977 报的是综合分倒挂;拆到 F/M/O/S/A 看是哪一根在挑",
        "已发布段 vs 重建段": "已发布段(cis_official_daily)是发布出去的那一份;重建段(cis_rebuild_daily)"
                              "是按当前标准回算的,**含设计时看过的数据** ⇒ 重建段的证据力弱于已发布段,两段分开写",
        "重建段终点 2026-10-09": "官方段从 2026-10-10 开始,重建段截在它前一天 ⇒ 两段不重叠",
        "composite 的列口径": "已发布段取 cis_official_daily.cis_score;重建段取 cis_rebuild_daily.raw_score"
                              "(两者同为「未经 regime 调整的综合分」;rebuild.score ≡ 官方 regime_adjusted_score,不用)",
        "regime 来源": "**两套并排**:①**打分表自带的 regime**(主口径):重建段 = cis_rebuild_daily(code_ref=cis-standard-v1.3)的 "
                       "regime 字段(当天全表一个值,1,378 天都有);官方段 = cis_official_daily 的 regime 字段。"
                       "②**regime_daily 当日标签**(卡上字面的标签源):regime_daily.regime_db,覆盖 2025-05-03 起。"
                       "两套各算一遍分 regime 的 35 格,并报两套标签的**逐日一致率**",
        "固定置换本底": "第二个本底:**一次抽一个名字级置换,全段每天同一个** —— 拆掉「名字↔分数」的对应,"
                        "但每个名字的**名次全段钉死**(强加完全持久的名次)。它量的是「名字级噪声」:"
                        "把名字随机分到分数档里,单靠这一层噪声能把挑选力顶到多大。**并列读数**",
        "整列一次性本底": "第三个本底:整条列的格子在**全段所有日子之间**一次性打乱 —— 连每日分布都不保留,"
                          "只保留「分数都来自同一列」。**并列读数**",
        "序列互换本底(判语口径)": "**第四个本底,Seth 12-09 指定为判语口径**:名字 j 拿名字 π(j) 的**整条**分数序列 —— "
                                  "分数自己的时间变化原样保留(被换过去的那条序列一格不改),拆掉的是「这条序列属于哪个名字」。"
                                  "≥500 抽、固定种子。**判语按这一行写**;另三条并列报出来",
        "四条本底的关系": "逐日打乱每天重新抽 ⇒ 每日统计量彼此独立 ⇒ 段均值的本底极窄(任何真实效应都"
                          "落在它外面,分位不是 1.000 就是 0.000);固定置换钉死名次 ⇒ 本底宽得多;"
                          "整列一次性把每日分布也拆了 ⇒ 更宽;序列互换保留「整条分数序列」(含它自己的时间变化)"
                          "⇒ 拆的是归属、不是形状。**以代码为准**:逐日打乱 = 每天各自重抽;"
                          "整列一次性 = 全段一次性(不是逐日重抽);两条本底分位接近是**量出来的巧合**,不是同一构造",
        "regime 同号只数已报的": "有效窗 < 6 的 regime **不可判**(报天数、不给符号、不计入「两个 regime 同号」;"
                                 "Seth 12-09)。已发布段 29 天切不出任何一个够窗的 regime ⇒ 该段整条 regime 分层都不可判",
        "组合臂只有一条": "F + O 等权(截面内秩归一后平均),不调权重、不搜参数 —— 防「在分项之间挑一个好看的组合」",
        "负向挑选也报": "预注册判据(分位 ≥ 0.95)只认「顶组更好」这一向;卡上的 prior_value(S-977:综合 −2.36、"
                       "M −4.57、S −6.65、A −8.41)预告了负向读数,故另报**镜像判据**(分位 ≤ 0.05 且同号) —— "
                       "预注册判据本身不变,镜像那一栏单列、标明是它的镜像",
    },
    "rulings": {
        "① 只做多现货": "没碰:只量历史截面里哪个分项挑得动,不下单、不定仓位",
        "条件 = 盯不是单": "没碰",
        "空单是票、要 ⓪ 签名": "没碰:全篇只做多空两组的**比较**(顶 − 底),不做空头敞口",
        "不提前止盈": "没碰",
        "不写生产表、不改 src/": "没碰:只读 anon、只写 docs/research/ 下的产物与 Mac 数据根的中间产物",
        "不自写零分布": "没碰:零分布走 apparatus.null_distribution,分位走 apparatus.percentile_of;"
                        "逐日打乱 = 对每个日期块调用一次 apparatus.shuffle_within(同一块内均匀置换,保留当日分布);"
                        "固定置换 = 对**名字全集**调用一次 apparatus.shuffle_within(一次抽一个置换,全段复用),"
                        "再用它给每个日子定「谁拿哪个分数」;"
                        "整列一次性 = 对整条列调用一次 apparatus.shuffle_within(单组、跨所有日子);"
                        "序列互换 = 同样用 apparatus.shuffle_within 抽名字级置换(一次抽一个,全段复用),"
                        "再把整条分数序列按名字换过去",
    },
    "lookbacks": {
        "published": "2026-10-10 → 2026-11-07(29 天;outcome 需 d+30 ≤ 最新收盘)",
        "rebuilt": "2023-01-01 → 2026-10-09(不重叠 30 天窗,每窗 ≥ 15 个有效截面日才算)",
        "outcome_horizon_days": 30,
        "null_draws": 500,
        "null_draws_fixed_perm": 500,
        "null_draws_whole_col": 500,
        "rebuild_code_ref": "cis-standard-v1.3",
    },
}

# ─────────────────────────────────────────────────────────────────────────────
# 常量(写死)
# ─────────────────────────────────────────────────────────────────────────────
PUBLISHED_FROM = "2026-10-10"   # 官方段起点(= rebuild 段的终点 + 1)
REBUILT_TO = "2026-10-09"
REBUILT_FROM = "2023-01-01"
PILLARS = ("f", "m", "o", "s", "a")
ARMS = [
    ("f", ["f"]), ("m", ["m"]), ("o", ["o"]), ("s", ["s"]), ("a", ["a"]),
    ("composite", ["comp"]), ("fo", ["f", "o"]),   # ⑤ 唯一一条组合臂
]
WIN_DAYS = 30
MIN_NAMES_PER_DAY = 6          # 少于 6 个名字的截面日丢掉
MIN_DAYS_PER_WINDOW = 15       # 窗内有效截面日下限
MIN_DAYS_PER_REGIME_WINDOW = 10
MIN_REGIME_WINDOWS = 6          # 每 regime 至少 6 个窗才报
N_NULL = 500                   # 逐日打乱
N_NULL_FIXED = 500             # 固定置换(名字级,全段每天同一个)
N_NULL_WHOLE = 500             # 整列一次性置换(整列格子在所有日子之间一次性打乱)
N_NULL_SEQ = 500               # 名字级序列互换(判语口径:Seth 12-09 指定)
SEED = 20261209
REGIME_MIN_PERCENTILE = 0.95   # regime 内分位也要 ≥ 0.95 才算「同号且站得住」
REBUILD_CODE_REF = "cis-standard-v1.3"   # cis_rebuild_daily 有四个版本,必须过滤

MAC_ROOT = "/Volumes/CometCloudAI/cometcloud-local/research/t483"
RAW_DIR = os.path.join(MAC_ROOT, "raw")
RESULTS_JSON = os.path.join(_REPO, "docs/research/T-483_pillar_selection_results.json")
SUMMARY_JSON = os.path.join(MAC_ROOT, "summary.json")
DAILY_JSON = os.path.join(MAC_ROOT, "daily_stats.json")


# ─────────────────────────────────────────────────────────────────────────────
# 读库(anon)
# ─────────────────────────────────────────────────────────────────────────────
def _creds():
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_KEY")
    if not url or not key:
        raise SystemExit("缺 SUPABASE_URL / SUPABASE_KEY 环境变量,退出。")
    return url.rstrip("/"), key


def _req(path, params, prefer_count=False, timeout=300, attempts=4):
    url, key = _creds()
    parts = []
    for p in params:
        if "=" in p:
            k, v = p.split("=", 1)
            parts.append(urllib.parse.quote(k, safe="")
                         + "=" + urllib.parse.quote(v, safe=",.:()"))
        else:
            parts.append(urllib.parse.quote(p, safe=""))
    qs = "&".join(parts)
    headers = {"apikey": key, "Authorization": "Bearer " + key}
    if prefer_count:
        headers["Prefer"] = "count=exact"
    last = None
    for a in range(attempts):
        try:
            req = urllib.request.Request(f"{url}/rest/v1/{path}?{qs}", headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8")
                cr = resp.headers.get("Content-Range")
            rows = json.loads(body) if body else []
            total = None
            if cr and "/" in cr:
                try:
                    total = int(cr.rsplit("/", 1)[1])
                except ValueError:
                    total = None
            return rows, total
        except Exception as e:  # noqa: BLE001
            last = e
            print(f"   [fetch] {path} 重试 {a + 1}/{attempts}: {str(e)[:100]}", flush=True)
            time.sleep(1.5 * (a + 1))
    raise last


def fetch_paged(table, select, order, extra=None, page=1000, workers=4):
    """带 order= 的分页读(规则:翻页必须带 order=)。返回 (rows, total_from_server)。"""
    extra = list(extra or [])
    base = ["select=" + select, "order=" + order]
    rows, total = _req(table, base + extra + ["limit=" + str(page), "offset=0"], prefer_count=True)
    if total is None:
        total = len(rows)
    offsets = list(range(page, total, page))
    if offsets:
        got = []
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(_req, table, base + extra + ["limit=" + str(page), "offset=" + str(o)]): o
                    for o in offsets}
            for f in futs:
                try:
                    got.extend(f.result()[0])
                except Exception as e:  # noqa: BLE001
                    raise SystemExit(f"[fetch] {table} 分页失败 offset={futs[f]}: {e}")
        rows.extend(got)
    if len(rows) != total:
        raise SystemExit(f"[fetch] {table} 行数不符:取到 {len(rows)} / 服务端 {total}")
    print(f"   [fetch] {table} rows={len(rows)} (server total={total})", flush=True)
    return rows, total


# ─────────────────────────────────────────────────────────────────────────────
# 统计核心
# ─────────────────────────────────────────────────────────────────────────────
def rank_norm(v):
    """组内秩归一到 [0,1];NaN 保留 NaN;并列取平均秩。"""
    out = np.full(len(v), np.nan)
    m = np.isfinite(v)
    k = int(m.sum())
    if k == 0:
        return out
    x = v[m]
    order = np.argsort(x, kind="stable")
    xs = x[order]
    r = np.empty(k, dtype=float)
    i = 0
    while i < k:
        j = i
        while j + 1 < k and xs[j + 1] == xs[i]:
            j += 1
        r[i:j + 1] = (i + j) / 2.0
        i = j + 1
    ranks = np.empty(k, dtype=float)
    ranks[order] = r
    out[m] = ranks / max(1, k - 1)
    return out


def daily_stat(scores, excess):
    """顶 1/3 组均值 − 底 1/3 组均值(对同日等权面板的 30 天超额)。"""
    m = np.isfinite(scores) & np.isfinite(excess)
    if int(m.sum()) < MIN_NAMES_PER_DAY:
        return None
    s = scores[m]
    e = excess[m]
    k = max(1, len(s) // 3)
    idx = np.argsort(-s, kind="stable")
    return float(e[idx[:k]].mean() - e[idx[-k:]].mean())


class Segment:
    """一段截面数据。行按 (d, symbol) 排序 ⇒ 同日的行连续 ⇒ 逐日块就是切片。"""

    def __init__(self, name, rows):
        self.name = name
        self.rows = rows
        self.n = len(rows)
        self.blocks = []          # (start, end, d)
        self.days = []
        i = 0
        while i < self.n:
            d = rows[i]["d"]
            j = i
            while j < self.n and rows[j]["d"] == d:
                j += 1
            self.blocks.append((i, j, d))
            self.days.append(d)
            i = j
        self.cols = {c: np.array([r[c] for r in rows], dtype=float)
                     for c in ("f", "m", "o", "s", "a", "comp")}
        self.excess = np.array([r["excess"] for r in rows], dtype=float)
        self.start = self.days[0] if self.days else None
        # 名字级索引:固定置换本底要按「名字」而不是按行来打乱
        syms = sorted({r["symbol"] for r in rows})
        self.symbols = syms
        sidx = {s: i for i, s in enumerate(syms)}
        self.sym_index = np.array([sidx[r["symbol"]] for r in rows], dtype=int)
        # 日子索引:序列互换本底要按「(名字, 日子)」取整条序列
        self.day_pos = {d: i for i, d in enumerate(self.days)}
        self.row_day_idx = np.array([self.day_pos[r["d"]] for r in rows], dtype=int)

    def day_scores(self, cols, shuffled=None):
        """{d: 该臂当日的分数向量}。多列臂(fo)= 各列**组内秩归一**后等权平均。"""
        out = {}
        for (s, e, d) in self.blocks:
            if len(cols) == 1:
                src = self.cols[cols[0]] if shuffled is None else shuffled[0]
                out[d] = src[s:e]
            else:
                acc = np.zeros(e - s, dtype=float)
                for j, c in enumerate(cols):
                    src = self.cols[c] if shuffled is None else shuffled[j]
                    acc += rank_norm(src[s:e])
                out[d] = acc / len(cols)
        return out

    def daily(self, cols, shuffled=None):
        """{d: 顶 1/3 − 底 1/3 的 30 天超额}。"""
        scores = self.day_scores(cols, shuffled)
        out = {}
        for (s, e, d) in self.blocks:
            v = daily_stat(scores[d], self.excess[s:e])
            if v is not None:
                out[d] = v
        return out


def shuffle_cols(seg, cols, rng):
    """每天在名字之间打乱该列分数(保留每日分布)。零假设:分数与名字无关。

    逐日块调用 apparatus.shuffle_within(块内均匀置换)——整列一次调用在重建段规模上要 194ms/次
    (object dtype 的组内比较),逐日块只要 4ms/次,统计量完全一样。
    """
    out = []
    for c in cols:
        base = seg.cols[c]
        v = base.copy()
        for (s, e, _d) in seg.blocks:
            blk = base[s:e]
            v[s:e] = np.asarray(shuffle_within(blk, [0] * (e - s), rng), dtype=float)
        out.append(v)
    return out


def draw_perm_keys(seg, rng):
    """抽一个**名字级**的固定置换键(全段每天同一个)。

    置换本身走 apparatus.shuffle_within(对名字全集调用一次);这里只把它变成
    「每个日子按同一把尺子重新分配分数」的字典序。
    """
    n = len(seg.symbols)
    base = list(range(n))
    return np.asarray(shuffle_within(base, [0] * n, rng), dtype=float)


def fixed_perm_cols(seg, cols, perm_keys):
    """固定置换本底:全段每天用**同一套**「名字→分数」的对应。

    当日分数的分布原样保留(升序),但**哪个名字拿哪个分数**由固定置换键决定,
    且这套对应跨天不变 ⇒ 拆掉「名字↔分数」,保留跨天的时间结构。
    零假设:分数与名字的对应是随机的;但一个名字的分数水平是持久的。
    """
    out = []
    for c in cols:
        base = seg.cols[c]
        v = base.copy()
        for (s, e, _d) in seg.blocks:
            keys = perm_keys[seg.sym_index[s:e]]
            order = np.argsort(keys, kind="stable")   # 名字按固定键排序
            vals = np.sort(base[s:e])                 # 当日分数升序
            v[s:e] = np.empty(e - s, dtype=float)
            v[s:e][order] = vals
        out.append(v)
    return out


def shuffle_whole_col(seg, cols, rng):
    """整列一次性置换:整条列的格子在**全段所有日子之间**一次性打乱。

    三条本底的差别(报告里并列报):
      * 逐日打乱 —— 每天各自重抽,保留每日分布,跨天无关;
      * 名字级固定置换 —— 全段每天同一个「名字→分数」对应,保留跨天结构;
      * 整列一次性 —— 整列一次性打乱,连每日分布都不保留(最宽的一条),
        只保留「分数都来自同一列」这件事。
    """
    out = []
    for c in cols:
        base = seg.cols[c]
        flat = base.tolist()
        sh = np.asarray(shuffle_within(flat, [0] * len(flat), rng), dtype=float)
        out.append(sh)
    return out


def name_day_matrix(seg, col):
    """M[名字, 日子] = 该名字该天的分数;该名字那天不在面板里 ⇒ NaN。"""
    cache = getattr(seg, "_ndm", None)
    if cache is None:
        cache = {}
        seg._ndm = cache
    if col in cache:
        return cache[col]
    M = np.full((len(seg.symbols), len(seg.days)), np.nan)
    for (s, e, d) in seg.blocks:
        di = seg.day_pos[d]
        M[seg.sym_index[s:e], di] = seg.cols[col][s:e]
    cache[col] = M
    return M


def draw_name_perm(seg, rng):
    """抽一个**名字级**的置换(一次抽一个,全段复用):名字 j 拿名字 perm[j] 的分数。

    置换本身走 apparatus.shuffle_within(对名字全集调用一次)。
    """
    n = len(seg.symbols)
    return np.asarray(shuffle_within(list(range(n)), [0] * n, rng), dtype=int)


def seq_swap_cols(seg, cols, perm):
    """**名字级序列互换**本底(判语口径,Seth 12-09 指定)。

    名字 j 拿名字 perm[j] 的**整条**分数序列:分数自己的时间变化原样保留
    (被换过去的那条序列一格不改),拆掉的是「这条分数序列属于哪个名字」。
    某个名字在某个日子缺席 ⇒ 那一格退回它自己的分(不引入别的列的值、不改当日多重集)。
    """
    out = []
    miss_total = 0
    for c in cols:
        M = name_day_matrix(seg, c)
        cand = M[perm, :][seg.sym_index, seg.row_day_idx]   # 名字 j 拿名字 perm[j] 的分
        own = M[seg.sym_index, seg.row_day_idx]
        miss = ~np.isfinite(cand)
        out.append(np.where(miss, own, cand))
        miss_total += int(miss.sum())
    seg._seq_swap_fallback_frac = miss_total / max(1, len(cols) * seg.n)
    return out


# 本底四条(每条 ≥500 抽,同一 seed 家族,seed = seed_base + offset + 臂序)
NULL_SPECS = [
    ("daily_shuffle", "逐日打乱", N_NULL, 0,
     lambda seg, cols, rng: shuffle_cols(seg, cols, rng)),
    ("fixed_perm", "名字级固定置换(强加完全持久的名次)", N_NULL_FIXED, 5000,
     lambda seg, cols, rng: fixed_perm_cols(seg, cols, draw_perm_keys(seg, rng))),
    ("whole_col", "整列一次性(全段所有日子之间一次)", N_NULL_WHOLE, 9000,
     lambda seg, cols, rng: shuffle_whole_col(seg, cols, rng)),
    ("seq_swap", "名字级序列互换(判语口径)", N_NULL_SEQ, 13000,
     lambda seg, cols, rng: seq_swap_cols(seg, cols, draw_name_perm(seg, rng))),
]
RULING_NULL = "seq_swap"      # 判语列(Seth 12-09)


def aggregate(daily, day_regime):
    vals = list(daily.values())
    full = float(np.mean(vals)) if vals else None
    per_reg = {}
    for d, v in daily.items():
        r = day_regime.get(d)
        if r:
            per_reg.setdefault(r, []).append(v)
    per_reg = {r: float(np.mean(v)) for r, v in per_reg.items()}
    return full, per_reg


def cut_windows(days, start_date, win=WIN_DAYS):
    """把日期切成不重叠的 win 天块,返回 {block_key: [dates]}。"""
    if not days:
        return {}
    s = datetime.strptime(start_date, "%Y-%m-%d").date()
    blocks = {}
    for d in days:
        dd = datetime.strptime(d, "%Y-%m-%d").date()
        idx = (dd - s).days // win
        blocks.setdefault(idx, []).append(d)
    return blocks


def window_values(daily, day_regime, start_date, regime=None, min_days=MIN_DAYS_PER_WINDOW):
    """窗值序列(重建段:不重叠 30 天窗)。regime=None ⇒ 全段;否则只取该 regime 的日子。"""
    days = sorted(d for d in daily if regime is None or day_regime.get(d) == regime)
    if not days:
        return []
    blocks = cut_windows(days, start_date)
    vals = []
    for _k in sorted(blocks):
        ds = blocks[_k]
        if len(ds) < min_days:
            continue
        vals.append(float(np.mean([daily[d] for d in ds])))
    return vals


def summarize_windows(vals):
    if len(vals) < 2:
        return {"n_windows": len(vals), "mean": (float(np.mean(vals)) if vals else None),
                "t": None, "t_ols": None, "nw_mean": None, "se": None, "positive_frac": None,
                "values": [round(v, 6) for v in vals]}
    arr = np.asarray(vals, dtype=float)
    # apparatus.newey_west_t 返回 (t, 均值, 标准误) —— 第二位是均值不是 p 值(11-07 唯一实现)
    t, m, se = newey_west_t(arr.tolist(), lags=2)
    sd = float(arr.std(ddof=1))
    t_ols = float(arr.mean() / (sd / np.sqrt(len(arr)))) if sd > 0 else None
    # newey_west_t 在样本太少(lags+2 以下)时返回 (None, None, None) —— 那是「算不出」,不是 0
    return {"n_windows": len(vals), "mean": float(arr.mean()),
            "t": (float(t) if t is not None else None),
            "t_ols": t_ols,
            "nw_mean": (float(m) if m is not None else None),
            "se": (float(se) if se is not None else None),
            "positive_frac": float((arr > 0).mean()),
            "values": [round(float(v), 6) for v in arr]}


# ─────────────────────────────────────────────────────────────────────────────
# 拉数
# ─────────────────────────────────────────────────────────────────────────────
def load_raw(force=False):
    os.makedirs(RAW_DIR, exist_ok=True)

    def cached(name):
        p = os.path.join(RAW_DIR, name)
        if os.path.exists(p) and not force:
            print(f"   [cache] {name}", flush=True)
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        return None

    def save(name, blob):
        with open(os.path.join(RAW_DIR, name), "w", encoding="utf-8") as f:
            json.dump(blob, f, ensure_ascii=False)
        print(f"   [saved] {name} rows={len(blob['rows'])}", flush=True)

    # 1) outcomes(加密)
    name = "outcomes_crypto.json"
    blob = cached(name)
    if blob is None:
        print("   [fetch] cis_standard_outcomes ...", flush=True)
        rows, total = fetch_paged("cis_standard_outcomes",
                                  "symbol,d,asset_class,grp,signal,grade,provenance,a_ret,panel_fwd_30d",
                                  "symbol.asc,d.asc", extra=["grp=eq.crypto"])
        blob = {"rows": rows, "server_total": total}
        save(name, blob)
    outcomes = blob["rows"]

    symbols = sorted({r["symbol"] for r in outcomes})

    # 2) 官方段分数
    name = "official.json"
    blob = cached(name)
    if blob is None:
        print("   [fetch] cis_official_daily ...", flush=True)
        rows, total = fetch_paged("cis_official_daily",
                                  "symbol,d,asset_class,cis_score,grade,signal,regime,pillar_f,pillar_m,pillar_o,pillar_s,pillar_a",
                                  "symbol.asc,d.asc")
        blob = {"rows": rows, "server_total": total}
        save(name, blob)
    official = blob["rows"]

    # 3) 重建段分数(只拉加密 symbol、只拉到 REBUILT_TO、只拉 v1.3)
    #    cis_rebuild_daily 有四个 code_ref(v1 / v1.1 / v1.2 / v1.3)⇒ 不过滤会拿到四份,
    #    按 (symbol,d) 建索引时谁在后面谁覆盖 ⇒ 换个返回顺序数就变。必须过滤 + 断言唯一。
    name = "rebuild_v13.json"
    blob = cached(name)
    if blob is None:
        print(f"   [fetch] cis_rebuild_daily ({len(symbols)} symbols, d≤{REBUILT_TO}, "
              f"code_ref={REBUILD_CODE_REF}) ...", flush=True)
        rows = []
        totals = 0
        with ThreadPoolExecutor(max_workers=4) as ex:
            futs = {ex.submit(fetch_paged, "cis_rebuild_daily",
                              "symbol,d,asset_class,score,raw_score,grade,signal,regime,code_ref,"
                              "pillar_f,pillar_m,pillar_o,pillar_s,pillar_a",
                              "symbol.asc,d.asc", ["symbol=eq." + s,
                                                   f"d=gte.{REBUILT_FROM}", f"d=lte.{REBUILT_TO}",
                                                   "code_ref=eq." + REBUILD_CODE_REF]): s
                    for s in symbols}
            for f in futs:
                r, t = f.result()
                rows.extend(r)
                totals += (t or 0)
        blob = {"rows": rows, "server_total": totals}
        save(name, blob)
    rebuild = blob["rows"]

    # 断言:每个 (symbol,d) 恰一行,且都是 v1.3
    seen = {}
    for r in rebuild:
        if r.get("code_ref") != REBUILD_CODE_REF:
            raise SystemExit(f"[fetch] rebuild 里有非 {REBUILD_CODE_REF} 的行: {r.get('code_ref')}")
        k = (r["symbol"], r["d"])
        if k in seen:
            raise SystemExit(f"[fetch] rebuild ({k}) 有重复行 —— code_ref 过滤没生效?")
        seen[k] = r
    print(f"   [check] rebuild (symbol,d) 唯一: {len(seen)} 行", flush=True)

    # 4) regime_daily
    name = "regime.json"
    blob = cached(name)
    if blob is None:
        print("   [fetch] regime_daily ...", flush=True)
        rows, total = fetch_paged("regime_daily", "d,regime_db", "d.asc")
        blob = {"rows": rows, "server_total": total}
        save(name, blob)
    regimes = blob["rows"]

    return outcomes, official, rebuild, regimes, symbols


def normalize_regime(s):
    if s is None:
        return None
    t = str(s).strip().upper().replace("-", "_").replace(" ", "_")
    if t in ("", "NONE", "NULL", "NAN"):
        return None
    return t


# ─────────────────────────────────────────────────────────────────────────────
# 组装 + 计算
# ─────────────────────────────────────────────────────────────────────────────
def build_segment(seg, outcomes, official, rebuild, day_regime):
    off_idx = {(r["symbol"], r["d"]): r for r in official}
    reb_idx = {(r["symbol"], r["d"]): r for r in rebuild}
    rows = []
    for o in outcomes:
        sym, d, prov = o["symbol"], o["d"], o["provenance"]
        if seg == "published":
            if prov != "published" or d < PUBLISHED_FROM:
                continue
            sc = off_idx.get((sym, d))
            comp_col = "cis_score"
        else:
            if d > REBUILT_TO or d < REBUILT_FROM:
                continue
            sc = reb_idx.get((sym, d))
            comp_col = "raw_score"
        if sc is None:
            continue
        a_ret = o.get("a_ret")
        panel = o.get("panel_fwd_30d")
        if a_ret is None or panel is None:
            continue
        pf = {p: sc.get("pillar_" + p) for p in PILLARS}
        if any(v is None for v in pf.values()):
            continue
        comp = sc.get(comp_col)
        if comp is None:
            continue
        rows.append({
            "d": d, "symbol": sym,
            "f": float(pf["f"]), "m": float(pf["m"]), "o": float(pf["o"]),
            "s": float(pf["s"]), "a": float(pf["a"]),
            "comp": float(comp),
            "excess": float(a_ret) - float(panel),
            "regime": day_regime.get(d),
        })
    rows.sort(key=lambda r: (r["d"], r["symbol"]))
    return rows


def run_segment(seg, rows, day_regime, day_regime_daily, seed_base):
    _T0 = time.time()
    s = Segment(seg, rows)
    days = s.days
    regimes = sorted({day_regime[d] for d in days if day_regime.get(d)})
    # regime_daily 只覆盖近端(2025-05-03 起)⇒ 「有标签 / 无标签」两段只是**探索性**切分,
    # 分 regime 的主口径改用打分表自带的 regime(重建段 v1.3 / 官方段官方表)。
    labeled_days = {d for d in days if day_regime_daily.get(d)}

    arms_out = {}
    for ai, (name, cols) in enumerate(ARMS):
        daily = s.daily(cols)
        full, per_reg = aggregate(daily, day_regime)
        lab_vals = [v for d, v in daily.items() if d in labeled_days]
        ear_vals = [v for d, v in daily.items() if d not in labeled_days]
        lab_full = float(np.mean(lab_vals)) if lab_vals else None
        ear_full = float(np.mean(ear_vals)) if ear_vals else None

        # ── 零分布(本底):四条并列 ─────────────────────────────────────────────
        # (1) 逐日打乱:每天各自重抽 ⇒ 每日统计量彼此独立 ⇒ 段均值的本底极窄;
        # (2) 名字级固定置换:强加**完全持久的名次**(每个名字的名次全段钉死);
        # (3) 整列一次性:整条列的格子在全段所有日子之间一次性打乱;
        # (4) **名字级序列互换(判语口径)**:名字 j 拿名字 π(j) 的**整条**分数序列,
        #     分数自己的时间变化原样保留 —— 拆掉的是「这条序列属于哪个名字」。
        nulls = {}
        for _key, _label, _n, _soff, _shuf in NULL_SPECS:
            _side = []

            def fn(rng, _s=s, _cols=cols, _side=_side, _dr=day_regime,
                   _db=day_regime_daily, _shuf=_shuf, _lab=labeled_days):
                sh = _shuf(_s, _cols, rng)
                ds = _s.daily(_cols, shuffled=sh)
                f, pr = aggregate(ds, _dr)
                _f_db, pr_db = aggregate(ds, _db)
                lv = [v for d, v in ds.items() if d in _lab]
                ev = [v for d, v in ds.items() if d not in _lab]
                _side.append((f, pr, pr_db,
                              float(np.mean(lv)) if lv else None,
                              float(np.mean(ev)) if ev else None))
                return f

            _null = None
            _err = None
            try:
                _null = null_distribution(fn, _n, seed=seed_base + _soff + ai)
            except NoOpNull as e:
                _err = str(e)
            _side = _side[:_n] if _null is not None else []
            nulls[_key] = {"label": _label, "null": _null, "err": _err, "side": _side,
                           "pct": (percentile_of(full, _null) if _null is not None else None)}

        side = nulls["daily_shuffle"]["side"]
        null = nulls["daily_shuffle"]["null"]
        null_err = nulls["daily_shuffle"]["err"]
        full_pct = nulls["daily_shuffle"]["pct"]
        fside = nulls["fixed_perm"]["side"]
        null_fixed = nulls["fixed_perm"]["null"]
        null_fixed_err = nulls["fixed_perm"]["err"]
        full_pct_fixed = nulls["fixed_perm"]["pct"]
        wside = nulls["whole_col"]["side"]
        null_whole = nulls["whole_col"]["null"]
        null_whole_err = nulls["whole_col"]["err"]
        full_pct_whole = nulls["whole_col"]["pct"]
        qside = nulls["seq_swap"]["side"]
        null_seq = nulls["seq_swap"]["null"]
        null_seq_err = nulls["seq_swap"]["err"]
        full_pct_seq = nulls["seq_swap"]["pct"]      # ← 判语口径(Seth 12-09)

        null_lab = [x[3] for x in side if x[3] is not None]
        null_ear = [x[4] for x in side if x[4] is not None]
        lab_pct = percentile_of(lab_full, null_lab) if null_lab else None
        ear_pct = percentile_of(ear_full, null_ear) if null_ear else None
        # 子期分位:四条本底各算一遍(判语口径那一条为主)
        sub_pct = {}
        for _key, _sd in nulls.items():
            _side = _sd["side"]
            _lv = [x[3] for x in _side if x[3] is not None]
            _ev = [x[4] for x in _side if x[4] is not None]
            sub_pct[_key] = {
                "labeled": (percentile_of(lab_full, _lv) if _lv else None),
                "unlabeled": (percentile_of(ear_full, _ev) if _ev else None),
            }
        print(f"   [{seg}/{name}] arms done: full={None if full is None else round(full * 100, 4)}pp "
              f"pct_daily={full_pct} pct_fixed={full_pct_fixed} pct_whole={full_pct_whole} "
              f"pct_seq={full_pct_seq} "
              f"labeled={None if lab_full is None else round(lab_full * 100, 4)}pp "
              f"lpct={lab_pct} early={None if ear_full is None else round(ear_full * 100, 4)}pp "
              f"epct={ear_pct} elapsed={round(time.time() - _T0, 1)}s", flush=True)

        sides = {"daily_shuffle": side, "fixed_perm": fside,
                 "whole_col": wside, "seq_swap": qside}

        def _reg_grid(daily_vals, labels, side_idx):
            """分 regime 的格子:实际 pp · 各本底分位 · 窗级统计。

            side_idx=1 → 按**打分表自带**的 regime 分组;side_idx=2 → 按 **regime_daily 当日标签**分组。
            """
            grid = {}
            regs = sorted({labels[d] for d in daily_vals if labels.get(d)})
            for r in regs:
                actual_r = float(np.mean([v for d, v in daily_vals.items()
                                          if labels.get(d) == r]))
                pct_by_null = {}
                for _key, _sd in sides.items():
                    vals = [x[side_idx][r] for x in _sd if r in (x[side_idx] or {})]
                    pct_by_null[_key] = (percentile_of(actual_r, vals) if vals else None)
                reg_windows = window_values(daily_vals, labels, s.start, regime=r,
                                            min_days=MIN_DAYS_PER_REGIME_WINDOW)
                reported = len(reg_windows) >= MIN_REGIME_WINDOWS
                n_days_r = len([d for d in daily_vals if labels.get(d) == r])
                grid[r] = {
                    "actual_pct": actual_r * 100.0,
                    # 判语列 = 序列互换;其余三条并列
                    "null_percentile": pct_by_null.get(RULING_NULL),
                    "null_percentile_by_null": pct_by_null,
                    "null_percentile_seq_swap": pct_by_null.get("seq_swap"),
                    "null_percentile_fixed_perm": pct_by_null.get("fixed_perm"),
                    "null_percentile_daily_shuffle": pct_by_null.get("daily_shuffle"),
                    "null_percentile_whole_col": pct_by_null.get("whole_col"),
                    # 不够窗下限的 regime:**不给符号**(Seth 12-09:不可判),不计入「两个 regime 同号」
                    "same_sign_as_full": (None if not reported else
                                          (actual_r is not None and full is not None
                                           and math.copysign(1, actual_r) == math.copysign(1, full))),
                    "n_days": n_days_r,
                    "n_windows": len(reg_windows),
                    "windows": summarize_windows(reg_windows),
                    "reported": reported,
                    "undecidable": (not reported),
                    "undecidable_reason": (None if reported else
                                            f"不可判({n_days_r} 天,有效窗 {len(reg_windows)} "
                                            f"< {MIN_REGIME_WINDOWS})"),
                }
            return grid

        reg_out = _reg_grid(daily, day_regime, 1)              # 打分表自带 regime(主口径)
        reg_out_db = _reg_grid(daily, day_regime_daily, 2)      # regime_daily 当日标签(卡上字面的标签源)

        win_all = window_values(daily, day_regime, s.start, regime=None,
                                min_days=MIN_DAYS_PER_WINDOW)
        win_sig = summarize_windows(win_all)

        n_same = sum(1 for v in reg_out.values()
                     if v["reported"] and v["same_sign_as_full"]
                     and v["null_percentile"] is not None
                     and v["null_percentile"] >= REGIME_MIN_PERCENTILE)
        n_same_inv = sum(1 for v in reg_out.values()
                         if v["reported"] and v["same_sign_as_full"]
                         and v["null_percentile"] is not None
                         and v["null_percentile"] <= (1.0 - REGIME_MIN_PERCENTILE))
        # 「同号」只数**已报**的 regime(有效窗 ≥ MIN_REGIME_WINDOWS);不报的不参与
        n_same_sign_only = sum(1 for v in reg_out.values()
                               if v["same_sign_as_full"] and v["reported"])
        # 同一判据在另三条本底下各数一遍(并列读数;reg_out["null_percentile"] = 判语口径 = 序列互换)
        n_same_by_null = {}
        for _key in ("daily_shuffle", "fixed_perm", "whole_col", "seq_swap"):
            n_same_by_null[_key] = sum(
                1 for v in reg_out.values()
                if v["reported"] and v["same_sign_as_full"]
                and v["null_percentile_by_null"].get(_key) is not None
                and v["null_percentile_by_null"][_key] >= REGIME_MIN_PERCENTILE)
        n_same_fixed_perm = n_same_by_null["fixed_perm"]
        # 卡上写死的判据(T-483 acceptance):全段分位 ≥ 0.95 且**至少两个已报 regime 里同号** ⇒「有挑的信息」。
        # 判语按**序列互换**那行分位写(Seth 12-09 指定的判语口径);另三条本底并列报。
        # 严格版(额外要求该 regime 自己的分位也 ≥ 0.95)另报,不替换预注册判据。
        verdict = bool(full_pct_seq is not None and full_pct_seq >= REGIME_MIN_PERCENTILE
                       and n_same_sign_only >= 2)
        verdict_strict = bool(full_pct_seq is not None and full_pct_seq >= REGIME_MIN_PERCENTILE
                              and n_same >= 2)
        verdict_inv = bool(full_pct_seq is not None and full_pct_seq <= (1.0 - REGIME_MIN_PERCENTILE)
                           and n_same_sign_only >= 2)
        verdict_inv_strict = bool(full_pct_seq is not None and full_pct_seq <= (1.0 - REGIME_MIN_PERCENTILE)
                                  and n_same_inv >= 2)
        # 另三条本底口径下的同一判据(并列报,不替换上面的判语)
        verdict_fixed_perm = bool(full_pct_fixed is not None
                                  and full_pct_fixed >= REGIME_MIN_PERCENTILE
                                  and n_same_sign_only >= 2)
        verdict_daily_shuffle = bool(full_pct is not None and full_pct >= REGIME_MIN_PERCENTILE
                                     and n_same_sign_only >= 2)
        verdict_whole_col = bool(full_pct_whole is not None
                                 and full_pct_whole >= REGIME_MIN_PERCENTILE
                                 and n_same_sign_only >= 2)

        arms_out[name] = {
            "cols": cols,
            "n_days": len(daily),
            "daily_pp": {d: round(v * 100.0, 4) for d, v in sorted(daily.items())},
            "full_mean_pct": (full * 100.0) if full is not None else None,
            # 判语列 = 名字级序列互换(Seth 12-09);另三条本底并列
            "null_percentile": full_pct_seq,
            "null_percentile_ruling_source": RULING_NULL,
            "null_percentile_seq_swap": full_pct_seq,
            "null_percentile_fixed_perm": full_pct_fixed,
            "null_percentile_daily_shuffle": full_pct,
            "null_percentile_whole_col": full_pct_whole,
            "null_mean_pct_whole_col": ((float(np.mean(null_whole)) * 100.0)
                                         if null_whole is not None else None),
            "null_err_whole_col": null_whole_err,
            "null_mean_pct": (float(np.mean(null)) * 100.0) if null is not None else None,
            "null_mean_pct_fixed_perm": ((float(np.mean(null_fixed)) * 100.0)
                                         if null_fixed is not None else None),
            "null_mean_pct_seq_swap": ((float(np.mean(null_seq)) * 100.0)
                                       if null_seq is not None else None),
            "null_p5_pct_fixed_perm": (float(np.percentile(null_fixed, 5)) * 100.0
                                       if null_fixed is not None else None),
            "null_p95_pct_fixed_perm": (float(np.percentile(null_fixed, 95)) * 100.0
                                        if null_fixed is not None else None),
            "null_p5_pct_seq_swap": (float(np.percentile(null_seq, 5)) * 100.0
                                     if null_seq is not None else None),
            "null_p95_pct_seq_swap": (float(np.percentile(null_seq, 95)) * 100.0
                                      if null_seq is not None else None),
            "null_err": null_err,
            "null_fixed_err": null_fixed_err,
            "null_seq_err": null_seq_err,
            "seq_swap_fallback_frac": getattr(s, "_seq_swap_fallback_frac", None),
            "windows": win_sig,
            "per_regime": reg_out,
            "per_regime_regime_daily": reg_out_db,
            "n_regimes_same_sign_and_passing": n_same,
            "n_regimes_same_sign_and_passing_inverse": n_same_inv,
            "n_regimes_same_sign_and_passing_by_null": n_same_by_null,
            "n_regimes_same_sign": n_same_sign_only,
            "labeled_period": {
                "n_days": len(lab_vals),
                "mean_pct": (lab_full * 100.0) if lab_full is not None else None,
                "null_percentile": sub_pct[RULING_NULL]["labeled"],
                "null_percentile_by_null": {k: v["labeled"] for k, v in sub_pct.items()},
            },
            "unlabeled_period": {
                "n_days": len(ear_vals),
                "mean_pct": (ear_full * 100.0) if ear_full is not None else None,
                "null_percentile": sub_pct[RULING_NULL]["unlabeled"],
                "null_percentile_by_null": {k: v["unlabeled"] for k, v in sub_pct.items()},
            },
            "verdict_has_selection": verdict,
            "verdict_has_selection_strict": verdict_strict,
            "verdict_has_selection_inverse": verdict_inv,
            "verdict_has_selection_inverse_strict": verdict_inv_strict,
            "verdict_has_selection_fixed_perm": verdict_fixed_perm,
            "verdict_has_selection_daily_shuffle": verdict_daily_shuffle,
            "verdict_has_selection_whole_col": verdict_whole_col,
        }
    return {"segment": seg, "n_rows": len(rows), "n_days": len(days),
            "first_day": days[0] if days else None, "last_day": days[-1] if days else None,
            "regimes": regimes, "arms": arms_out}


# ─────────────────────────────────────────────────────────────────────────────
# 自检
# ─────────────────────────────────────────────────────────────────────────────
def selftest():
    rng = np.random.default_rng(7)
    # 1) 合成面板:分数 = 真实超额 ⇒ 顶组应显著高于底组
    n, days_n = 24, 20
    rows = []
    for d in range(days_n):
        ex = rng.normal(0.01, 0.05, n)
        sc = ex + rng.normal(0, 1e-6, n)
        for i in range(n):
            rows.append({"d": f"2026-01-{d+1:02d}", "symbol": f"S{i:02d}", "f": sc[i], "m": sc[i],
                         "o": sc[i], "s": sc[i], "a": sc[i], "comp": sc[i], "excess": ex[i],
                         "regime": "TEST"})
    seg = Segment("test", rows)
    daily = seg.daily(["f"])
    assert len(daily) == days_n, f"合成面板应出 {days_n} 个截面日,出了 {len(daily)}"
    assert all(v > 0 for v in daily.values()), "分数=超额时,顶−底应全为正"

    # 2) 打乱后统计量应掉到 0 附近
    sh = shuffle_cols(seg, ["f"], rng)
    d2 = seg.daily(["f"], shuffled=sh)
    assert abs(float(np.mean(list(d2.values())))) < 0.02, "打乱后不应还留着挑选力"

    # 3) shuffle_within 保留每日分布(逐日块打乱也必须保留)
    flat = [r["f"] for r in rows]
    grp = [r["d"] for r in rows]
    shv = shuffle_within(flat, grp, rng)
    for (s, e, d) in seg.blocks:
        a = sorted(float(rows[i]["f"]) for i in range(s, e))
        b = sorted(float(v) for v, g in zip(shv, grp) if g == d)
        assert a == b, "打乱必须保留每日分布"
    shb = shuffle_cols(seg, ["f"], rng)[0]
    for (s, e, d) in seg.blocks:
        a = sorted(float(rows[i]["f"]) for i in range(s, e))
        b = sorted(float(v) for v in shb[s:e])
        assert a == b, "逐日块打乱必须保留当日分布"

    # 4) percentile_of 单调
    null = list(np.linspace(-1, 1, 101))
    assert percentile_of(0.0, null) == 0.5, "percentile_of 应在中位附近"
    assert percentile_of(2.0, null) > percentile_of(0.5, null)

    # 5) 窗切分不重叠且覆盖
    days = ["2026-01-%02d" % (i + 1) for i in range(29)]
    blocks = cut_windows(days, "2026-01-01")
    assert len(blocks) == 1 and len(blocks[0]) == 29, "29 天应落在一个 30 天窗里"
    days2 = ["2026-01-%02d" % (i + 1) for i in range(31)]
    assert len(cut_windows(days2, "2026-01-01")) == 2, "31 天应切成两个窗"

    # 6) 秩归一
    v = np.array([3.0, 1.0, 2.0, np.nan])
    rn = rank_norm(v)
    assert np.isnan(rn[3]) and abs(rn[1] - 0.0) < 1e-12 and abs(rn[2] - 0.5) < 1e-12

    # 7) normalize_regime
    assert normalize_regime("Risk-Off") == "RISK_OFF"
    assert normalize_regime("Neutral") == "NEUTRAL"
    assert normalize_regime(None) is None
    assert normalize_regime("None") is None

    # 8) 整列一次性置换:全列多重集不变,每日分布**不**保留
    shw = shuffle_whole_col(seg, ["f"], rng)[0]
    assert sorted(shw.tolist()) == sorted(seg.cols["f"].tolist()), "整列置换必须保留全列多重集"
    kept = 0
    for (s, e, d) in seg.blocks:
        a = sorted(float(rows[i]["f"]) for i in range(s, e))
        b = sorted(float(v) for v in shw[s:e])
        kept += int(a == b)
    assert kept < len(seg.blocks), "整列一次性置换不该保留每日分布"

    # 9) 名字级序列互换:互换后每个名字的序列逐日等于另一个名字的原序列
    perm = draw_name_perm(seg, rng)
    sw = seq_swap_cols(seg, ["f"], perm)[0]
    M = name_day_matrix(seg, "f")
    for j in range(len(seg.symbols)):
        rows_j = np.where(seg.sym_index == j)[0]
        assert len(rows_j) > 0, "每个名字都该有行"
        for i in rows_j:
            di = seg.row_day_idx[i]
            expect = M[perm[j], di]
            got = sw[i]
            if np.isnan(expect):
                assert np.isclose(got, M[j, di]), "搭档缺席的那一格必须退回自己的分"
            else:
                assert np.isclose(got, expect), \
                    "序列互换后,name j 的序列必须逐日等于 name perm[j] 的原序列"
    for (s, e, d) in seg.blocks:
        a = sorted(float(rows[i]["f"]) for i in range(s, e))
        b = sorted(float(v) for v in sw[s:e])
        assert a == b, "序列互换必须保留当日分数分布"

    print("SELFTEST OK: 9 组断言全过")
    return True


# ─────────────────────────────────────────────────────────────────────────────
# main
# ─────────────────────────────────────────────────────────────────────────────
def cmd_run(force=False):
    os.makedirs(MAC_ROOT, exist_ok=True)
    outcomes, official, rebuild, regimes, symbols = load_raw(force=force)

    # ── regime 的三个来源 ────────────────────────────────────────────────────
    # (a) 主口径:**打分表自带的 regime** —— 官方段 = cis_official_daily.regime;
    #     重建段 = cis_rebuild_daily(v1.3).regime。2025-05-03 之前 regime_daily 没有标签,
    #     主口径照样有(来自重建表)⇒ regime 分段覆盖整段,不是只有近端。
    # (b) 探索性:**regime_daily.regime_db**(覆盖 2025-05-03 起)—— 只用来切
    #     「有标签 / 无标签」两段,不参与主口径的 regime 分段。
    def _by_day(rows, key):
        out, conflicts = {}, 0
        for r in rows:
            v = normalize_regime(r.get(key))
            d = r["d"]
            if d in out and out[d] != v:
                conflicts += 1
            if d not in out:
                out[d] = v
        return out, conflicts

    reg_official, c_official = _by_day(official, "regime")
    reg_rebuild, c_rebuild = _by_day(rebuild, "regime")
    reg_db, c_db = _by_day(regimes, "regime_db")

    all_days = sorted({o["d"] for o in outcomes})
    day_regime_pub = {d: (reg_official.get(d) or reg_db.get(d)) for d in all_days}
    day_regime_reb = {d: (reg_rebuild.get(d) or reg_db.get(d)) for d in all_days}
    seg_regime = {"published": day_regime_pub, "rebuilt": day_regime_reb}

    # 一致性核对:regime_daily 与打分表自带的 regime 在重叠日是否一致(只报数,不改口径)
    def _agree(a, b):
        ov = [d for d in b if d in a and a[d] and b[d]]
        ag = sum(1 for d in ov if a[d] == b[d])
        return {"overlap_days": len(ov), "agree_days": ag,
                "agree_rate": (round(ag / len(ov), 4) if ov else None)}

    label_agreement = {
        "published": _agree(reg_official, reg_db),
        "rebuilt": _agree(reg_rebuild, reg_db),
    }
    overlap = [d for d in reg_db if d in reg_rebuild]
    agree = sum(1 for d in overlap if reg_db[d] == reg_rebuild[d])
    reg_days = sorted(reg_db)

    seg_rows = {
        "published": build_segment("published", outcomes, official, rebuild, day_regime_pub),
        "rebuilt": build_segment("rebuilt", outcomes, official, rebuild, day_regime_reb),
    }

    out = {
        "card": "T-483",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "house_rules": HOUSE_RULES,
        "data": {
            "n_crypto_symbols": len(symbols),
            "crypto_symbols": symbols,
            "outcomes_rows": len(outcomes),
            "official_rows": len(official),
            "rebuild_rows": len(rebuild),
            "regime_rows": len(regimes),
            "regime_first_day": reg_days[0] if reg_days else None,
            "regime_last_day": reg_days[-1] if reg_days else None,
            "regime_labels": sorted({v for v in reg_db.values() if v}),
            "regime_source_conflicts": {
                "cis_official_daily": c_official,
                "cis_rebuild_daily": c_rebuild,
                "regime_daily": c_db,
            },
            "regime_daily_vs_rebuild_overlap_days": len(overlap),
            "regime_daily_vs_rebuild_agree": agree,
            # 两套 regime 标签的逐日一致率(打分表自带 vs regime_daily 当日标签)
            "regime_label_agreement": label_agreement,
            "published_from": PUBLISHED_FROM,
            "rebuilt_to": REBUILT_TO,
        },
        "segments": {},
    }
    for i, (seg, rows) in enumerate(seg_rows.items()):
        print(f"[run] segment={seg} rows={len(rows)} ...", flush=True)
        out["segments"][seg] = run_segment(seg, rows, seg_regime[seg], reg_db, SEED + 1000 * i)
        for arm, v in out["segments"][seg]["arms"].items():
            print(f"   {seg:9s} {arm:9s} full={v['full_mean_pct']} pct={v['null_percentile']} "
                  f"verdict={v['verdict_has_selection']} inv={v['verdict_has_selection_inverse']}",
                  flush=True)

    # 每日统计量:段长的挪到 Mac 数据根,短的留在结果 JSON 里(便于逐日核对 Seth 的数)
    daily_dump = {}
    for seg, sv in out["segments"].items():
        for arm, v in sv["arms"].items():
            if len(v["daily_pp"]) > 60:
                daily_dump[f"{seg}/{arm}"] = v.pop("daily_pp")
    with open(DAILY_JSON, "w", encoding="utf-8") as f:
        json.dump(daily_dump, f, ensure_ascii=False, indent=1)

    with open(SUMMARY_JSON, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("[run] wrote", SUMMARY_JSON, "and", DAILY_JSON)


def cmd_merge():
    with open(SUMMARY_JSON, "r", encoding="utf-8") as f:
        out = json.load(f)
    os.makedirs(os.path.dirname(RESULTS_JSON), exist_ok=True)
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("[merge] wrote", RESULTS_JSON)
    for seg, sv in out["segments"].items():
        print(f"--- {seg}: {sv['n_rows']} rows / {sv['n_days']} days "
              f"({sv['first_day']} → {sv['last_day']})")
        for arm, v in sv["arms"].items():
            fm = v["full_mean_pct"]
            print(f"  {arm:9s} full={fm if fm is None else round(fm, 3)}pp  "
                  f"null_pct(判语·序列互换)={v['null_percentile_seq_swap']}  "
                  f"null_pct_fixed={v['null_percentile_fixed_perm']}  "
                  f"null_pct_daily={v['null_percentile_daily_shuffle']}  "
                  f"null_pct_whole={v['null_percentile_whole_col']}  "
                  f"n_regime_same_and_pass={v['n_regimes_same_sign_and_passing']}  "
                  f"VERDICT={'有挑的信息' if v['verdict_has_selection'] else '没有'}")


def cmd_report():
    """把结果 JSON 压成一张人读的表(报告与最终回复都从这里取数)。"""
    with open(SUMMARY_JSON, "r", encoding="utf-8") as f:
        out = json.load(f)
    for seg, sv in out["segments"].items():
        print(f"\n=== {seg}: {sv['n_rows']} 行 / {sv['n_days']} 天 "
              f"({sv['first_day']} → {sv['last_day']}) ===")
        for arm, v in sv["arms"].items():
            w = v["windows"]
            print(f"\n-- {arm}: 全段 {v['full_mean_pct']:.3f}pp  "
                  f"分位(判语·序列互换) {v['null_percentile_seq_swap']}  "
                  f"固定置换分位 {v['null_percentile_fixed_perm']}  "
                  f"逐日分位 {v['null_percentile_daily_shuffle']}  "
                  f"整列分位 {v['null_percentile_whole_col']}  "
                  f"同号 regime {v['n_regimes_same_sign']}  "
                  f"判据(正向)={v['verdict_has_selection']} 严格版={v['verdict_has_selection_strict']}  "
                  f"镜像(反向)={v['verdict_has_selection_inverse']}")
            print(f"   有标签段: {v['labeled_period']['mean_pct']}pp 分位 {v['labeled_period']['null_percentile']} "
                  f"(n_days={v['labeled_period']['n_days']}) | "
                  f"无标签段: {v['unlabeled_period']['mean_pct']}pp 分位 {v['unlabeled_period']['null_percentile']} "
                  f"(n_days={v['unlabeled_period']['n_days']})")
            print(f"   全段窗: n={w['n_windows']} mean={None if w['mean'] is None else round(w['mean'] * 100, 3)}pp "
                  f"t(NW)={w['t']} t(OLS)={w['t_ols']} se={None if w['se'] is None else round(w['se'] * 100, 4)}pp "
                  f"正窗占比={w['positive_frac']} "
                  f"窗值={[round(x, 2) for x in w['values']]}")
            for r, rv in sorted(v["per_regime"].items()):
                if not rv["reported"]:
                    print(f"   [regime {r}] {rv['undecidable_reason']} "
                          f"实际={None if rv['actual_pct'] is None else round(rv['actual_pct'], 3)}pp "
                          f"n_days={rv['n_days']}")
                    continue
                rw = rv["windows"]
                print(f"   [regime {r}] 实际={rv['actual_pct']:.3f}pp 分位={rv['null_percentile']} "
                      f"整列分位={rv['null_percentile_whole_col']} "
                      f"同号={rv['same_sign_as_full']} n_days={rv['n_days']} 窗={rw['n_windows']} "
                      f"mean={None if rw['mean'] is None else round(rw['mean'] * 100, 3)}pp "
                      f"t(NW)={rw['t']} t(OLS)={rw['t_ols']} 正窗={rw['positive_frac']}")
            print("   —— 同一格,改用 regime_daily 当日标签分组(卡上字面的标签源)——")
            for r, rv in sorted(v.get("per_regime_regime_daily", {}).items()):
                if not rv["reported"]:
                    print(f"   [rd-regime {r}] {rv['undecidable_reason']} "
                          f"实际={None if rv['actual_pct'] is None else round(rv['actual_pct'], 3)}pp "
                          f"n_days={rv['n_days']}")
                    continue
                rw = rv["windows"]
                print(f"   [rd-regime {r}] 实际={rv['actual_pct']:.3f}pp 分位={rv['null_percentile']} "
                      f"固定={rv['null_percentile_fixed_perm']} 逐日={rv['null_percentile_daily_shuffle']} "
                      f"整列={rv['null_percentile_whole_col']} "
                      f"同号={rv['same_sign_as_full']} n_days={rv['n_days']} 窗={rw['n_windows']} "
                      f"mean={None if rw['mean'] is None else round(rw['mean'] * 100, 3)}pp "
                      f"t(NW)={rw['t']} 正窗={rw['positive_frac']}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--selftest" in args:
        selftest()
    elif "--run" in args:
        cmd_run(force="--refresh" in args)
    elif "--merge" in args:
        cmd_merge()
    elif "--report" in args:
        cmd_report()
    else:
        print(__doc__)
        sys.exit(2)
