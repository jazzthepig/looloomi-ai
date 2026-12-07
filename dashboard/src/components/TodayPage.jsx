/**
 * Today (/today) — the front-end upgrade's first page (2026-12-07).
 *
 * One page that says what the account decided today, what set it, and how real money compares with holding
 * the core. Everything comes from GET /api/v1/today; the sentences are built there from state codes, so this
 * page never paraphrases internal reasoning. Rules on this page:
 *   - every number carries its as-of date; nothing unreadable is drawn as zero (missing → "not readable");
 *   - weights only, never dollar amounts;
 *   - it describes what our own account did, never what a reader should do.
 */
import { useEffect, useMemo, useState } from "react";
import SiteNav from "./SiteNav";
import { T, FONTS as F } from "../tokens";

// ── words ─────────────────────────────────────────────────────────────────────────────────────────────
const L = {
  en: {
    title: "Today",
    sub: (plan, d) => `The decision for ${plan}, computed on the ${d} UTC close.`,
    loading: "Reading today's record…",
    error: "Today's record could not be read, so nothing is shown in its place.",
    retry: "Try again",
    receipt: "Decision receipt",
    exposure: "Crypto exposure",
    setBy: "Set by",
    inForce: "In force",
    scope: "Scope",
    idle: "Idle cash",
    follows: "Live account follows the desk",
    yes: "Yes", no: "No",
    zero: "Layer-zero readings",
    zeroNote: "What the cycle judgment is read from. Descriptive and point-in-time; not a forecast.",
    checklist: "Weekly checklist", narrative: "Risk-theme headlines", leverage: "Leverage", redflags: "Red flags",
    cross: "Cross-asset leader, 91 days", style: "Crypto style, 91 days",
    notReadable: "Not readable today",
    noFlags: "None raised",
    nFlags: (n) => `${n} raised`,
    dist200: "Distance from the 200-day average",
    noSurge: (n) => `No theme surging (${n ?? "—"} headlines)`,
    since: "since",
    structure: "Weekly structure broken", stable: "Stablecoin supply, 30 days", taker: "Taker demand share, 30 days",
    funding: "Funding, 7 days annualised", oi: "Open interest, 30 days",
    majors: "Majors", alts: "Alts",
    legs: "Live account — four legs",
    legsNote: "Shares of net value. Target is the rule's weight for the leg; actual is the latest daily mark. Dollar amounts are not published.",
    target: "Target", actual: "Actual", inMarket: "In the market",
    other: "Outside the four legs",
    tickets: (c) => `Single-name tickets run beside the four legs, gross notional capped at ${c} of net value.`,
    bridge: "From holding the core to real money",
    bridgeNote: "Period returns over the same window. Each step is the difference in percentage points, and the steps add up to the live account minus the benchmark.",
    deskVsCore: "Risk desk (paper) against the core",
    windows: { since_real_start: "Since live start", "30d": "30 days", "1d": "1 day" },
    asOf: "As of", decision: "decision", desk: "desk", account: "account",
    howTo: "How to read this page",
    proof: "Every book, its evidence class and the daily anchors",
    agents: "For agents: the same receipt as JSON",
    day: "Day",
    latest: "Latest",
    viewing: (d) => `You are looking at the record written for ${d}. Past days are frozen; nothing on this view is recomputed.`,
    noRecord: (d) => `No decision record was written for ${d}.`,
    pods: "The risk desk's roster",
    podsNote: "Every paper book, the ruler it is judged by, the cap it may take and the weight the desk gave it today. No book takes weight until its forward evidence clears the desk's bar.",
    colBook: "Book", colRole: "Role", colRuler: "Ruler", colBudget: "Cap", colDesk: "Desk weight",
    colStop: "Drawdown / stop", colUw: "Days under water", colN: "Forward days",
    curve: "Live account since the start",
    curveNote: "The account's value indexed to its first day. Up to 30 November it is the whole account's daily mark, and on several days cash moved by about a sixth of the account without a recorded flow or system order — that stretch is unverified (dashed). From 1 December it is the system's own sub-ledger, with the owner's separate trades excluded (solid).",
    cSys: (d) => `System, since ${d}`, cMax: "Deepest drawdown (system)", cNow: "Drawdown now (system)",
    cUw: "Days under water (system)", cWhole: (d) => `Whole account since ${d} (unverified stretch)`,
    splitMark: "system sub-ledger from here",
    bridgeCaveat: "This window starts before 1 December, so the live-account level carries the unverified stretch of the whole account.",
  },
  zh: {
    title: "今天",
    sub: (plan, d) => `${plan} 的决定,按 ${d} 的 UTC 收盘计算。`,
    loading: "正在读今天的记录…",
    error: "读不到今天的记录,这里不放任何替代内容。",
    retry: "重试",
    receipt: "决策回执",
    exposure: "加密敞口",
    setBy: "由谁定",
    inForce: "生效",
    scope: "范围",
    idle: "闲置现金",
    follows: "真钱跟随风险台",
    yes: "是", no: "否",
    zero: "⓪ 读数",
    zeroNote: "周期判断依据的读数。只描述、按时点;不是预测。",
    checklist: "周线清单", narrative: "风险主题标题", leverage: "杠杆", redflags: "红旗",
    cross: "跨资产领先,91 天", style: "加密风格,91 天",
    notReadable: "今天读不到",
    noFlags: "没有",
    nFlags: (n) => `${n} 面`,
    dist200: "离 200 日线",
    noSurge: (n) => `没有主题暴增(${n ?? "—"} 条标题)`,
    since: "自",
    structure: "周线结构坏", stable: "稳定币供应,30 天", taker: "主动买盘占比,30 天",
    funding: "资金费,7 天年化", oi: "未平仓,30 天",
    majors: "大币", alts: "山寨",
    legs: "真钱账户 — 四条腿",
    legsNote: "占净值的比例。目标 = 规则给这条腿的权重;实际 = 最近一次日终盯市。金额不公开。",
    target: "目标", actual: "实际", inMarket: "在场",
    other: "四条腿之外",
    tickets: (c) => `单票在四条腿之外另算,名义合计上限为净值的 ${c}。`,
    bridge: "从持有核心到真钱",
    bridgeNote: "同一窗口的期间收益。每一步是百分点差,各步相加 = 真钱 − 基准。",
    deskVsCore: "风险台(纸面)对核心",
    windows: { since_real_start: "真钱开账以来", "30d": "30 天", "1d": "1 天" },
    asOf: "截至", decision: "决定", desk: "风险台", account: "账户",
    howTo: "怎么读这一页",
    proof: "全部账本、证据等级与每日锚定",
    agents: "给 agent:同一份回执的 JSON",
    day: "日期",
    latest: "最新",
    viewing: (d) => `你在看 ${d} 那天写下的记录。过去的日子已冻结,这一页不重算任何数字。`,
    noRecord: (d) => `${d} 没有写决策记录。`,
    pods: "风险台的名册",
    podsNote: "每一本纸面账本:用哪把尺评、最多能拿多少、风险台今天给了多少。前向证据过不了风险台的门槛,就一分不给。",
    colBook: "账本", colRole: "岗位", colRuler: "尺", colBudget: "上限", colDesk: "风险台权重",
    colStop: "回撤 / 止损线", colUw: "水下天数", colN: "前向天数",
    curve: "真钱账户,开账以来",
    curveNote: "账户价值,以首日为 1。11 月 30 日及以前是整个账户的日终盯市,其中几天现金动了账户的约六分之一,却没有记录到出入金或系统的单 —— 这一段未核(虚线)。12 月 1 日起是系统自己的子账,所有者另外的交易不计(实线)。",
    cSys: (d) => `系统,自 ${d}`, cMax: "最深回撤(系统)", cNow: "当前回撤(系统)",
    cUw: "水下天数(系统)", cWhole: (d) => `整个账户,自 ${d}(含未核的一段)`,
    splitMark: "此处起为系统子账",
    bridgeCaveat: "这个窗口从 12 月 1 日之前开始,真钱这一层含整个账户未核的那一段。",
  },
};
const ROLE = { zero: ["Layer zero", "⓪"], core: ["Core", "核心"], source: ["Reads a cause", "读因"],
  execution: ["How the core is held", "持有方式"], control: ["Control", "对照"] };
const RULER = { excess: ["Excess over the core", "对 ① 的超额"], own: ["Own return", "自身收益"],
  zero: ["Drawdown cut", "削掉的回撤"] };
const STOP = { ok: ["Within range", "在范围内"], near: ["Near the stop", "接近止损"], breached: ["Stop reached", "到线"],
  "n/a": ["—", "—"] };
const LAYER = { "组合层": ["Portfolio layer", "组合层"], "单票": ["Tickets", "单票"] };
const SET_BY = {
  manager_call: ["Manager's call", "管理人判断"],
  system_checklist: ["System checklist (default)", "系统清单(默认)"],
  none: ["Default rules", "默认规则"],
};
const ZERO_STATE = { on: ["In the market", "在场"], off: ["No new risk", "不加新风险"], flat: ["Out of the market", "空仓"],
  short: ["Out of the market (bearish stance)", "空仓(偏空)"] };
const SLEEVE = { lend: ["Stablecoin lending", "稳定币借贷"], carry: ["Funding-rate carry", "资金费套息"] };
const CHECK = { defend: ["Defend", "防守"], watch: ["Watch", "盯盘"], normal: ["Normal", "正常"], hold: ["Normal", "正常"] };
const LEV = { neutral: ["Neutral", "中性"], crowded_long: ["Crowded long", "多头拥挤"], short_bias: ["Short bias", "偏空"] };
const NARR = { quiet: ["Quiet", "安静"], surging: ["Surging", "暴增"] };
const THEME = {
  quantum: ["Quantum / cryptography", "量子 / 密码学"], insolvency: ["Insolvency", "破产"], regulation: ["Regulation", "监管"],
  etf_outflow: ["ETF outflows", "ETF 流出"], liquidation: ["Liquidations", "强平"], price_crash: ["Price crash", "价格崩跌"],
  macro_hawkish: ["Hawkish macro", "宏观偏鹰"], security_breach: ["Security breach", "安全事件"],
  stablecoin_depeg: ["Stablecoin depeg", "稳定币脱锚"],
};
const FLAG = { core_below_200d: ["Crypto core below its 200-day average", "加密核心在 200 日线下"] };
const ASSET = { global_equities: ["Global equities", "全球股票"], gold: ["Gold", "黄金"], crypto_core: ["Crypto core", "加密核心"] };
const STYLE = { alts_lead: ["Alts lead majors", "山寨领先大币"], majors_lead: ["Majors lead alts", "大币领先山寨"] };
const LEG_STATUS = {
  follows_desk: ["Follows the risk desk", "跟随风险台"], trend_rule: ["Trend rule", "趋势规则"],
  held_not_rebalanced: ["Held; mechanical rebalancing paused", "持有;机械再平衡暂停"],
  rebalanced_to_target: ["Rebalanced to target", "再平衡到目标"], residual: ["Residual", "余额"],
};
const MISSING = { liquidity: ["Liquidity", "流动性"], leverage: ["Leverage", "杠杆"], narrative: ["Narrative", "叙事"] };
const tr = (map, k, i) => (map[k] ? map[k][i] : k ?? "—");

// ── numbers ───────────────────────────────────────────────────────────────────────────────────────────
const pct = (x, d = 1) => (x == null ? "—" : `${(x * 100).toFixed(d)}%`);
const spct = (x, d = 1) => (x == null ? "—" : `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x * 100).toFixed(d)}%`);
const pp = (x) => (x == null ? "—" : `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x * 100).toFixed(1)} pp`);
const tone = (x) => (x == null ? T.t2 : x > 0 ? T.green : x < 0 ? T.red : T.t2);

// ── small pieces ──────────────────────────────────────────────────────────────────────────────────────
const card = { background: T.surface, border: `1px solid ${T.border}`, borderRadius: 10, padding: "20px 22px" };
const h2 = { fontFamily: F.brand, fontWeight: 700, fontSize: 15, letterSpacing: "0.02em", color: T.t1, margin: 0 };
const note = { fontFamily: F.body, fontSize: 12, color: T.t3, lineHeight: 1.55, margin: "6px 0 0" };
const mono = { fontFamily: F.mono };

function Chip({ children, color = T.t2 }) {
  return <span style={{ ...mono, fontSize: 10, letterSpacing: "0.06em", color, border: `1px solid ${T.borderMd}`,
    borderRadius: 999, padding: "2px 8px", whiteSpace: "nowrap" }}>{children}</span>;
}

function Skeleton({ h = 120 }) {
  return <div style={{ ...card, height: h, opacity: 0.55, animation: "tdPulse 1.6s ease-in-out infinite" }} />;
}

function Tile({ title, value, lines = [], dim = false }) {
  return (
    <div style={{ background: T.raised, border: `1px solid ${T.border}`, borderRadius: 8, padding: "14px 16px",
      opacity: dim ? 0.7 : 1 }}>
      <div style={{ fontFamily: F.body, fontSize: 11, color: T.t3, letterSpacing: "0.04em" }}>{title}</div>
      <div style={{ fontFamily: F.brand, fontWeight: 700, fontSize: 15, color: T.t1, marginTop: 6 }}>{value}</div>
      {lines.map((l, i) => <div key={i} style={{ fontFamily: F.body, fontSize: 12, color: T.t2, marginTop: 4 }}>{l}</div>)}
    </div>
  );
}

// ── sections ──────────────────────────────────────────────────────────────────────────────────────────
function Receipt({ d, s, i, lang }) {
  const desk = d.desk || {};
  const gov = (d.zero || {}).governing || {};
  return (
    <section style={card} aria-labelledby="td-receipt">
      <h2 id="td-receipt" style={h2}>{s.receipt}</h2>
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "baseline", gap: 18, marginTop: 14 }}>
        <div>
          <div style={{ fontFamily: F.body, fontSize: 12, color: T.t3 }}>{s.exposure}</div>
          <div style={{ ...mono, fontSize: 44, fontWeight: 500, color: T.t1, lineHeight: 1.1 }}>{pct(desk.crypto_exposure, 0)}</div>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <Chip color={T.t1}>{s.setBy}: {tr(SET_BY, desk.set_by, i)}</Chip>
          {gov.state && <Chip>{tr(ZERO_STATE, gov.state, i)}</Chip>}
        </div>
      </div>
      <p style={{ fontFamily: F.body, fontSize: 15, color: T.t2, lineHeight: 1.6, margin: "14px 0 0", maxWidth: 760 }}>
        {(desk.reason || {})[lang] || (desk.reason || {}).en}
      </p>
      <div style={{ display: "flex", flexWrap: "wrap", gap: "6px 22px", marginTop: 14, fontFamily: F.body, fontSize: 12, color: T.t3 }}>
        {gov.expires && <span>{s.inForce}: <span style={{ ...mono, color: T.t2 }}>{gov.effective} → {gov.expires}</span></span>}
        {gov.scope && gov.scope.length > 0 && <span>{s.scope}: <span style={{ ...mono, color: T.t2 }}>{gov.scope.join(", ")}</span></span>}
        {desk.cash_sleeve && <span>{s.idle}: <span style={{ color: T.t2 }}>{tr(SLEEVE, desk.cash_sleeve, i)}</span></span>}
        <span>{s.follows}: <span style={{ color: T.t2 }}>{desk.real_money_follows_desk ? s.yes : s.no}</span></span>
      </div>
    </section>
  );
}

function ZeroGrid({ z, s, i }) {
  const chk = z.checklist;
  const nar = z.narrative;
  const lev = z.leverage;
  const xa = z.cross_asset;
  const sty = z.crypto_style;
  const tiles = [];
  tiles.push(chk ? <Tile key="chk" title={s.checklist} value={tr(CHECK, chk.state, i)}
    lines={[`${s.since} ${chk.since ?? "—"}`,
      `${s.structure}: ${chk.weekly_structure_broken == null ? "—" : chk.weekly_structure_broken ? s.yes : s.no}`,
      `${s.stable}: ${spct(chk.stablecoin_supply_30d)}`, `${s.taker}: ${pct(chk.taker_buy_share_30d)}`]} />
    : <Tile key="chk" title={s.checklist} value={s.notReadable} dim />);
  tiles.push(nar ? <Tile key="nar" title={s.narrative} value={tr(NARR, nar.state, i)}
    lines={nar.surging && nar.surging.length ? nar.surging.map((t) => tr(THEME, t, i)) : [s.noSurge(nar.headlines)]} />
    : <Tile key="nar" title={s.narrative} value={s.notReadable} dim />);
  tiles.push(lev ? <Tile key="lev" title={s.leverage} value={tr(LEV, lev.state, i)}
    lines={[`${s.funding}: ${spct(lev.funding_7d_ann)}`, `${s.oi}: ${spct(lev.oi_change_30d)}`]} />
    : <Tile key="lev" title={s.leverage} value={s.notReadable} dim />);
  const flags = z.red_flags || [];
  tiles.push(<Tile key="red" title={s.redflags}
    value={flags.length === 0 ? s.noFlags : flags.length === 1 ? tr(FLAG, flags[0].flag, i) : s.nFlags(flags.length)}
    lines={flags.length === 1 ? (flags[0].dist_200d != null ? [`${s.dist200}: ${spct(flags[0].dist_200d)}`] : [])
      : flags.map((f) => `${tr(FLAG, f.flag, i)}${f.dist_200d != null ? ` (${spct(f.dist_200d)})` : ""}`)} />);
  if (xa) tiles.push(<Tile key="xa" title={s.cross} value={tr(ASSET, xa.leader, i)}
    lines={Object.entries(xa.ret_91d || {}).map(([k, v]) => `${tr(ASSET, k, i)}: ${spct(v)}`)} />);
  if (sty) tiles.push(<Tile key="sty" title={s.style} value={tr(STYLE, sty.state, i)}
    lines={[`${s.majors}: ${spct(sty.majors_91d)} · ${s.alts}: ${spct(sty.alts_91d)}`]} />);
  for (const m of z.missing || []) {
    if (m === "leverage" && lev) continue;
    tiles.push(<Tile key={`m-${m}`} title={tr(MISSING, m, i)} value={s.notReadable} dim />);
  }
  return (
    <section style={card} aria-labelledby="td-zero">
      <h2 id="td-zero" style={h2}>{s.zero}</h2>
      <p style={note}>{s.zeroNote}</p>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12, marginTop: 14 }}>
        {tiles}
      </div>
    </section>
  );
}

function Legs({ legs, other, tickets, s, i }) {
  const W = 900, rowH = 56, top = 8, x0 = 300, barW = W - x0 - 150;
  const H = top + legs.length * rowH + 4;
  const X = (v) => x0 + Math.max(0, Math.min(1, v || 0)) * barW;
  return (
    <section style={card} aria-labelledby="td-legs">
      <h2 id="td-legs" style={h2}>{s.legs}</h2>
      <p style={note}>{s.legsNote}</p>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={s.legs} style={{ width: "100%", marginTop: 12 }}>
        {legs.map((r, k) => {
          const y = top + k * rowH;
          return (
            <g key={r.leg}>
              <text x="0" y={y + 16} fill={T.t1} fontFamily={F.body} fontSize="13" fontWeight="600">{i ? r.label_zh : r.label}</text>
              <text x="0" y={y + 34} fill={T.t3} fontFamily={F.body} fontSize="11">{tr(LEG_STATUS, r.status, i)}</text>
              <rect x={x0} y={y + 6} width={Math.max(0, X(r.target) - x0)} height="12" rx="3" fill="none" stroke={T.borderHi} />
              <rect x={x0} y={y + 24} width={Math.max(0, X(r.actual) - x0)} height="12" rx="3" fill={T.indigo} fillOpacity="0.75" />
              <text x={X(r.target) + 8} y={y + 16} fill={T.t3} fontFamily={F.mono} fontSize="11">{s.target} {pct(r.target)}</text>
              <text x={X(r.actual) + 8} y={y + 34} fill={T.t1} fontFamily={F.mono} fontSize="11">{s.actual} {r.actual == null ? s.notReadable : pct(r.actual)}</text>
              {r.in_market_target != null &&
                <text x={x0} y={y + 50} fill={T.t3} fontFamily={F.mono} fontSize="10.5">{s.inMarket}: {pct(r.in_market_target)}</text>}
            </g>
          );
        })}
      </svg>
      {other && other.length > 0 &&
        <p style={note}>{s.other}: {other.map((o) => `${o.what} ${pct(o.actual)}`).join(" · ")}</p>}
      {tickets && tickets.gross_cap != null && <p style={note}>{s.tickets(pct(tickets.gross_cap, 0))}</p>}
    </section>
  );
}

function Bridge({ bridge, s, i }) {
  const order = (bridge.order || Object.keys(bridge.windows)).filter((k) => bridge.windows[k]);
  const [win, setWin] = useState(order[0]);
  const w = bridge.windows[win] || bridge.windows[order[0]];
  const ll = bridge.level_labels || {};
  if (!w) return null;
  const lv = w.levels || {};
  const bars = [{ key: "benchmark", lo: 0, hi: lv.benchmark, kind: "level" }];
  let cur = lv.benchmark;
  for (const st of w.steps || []) {
    if (cur == null || st.value == null) { cur = null; continue; }
    bars.push({ key: st.step, lo: cur, hi: cur + st.value, kind: "step", v: st.value,
      label: (i ? st.short_zh : st.short) || (i ? st.label_zh : st.label) });
    cur += st.value;
  }
  bars.push({ key: "real", lo: 0, hi: lv.real, kind: "level" });
  const vals = bars.flatMap((b) => [b.lo, b.hi]).filter((v) => v != null);
  const lo = Math.min(0, ...vals), hi = Math.max(0, ...vals);
  // padB holds two rows under the lowest bar: its value label, then the category name (the two collided on 12-07).
  const W = 900, H = 320, padT = 26, padB = 78, x0 = 8, colW = (W - x0 * 2) / bars.length;
  const Y = (v) => padT + (hi - v) / ((hi - lo) || 1) * (H - padT - padB);
  const name = (b) => (b.kind === "level"
    ? (ll[b.key] || {})[i ? "short_zh" : "short"] || (ll[b.key] || {})[i ? "zh" : "en"] || b.key : b.label);
  return (
    <section style={card} aria-labelledby="td-bridge">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", flexWrap: "wrap", gap: 10 }}>
        <h2 id="td-bridge" style={h2}>{s.bridge}</h2>
        <div role="tablist" style={{ display: "flex", gap: 6 }}>
          {order.map((k) => (
            <button key={k} role="tab" aria-selected={k === win} onClick={() => setWin(k)}
              style={{ ...mono, fontSize: 11, cursor: "pointer", borderRadius: 6, padding: "4px 10px",
                background: k === win ? T.raised : "transparent", color: k === win ? T.t1 : T.t3,
                border: `1px solid ${k === win ? T.borderHi : T.border}` }}>{s.windows[k] || k}</button>
          ))}
        </div>
      </div>
      <p style={note}>{s.bridgeNote} <span style={mono}>{w.from} → {w.to}</span></p>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={s.bridge} style={{ width: "100%", marginTop: 10 }}>
        <line x1={x0} x2={W - x0} y1={Y(0)} y2={Y(0)} stroke={T.borderMd} />
        {bars.map((b, k) => {
          if (b.hi == null) return null;
          const x = x0 + k * colW + colW * 0.2, bw = colW * 0.6;
          const yTop = Y(Math.max(b.lo, b.hi)), yBot = Y(Math.min(b.lo, b.hi));
          const fill = b.kind === "level" ? T.indigo : b.v >= 0 ? T.green : T.red;
          const val = b.kind === "level" ? spct(b.hi) : pp(b.v);
          const words = (name(b) || "").split(" ");
          const lines = [];
          for (const wd of words) {
            const last = lines[lines.length - 1];
            if (last && (last + " " + wd).length <= 18) lines[lines.length - 1] = last + " " + wd; else lines.push(wd);
          }
          return (
            <g key={b.key}>
              <rect x={x} y={yTop} width={bw} height={Math.max(1.5, yBot - yTop)} rx="3" fill={fill}
                fillOpacity={b.kind === "level" ? 0.8 : 0.7} />
              {k > 0 && bars[k - 1].hi != null &&
                <line x1={x - colW * 0.4} x2={x} y1={Y(b.kind === "level" ? bars[k - 1].hi : b.lo)}
                  y2={Y(b.kind === "level" ? bars[k - 1].hi : b.lo)} stroke={T.t4} strokeDasharray="3 3" />}
              <text x={x + bw / 2} y={b.hi >= b.lo ? yTop - 6 : yBot + 14} textAnchor="middle" fill={b.kind === "level" ? T.t1 : tone(b.v)}
                fontFamily={F.mono} fontSize="12">{val}</text>
              {lines.slice(0, 3).map((ln, j) => (
                <text key={j} x={x + bw / 2} y={H - padB + 46 + j * 14} textAnchor="middle" fill={T.t3} fontFamily={F.body}
                  fontSize="10.5">{ln}</text>
              ))}
            </g>
          );
        })}
      </svg>
      <dl style={{ display: "grid", gridTemplateColumns: "max-content 1fr", gap: "4px 14px", margin: "8px 0 0",
        fontFamily: F.body, fontSize: 12 }}>
        {[["benchmark", (ll.benchmark || {})[i ? "zh" : "en"]], ...(w.steps || []).map((st) => [st.step, i ? st.label_zh : st.label]),
          ["real", (ll.real || {})[i ? "zh" : "en"]]].map(([k, long]) => {
          const st = (w.steps || []).find((x) => x.step === k);
          const short = st ? (i ? st.short_zh : st.short) : (ll[k] || {})[i ? "short_zh" : "short"];
          return [<dt key={`t-${k}`} style={{ color: T.t2, ...mono, fontSize: 11 }}>{short}</dt>,
            <dd key={`d-${k}`} style={{ margin: 0, color: T.t3 }}>{long}</dd>];
        })}
      </dl>
      {w.real_scope === "includes_unverified_account_stretch" && (
        <p style={{ ...note, color: T.gold }}>{s.bridgeCaveat}</p>
      )}
      <p style={note}>{s.deskVsCore}: <span style={{ ...mono, color: tone(w.desk_vs_core) }}>{pp(w.desk_vs_core)}</span></p>
    </section>
  );
}

function AccountCurve({ c, s }) {
  const pts = c.points || [];
  if (pts.length < 2) return null;
  // Two stretches drawn apart: the whole account's marks (unverified, dashed) and the system sub-ledger (solid).
  const W = 900, x0 = 52, x1 = W - 12, top = 22, bot = 200, H = 222;
  const rets = pts.map((p) => p.index - 1);
  const lo = Math.min(0, ...rets), hi = Math.max(0, ...rets);
  const X = (k) => x0 + (k / (pts.length - 1)) * (x1 - x0);
  const Y = (r) => top + (hi - r) / ((hi - lo) || 1) * (bot - top);
  const seg = (keep) => pts.map((p, k) => [p, k]).filter(([p, k]) => keep(p, k))
    .map(([p, k], j) => `${j ? "L" : "M"}${X(k).toFixed(1)} ${Y(p.index - 1).toFixed(1)}`).join(" ");
  const kSplit = pts.findIndex((p) => p.scope === "system");
  // the dashed stretch runs up to and including the last account point; the solid one starts there (the sub-ledger's base)
  const dashed = seg((p, k) => kSplit < 0 || k <= kSplit - 1);
  const solid = kSplit > 0 ? seg((p, k) => k >= kSplit - 1) : kSplit === 0 ? seg(() => true) : "";
  const sys = c.system;
  const stat = (label, v, col) => (
    <div><div style={{ fontFamily: F.body, fontSize: 11, color: T.t3 }}>{label}</div>
      <div style={{ ...mono, fontSize: 16, color: col || T.t1 }}>{v}</div></div>);
  return (
    <section style={card} aria-labelledby="td-curve">
      <h2 id="td-curve" style={h2}>{s.curve}</h2>
      <p style={note}>{s.curveNote} <span style={mono}>{c.from} → {c.to}</span></p>
      <div style={{ display: "flex", gap: 28, flexWrap: "wrap", marginTop: 12 }}>
        {sys && stat(s.cSys(sys.from), spct(sys.total), tone(sys.total))}
        {sys && stat(s.cNow, spct(sys.dd_now), sys.dd_now < 0 ? T.red : T.t1)}
        {sys && stat(s.cMax, spct(sys.max_dd), sys.max_dd < 0 ? T.red : T.t1)}
        {sys && stat(s.cUw, sys.uw_days ?? "—")}
        {stat(s.cWhole(c.from), spct(c.whole_account_total), T.t3)}
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={s.curve} style={{ width: "100%", marginTop: 10 }}>
        <line x1={x0} x2={x1} y1={Y(0)} y2={Y(0)} stroke={T.borderMd} />
        <text x={x0 - 6} y={Y(hi) + 4} textAnchor="end" fill={T.t3} fontFamily={F.mono} fontSize="10">{spct(hi, 0)}</text>
        <text x={x0 - 6} y={Y(lo) + 4} textAnchor="end" fill={T.t3} fontFamily={F.mono} fontSize="10">{spct(lo, 0)}</text>
        {dashed && <path d={dashed} fill="none" stroke={T.t3} strokeWidth="1.4" strokeDasharray="5 4" />}
        {solid && <path d={solid} fill="none" stroke={T.lavender} strokeWidth="2" />}
        {kSplit > 0 && (
          <g>
            <line x1={X(kSplit - 1)} x2={X(kSplit - 1)} y1={top - 8} y2={bot} stroke={T.borderHi} strokeDasharray="2 3" />
            <text x={X(kSplit - 1) - 6} y={top - 10} textAnchor="end" fill={T.t2} fontFamily={F.body} fontSize="11">{s.splitMark} →</text>
          </g>
        )}
        <text x={x0} y={H - 2} fill={T.t3} fontFamily={F.mono} fontSize="10">{pts[0].d}</text>
        <text x={x1} y={H - 2} textAnchor="end" fill={T.t3} fontFamily={F.mono} fontSize="10">{pts[pts.length - 1].d}</text>
      </svg>
    </section>
  );
}

function StopBar({ dd, stop }) {
  if (dd == null || stop == null || stop <= 0) return <span style={{ ...mono, color: T.t3 }}>{dd == null ? "—" : spct(dd)}</span>;
  const f = Math.max(0, Math.min(1, Math.abs(dd) / stop));
  const c = f >= 1 ? T.red : f >= 0.75 ? T.gold : T.indigo;
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
      <svg width="64" height="8" aria-hidden="true">
        <rect x="0" y="0" width="64" height="8" rx="2" fill="none" stroke={T.borderMd} />
        <rect x="0" y="0" width={64 * f} height="8" rx="2" fill={c} fillOpacity="0.8" />
      </svg>
      <span style={{ ...mono, fontSize: 11, color: T.t2 }}>{spct(dd)} / −{(stop * 100).toFixed(1)}%</span>
    </span>
  );
}

function Pods({ pods, s, i }) {
  const th = { fontFamily: F.body, fontSize: 11, color: T.t3, fontWeight: 500, textAlign: "left", padding: "8px 10px",
    borderBottom: `1px solid ${T.border}`, whiteSpace: "nowrap" };
  const td = { fontFamily: F.body, fontSize: 12, color: T.t2, padding: "8px 10px", borderBottom: `1px solid ${T.border}`,
    verticalAlign: "top" };
  let last = null;
  return (
    <section style={card} aria-labelledby="td-pods">
      <h2 id="td-pods" style={h2}>{s.pods}</h2>
      <p style={note}>{s.podsNote}</p>
      <div style={{ overflowX: "auto", marginTop: 12 }}>
        <table style={{ width: "100%", borderCollapse: "collapse", minWidth: 760 }}>
          <thead><tr>
            {[s.colBook, s.colRole, s.colRuler, s.colBudget, s.colDesk, s.colStop, s.colUw, s.colN].map((h) => <th key={h} style={th}>{h}</th>)}
          </tr></thead>
          <tbody>
            {pods.flatMap((p) => {
              const out = [];
              if (p.layer !== last) {
                last = p.layer;
                out.push(<tr key={`l-${p.layer}`}><td colSpan={8} style={{ ...td, color: T.t1, fontFamily: F.brand, fontWeight: 700,
                  fontSize: 12, paddingTop: 14 }}>{tr(LAYER, p.layer, i)}</td></tr>);
              }
              out.push(
                <tr key={p.key}>
                  <td style={{ ...td, color: T.t1 }}>{p.name}</td>
                  <td style={td}>{tr(ROLE, p.role, i)}</td>
                  <td style={td}>{tr(RULER, p.ruler, i)}</td>
                  <td style={{ ...td, ...mono }}>{p.budget == null ? "—" : pct(p.budget, 0)}</td>
                  <td style={{ ...td, ...mono, color: p.desk_weight ? T.t1 : T.t3 }}>{p.desk_weight == null ? "—" : pct(p.desk_weight, 0)}</td>
                  <td style={td}>{p.role === "zero" || p.role === "core" || p.role === "control"
                    ? <span style={{ ...mono, color: T.t3 }}>{p.dd == null ? "—" : spct(p.dd)}</span>
                    : <StopBar dd={p.dd} stop={p.max_dd_stop} />}
                    {p.stop_state && p.stop_state !== "n/a" && p.stop_state !== "ok" &&
                      <div style={{ fontSize: 11, color: p.stop_state === "breached" ? T.red : T.gold }}>{tr(STOP, p.stop_state, i)}</div>}
                  </td>
                  <td style={{ ...td, ...mono }}>{p.uw_days ?? "—"}</td>
                  <td style={{ ...td, ...mono }}>{p.forward_days ?? "—"}</td>
                </tr>);
              return out;
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

// Sections are exported so each can be rendered on its own (a static render check); the page is the default export.
export { Receipt, ZeroGrid, Legs, Bridge, Pods, AccountCurve, L };

// ── page ──────────────────────────────────────────────────────────────────────────────────────────────
function initialLang() {
  try {
    const q = new URLSearchParams(window.location.search).get("lang");
    if (q === "zh" || q === "en") return q;
    return (navigator.language || "").toLowerCase().startsWith("zh") ? "zh" : "en";
  } catch { return "en"; }
}

function initialDay() {
  try {
    const q = new URLSearchParams(window.location.search).get("d");
    return q && /^\d{4}-\d{2}-\d{2}$/.test(q) ? q : "";
  } catch { return ""; }
}

function setParam(k, v) {
  try {
    const u = new URL(window.location.href);
    if (v) u.searchParams.set(k, v); else u.searchParams.delete(k);
    window.history.replaceState(null, "", u.toString());
  } catch { /* the controls still work without the URL */ }
}

export default function TodayPage() {
  const [lang, setLang] = useState(initialLang);
  const [day, setDay] = useState(initialDay);
  const [state, setState] = useState({ status: "loading", data: null });
  const s = L[lang];
  const i = lang === "zh" ? 1 : 0;

  const load = useMemo(() => async (d) => {
    setState({ status: "loading", data: null });
    try {
      const r = await fetch(`/api/v1/today${d ? `?d=${d}` : ""}`, { headers: { Accept: "application/json" } });
      const j = await r.json();
      if (r.ok && j.status === "unavailable" && d) { setState({ status: "norecord", data: j }); return; }
      if (!r.ok || j.status !== "ok") throw new Error(j.why || `HTTP ${r.status}`);
      setState({ status: "ok", data: j });
    } catch (e) {
      setState({ status: "error", data: null, why: String(e && e.message ? e.message : e) });
    }
  }, []);
  useEffect(() => { load(day); }, [load, day]);

  const switchLang = (l) => {
    setLang(l);
    setParam("lang", l);
    document.documentElement.lang = l === "zh" ? "zh-Hans" : "en";
  };
  const switchDay = (d) => { setDay(d); setParam("d", d); };

  const d = state.data;
  return (
    <div style={{ minHeight: "100vh", background: T.void, color: T.t1 }}>
      <style>{"@keyframes tdPulse{0%,100%{opacity:.45}50%{opacity:.75}}"}</style>
      <SiteNav activePage="today" />
      <main style={{ maxWidth: 1080, margin: "0 auto", padding: "88px 20px 64px", display: "grid", gap: 16 }}>
        <header style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-end", gap: 12, flexWrap: "wrap" }}>
          <div>
            <h1 style={{ fontFamily: F.brand, fontWeight: 800, fontSize: 30, margin: 0, letterSpacing: "0.01em" }}>{s.title}</h1>
            <p style={{ ...note, fontSize: 13 }}>{state.status === "ok" ? s.sub(d.plan_for, d.d) : state.status === "loading" ? s.loading : ""}</p>
          </div>
          <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
            {d && d.history && d.history.first && (
              <label style={{ display: "flex", gap: 6, alignItems: "center", fontFamily: F.body, fontSize: 11, color: T.t3 }}>
                {s.day}
                <input type="date" value={day || d.d || ""} min={d.history.first} max={d.history.latest || undefined}
                  onChange={(e) => switchDay(e.target.value && e.target.value !== d.history.latest ? e.target.value : "")}
                  style={{ ...mono, fontSize: 11, background: T.raised, color: T.t1, border: `1px solid ${T.border}`,
                    borderRadius: 6, padding: "4px 8px", colorScheme: "dark" }} />
              </label>
            )}
            {day && (
              <button onClick={() => switchDay("")} style={{ ...mono, fontSize: 11, cursor: "pointer", borderRadius: 6,
                padding: "5px 10px", background: "transparent", color: T.t2, border: `1px solid ${T.border}` }}>{s.latest}</button>
            )}
            <div role="group" aria-label="Language" style={{ display: "flex", gap: 6 }}>
              {[["en", "EN"], ["zh", "中文"]].map(([k, lab]) => (
                <button key={k} onClick={() => switchLang(k)} aria-pressed={lang === k}
                  style={{ ...mono, fontSize: 11, cursor: "pointer", borderRadius: 6, padding: "5px 10px",
                    background: lang === k ? T.raised : "transparent", color: lang === k ? T.t1 : T.t3,
                    border: `1px solid ${lang === k ? T.borderHi : T.border}` }}>{lab}</button>
              ))}
            </div>
          </div>
        </header>

        {state.status === "ok" && d.is_latest === false && (
          <div role="status" style={{ ...card, padding: "12px 16px", borderColor: T.gold, background: T.goldDim,
            fontFamily: F.body, fontSize: 13, color: T.t1 }}>{s.viewing(d.d)}</div>
        )}

        {state.status === "norecord" && (
          <section style={card}>
            <p style={{ fontFamily: F.body, fontSize: 14, color: T.t2, margin: 0 }}>{s.noRecord(day)}</p>
            <button onClick={() => switchDay("")} style={{ ...mono, fontSize: 12, marginTop: 12, cursor: "pointer", borderRadius: 6,
              padding: "6px 12px", background: T.raised, color: T.t1, border: `1px solid ${T.borderHi}` }}>{s.latest}</button>
          </section>
        )}

        {state.status === "loading" && (<><Skeleton h={190} /><Skeleton h={260} /><Skeleton h={240} /></>)}

        {state.status === "error" && (
          <section style={card}>
            <p style={{ fontFamily: F.body, fontSize: 14, color: T.t2, margin: 0 }}>{s.error}</p>
            <button onClick={load} style={{ ...mono, fontSize: 12, marginTop: 12, cursor: "pointer", borderRadius: 6,
              padding: "6px 12px", background: T.raised, color: T.t1, border: `1px solid ${T.borderHi}` }}>{s.retry}</button>
          </section>
        )}

        {d && state.status === "ok" && (
          <>
            <Receipt d={d} s={s} i={i} lang={lang} />
            {d.zero && <ZeroGrid z={d.zero} s={s} i={i} />}
            {d.legs && d.legs.length > 0 && <Legs legs={d.legs} other={d.legs_other} tickets={d.tickets} s={s} i={i} />}
            {d.account_curve && <AccountCurve c={d.account_curve} s={s} />}
            {d.bridge && <Bridge bridge={d.bridge} s={s} i={i} />}
            {d.pods && d.pods.length > 0 && <Pods pods={d.pods} s={s} i={i} />}
            <footer style={{ ...card, background: "transparent" }}>
              <div style={{ fontFamily: F.body, fontSize: 12, color: T.t3 }}>
                {s.asOf}: {s.decision} <span style={mono}>{d.as_of?.decision ?? "—"}</span> · {s.desk}{" "}
                <span style={mono}>{d.as_of?.desk ?? "—"}</span> · {s.account} <span style={mono}>{d.as_of?.account ?? "—"}</span>
              </div>
              <details style={{ marginTop: 10 }}>
                <summary style={{ fontFamily: F.body, fontSize: 12, color: T.t2, cursor: "pointer" }}>{s.howTo}</summary>
                {Object.entries(d.how_to_read || {}).map(([k, v]) => (
                  <p key={k} style={note}><span style={{ ...mono, color: T.t2 }}>{k}</span> — {v}</p>
                ))}
              </details>
              <p style={note}>{d.compliance}</p>
              <p style={{ ...note, display: "flex", gap: 16, flexWrap: "wrap" }}>
                <a href="/app.html#trackrecord" style={{ color: T.lavender || T.t2 }}>{s.proof}</a>
                <a href="/api/v1/today" style={{ color: T.lavender || T.t2 }}>{s.agents}</a>
              </p>
            </footer>
          </>
        )}
      </main>
    </div>
  );
}
