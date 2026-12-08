/**
 * Layer zero (/zero) — 2026-12-08.
 *
 * The first link of the decision chain: the cycle judgment that sits over every other layer, and the case file it is
 * read from. Three public sources, nothing recomputed here: GET /api/v1/today (the call in force and the desk's
 * exposure, already phrased from state codes), GET /api/v1/layer0 (the readings), GET /api/v1/state/shifts (how fast
 * the high-dimensional field is moving - ledger S-974). Every number carries its date; an unreadable part says so.
 * It describes what our own system reads and what our own account did, never what a reader should do.
 */
import { useEffect, useState } from "react";
import SiteNav from "./SiteNav";
import { T, FONTS as F } from "../tokens";
import { ZeroGrid, L as TL } from "./TodayPage";

const W = {
  en: {
    title: "Layer zero",
    sub: "The cycle judgment that sits over every other layer, and the readings it is made on. Descriptive and point-in-time; the judgment is human.",
    loading: "Reading the case file…",
    error: "The case file could not be read just now, so nothing is shown in its place.",
    retry: "Try again",
    call: "The call in force",
    callNote: "A signed manager call, or the system checklist when no call is in force. It decides how much of the crypto core the risk desk holds.",
    state: "Stance", setBy: "Set by", window: "In force", exposure: "Crypto exposure set by the desk",
    field: "How fast the field is moving",
    fieldNote: "Each of 53 readings' 5-day change measured against its own history and combined into one speed; the lines show where that speed sits in its own past (0.95 and up = jolting, 0.80 and up = moving) - thick lines are 7-day averages, the faint line is the daily whole-field reading. Cause dimensions (flows, stablecoins, positioning, venues, macro uncertainty) and reflection dimensions (prices, volatility, styles) are drawn apart. A seismograph, not a forecast.",
    all: "Whole field", cause: "Causes", reflect: "Reflections",
    movedMost: "Moved most over 5 days",
    events: "Changes in the last 30 days",
    noEvents: "No state changes or line crossings in the last 30 days.",
    readings: "The readings",
    liquidity: "Liquidity",
    stable: "Stablecoin supply, 30 days", taker: "Taker demand share, 30 days", usdLiq: "USD net liquidity, 91 days",
    inflow: "Inflow", outflow: "Outflow",
    asOf: "As of",
    howTo: "How to read this page",
    notReadable: "Not readable today",
    cause_k: "cause", reflection_k: "reflection",
    links: "Today's decision receipt",
  },
  zh: {
    title: "⓪ 周期判断",
    sub: "压在所有层之上的周期判断,以及它依据的读数。只描述、按时点;判断是人的。",
    loading: "正在读 ⓪ 案卷…",
    error: "暂时读不到 ⓪ 案卷,这里不放任何替代内容。",
    retry: "重试",
    call: "生效的判断",
    callNote: "管理人签名的判断;没有生效的判断时由系统清单代替。它决定风险台持有多少加密核心。",
    state: "立场", setBy: "由谁定", window: "生效", exposure: "风险台给的加密敞口",
    field: "场移动得多快",
    fieldNote: "53 个读数各自的 5 天变化对自己历史的尺度、合成一个速度;线是这个速度在自己过去里的分位(0.95 以上 = 剧烈,0.80 以上 = 在动)—— 粗线是 7 天平均,细线是每天的整场读数。因子维(资金流、稳定币、持仓结构、场所、宏观不确定性)与反射维(价格、波动、风格)分开画。地震仪,不是预报。",
    all: "整个场", cause: "因子维", reflect: "反射维",
    movedMost: "5 天里动得最多",
    events: "近 30 天的变化",
    noEvents: "近 30 天没有换档,也没有过线。",
    readings: "读数",
    liquidity: "流动性",
    stable: "稳定币供应,30 天", taker: "主动买盘占比,30 天", usdLiq: "美元净流动性,91 天",
    inflow: "流入", outflow: "流出",
    asOf: "截至",
    howTo: "怎么读这一页",
    notReadable: "今天读不到",
    cause_k: "因", reflection_k: "反射",
    links: "今天的决策回执",
  },
};

const STATE = { calm: ["Calm", "平静"], moving: ["Moving", "在动"], jolt: ["Jolting", "剧烈"] };
const STANCE = { on: ["In the market", "在场"], off: ["No new risk", "不加新风险"], flat: ["Out of the market", "空仓"],
  short: ["Out of the market (bearish stance)", "空仓(偏空)"] };
const SET_BY = { manager_call: ["Manager's call", "管理人判断"], system_checklist: ["System checklist (default)", "系统清单(默认)"],
  none: ["Default rules", "默认规则"] };
const tr = (m, k, i) => (m[k] ? m[k][i] : k ?? "—");
const pct = (x, d = 0) => (x == null ? "—" : `${(x * 100).toFixed(d)}%`);
const spct = (x, d = 1) => (x == null ? "—" : `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x * 100).toFixed(d)}%`);
const pc = (x) => (x == null ? "—" : String(Math.round(x * 100)));
const card = { background: T.surface, border: `1px solid ${T.border}`, borderRadius: 10, padding: "20px 22px" };
const h2 = { fontFamily: F.brand, fontWeight: 700, fontSize: 15, letterSpacing: "0.02em", color: T.t1, margin: 0 };
const note = { fontFamily: F.body, fontSize: 12, color: T.t3, lineHeight: 1.55, margin: "6px 0 0" };
const mono = { fontFamily: F.mono };
const COLORS = { all: T.t1, cause: T.gold, reflect: T.indigo };

function Chip({ children, color = T.t2 }) {
  return <span style={{ ...mono, fontSize: 10, letterSpacing: "0.06em", color, border: `1px solid ${T.borderMd}`,
    borderRadius: 999, padding: "2px 8px", whiteSpace: "nowrap" }}>{children}</span>;
}

function Skeleton({ h = 120 }) {
  return <div style={{ ...card, height: h, opacity: 0.55, animation: "zpPulse 1.6s ease-in-out infinite" }} />;
}

function Call({ today, w, i }) {
  const gov = ((today || {}).zero || {}).governing || {};
  const desk = (today || {}).desk || {};
  return (
    <section style={card} aria-labelledby="zp-call">
      <h2 id="zp-call" style={h2}>{w.call}</h2>
      <p style={note}>{w.callNote}</p>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 28, marginTop: 14, alignItems: "baseline" }}>
        <div>
          <div style={{ fontFamily: F.body, fontSize: 12, color: T.t3 }}>{w.state}</div>
          <div style={{ fontFamily: F.brand, fontWeight: 700, fontSize: 22, color: T.t1, marginTop: 4 }}>{tr(STANCE, gov.state, i)}</div>
        </div>
        <div>
          <div style={{ fontFamily: F.body, fontSize: 12, color: T.t3 }}>{w.exposure}</div>
          <div style={{ ...mono, fontSize: 22, color: T.t1, marginTop: 4 }}>{pct(desk.crypto_exposure)}</div>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <Chip color={T.t1}>{w.setBy}: {tr(SET_BY, gov.set_by, i)}</Chip>
          {gov.expires && <Chip>{w.window}: {gov.effective} → {gov.expires}</Chip>}
        </div>
      </div>
      {desk.reason && <p style={{ fontFamily: F.body, fontSize: 14, color: T.t2, lineHeight: 1.6, margin: "14px 0 0", maxWidth: 780 }}>
        {i ? desk.reason.zh : desk.reason.en}</p>}
    </section>
  );
}

function FieldChart({ rows, w }) {
  const Wd = 900, H = 230, padL = 36, padR = 12, padT = 12, padB = 26;
  const pts = rows.filter((r) => r.p5 != null);
  if (pts.length < 2) return <p style={note}>{w.notReadable}</p>;
  const x = (k) => padL + (k / (pts.length - 1)) * (Wd - padL - padR);
  const y = (v) => padT + (1 - v) * (H - padT - padB);
  const line = (key) => pts.map((r, k) => (r[key] == null ? null : `${x(k).toFixed(1)},${y(r[key]).toFixed(1)}`))
    .filter(Boolean).join(" ");
  // 日读数跳得厉害(5 天窗口里一个键的跳变就能把分位推上去):细线 = 当天,粗线 = 7 天平均,读趋势看粗线
  const smooth = (key) => pts.map((r, k) => {
    const win = pts.slice(Math.max(0, k - 6), k + 1).map((q) => q[key]).filter((v) => v != null);
    return win.length ? `${x(k).toFixed(1)},${y(win.reduce((a2, b2) => a2 + b2, 0) / win.length).toFixed(1)}` : null;
  }).filter(Boolean).join(" ");
  const ticks = [0, Math.floor((pts.length - 1) / 2), pts.length - 1];
  return (
    <svg viewBox={`0 0 ${Wd} ${H}`} role="img" aria-label={w.field} style={{ width: "100%", marginTop: 12 }}>
      <rect x={padL} y={y(1)} width={Wd - padL - padR} height={y(0.95) - y(1)} fill={T.red} fillOpacity="0.10" />
      <rect x={padL} y={y(0.95)} width={Wd - padL - padR} height={y(0.8) - y(0.95)} fill={T.gold} fillOpacity="0.08" />
      {[0, 0.5, 0.8, 0.95, 1].map((v) => (
        <g key={v}>
          <line x1={padL} x2={Wd - padR} y1={y(v)} y2={y(v)} stroke={T.border} />
          <text x={padL - 6} y={y(v) + 4} fill={T.t3} fontFamily={F.mono} fontSize="10" textAnchor="end">{v}</text>
        </g>
      ))}
      <polyline points={line("p5")} fill="none" stroke={COLORS.all} strokeWidth="1" strokeOpacity="0.22" />
      <polyline points={smooth("pr5")} fill="none" stroke={COLORS.reflect} strokeWidth="1.6" strokeOpacity="0.9" />
      <polyline points={smooth("pc5")} fill="none" stroke={COLORS.cause} strokeWidth="1.6" strokeOpacity="0.9" />
      <polyline points={smooth("p5")} fill="none" stroke={COLORS.all} strokeWidth="2.4" />
      {ticks.map((k) => (
        <text key={k} x={x(k)} y={H - 8} fill={T.t3} fontFamily={F.mono} fontSize="10"
          textAnchor={k === 0 ? "start" : k === pts.length - 1 ? "end" : "middle"}>{pts[k].d}</text>
      ))}
    </svg>
  );
}

function Field({ shifts, mv, w, i }) {
  const rows = (shifts || {}).rows || [];
  const last = rows[rows.length - 1] || {};
  const since = rows.length ? rows[Math.max(0, rows.length - 30)].d : null;
  const events = rows.filter((r) => since && r.d >= since).flatMap((r) => (r.events || []).map((e) => ({ ...e, d: r.d }))).reverse();
  return (
    <section style={card} aria-labelledby="zp-field">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 12, flexWrap: "wrap" }}>
        <h2 id="zp-field" style={h2}>{w.field}</h2>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <Chip color={last.state === "jolt" ? T.red : last.state === "moving" ? T.gold : T.t2}>{tr(STATE, last.state, i)}</Chip>
          {[["all", "p5"], ["cause", "pc5"], ["reflect", "pr5"]].map(([k, f]) => (
            <span key={k} style={{ ...mono, fontSize: 11, color: COLORS[k] }}>{w[k]} {pc(last[f])}</span>
          ))}
          {last.d && <span style={{ ...mono, fontSize: 11, color: T.t3 }}>{w.asOf} {last.d}</span>}
        </div>
      </div>
      <p style={note}>{w.fieldNote}</p>
      <FieldChart rows={rows} w={w} />
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 16, marginTop: 14 }}>
        <div>
          <div style={{ fontFamily: F.body, fontSize: 12, color: T.t3, marginBottom: 6 }}>{w.movedMost}</div>
          {((mv || {}).movers || last.movers || []).slice(0, 5).map((m) => (
            <div key={m.key || m.en} style={{ display: "flex", justifyContent: "space-between", gap: 12, fontFamily: F.body,
              fontSize: 12.5, color: T.t2, padding: "4px 0", borderBottom: `1px solid ${T.border}` }}>
              <span>{i ? m.zh : m.en} <span style={{ ...mono, fontSize: 10, color: m.kind === "cause" ? COLORS.cause : COLORS.reflect }}>
                {m.kind === "cause" ? w.cause_k : w.reflection_k}</span></span>
              <span style={{ ...mono, color: T.t1 }}>{m.z > 0 ? "+" : "−"}{Math.abs(m.z || 0).toFixed(1)}z</span>
            </div>
          ))}
        </div>
        <div>
          <div style={{ fontFamily: F.body, fontSize: 12, color: T.t3, marginBottom: 6 }}>{w.events}</div>
          {events.length === 0 ? <p style={{ ...note, marginTop: 0 }}>{w.noEvents}</p> : events.slice(0, 10).map((e, k) => (
            <div key={k} style={{ display: "flex", gap: 10, fontFamily: F.body, fontSize: 12.5, color: T.t2, padding: "4px 0",
              borderBottom: `1px solid ${T.border}` }}>
              <span style={{ ...mono, fontSize: 11, color: T.t3, whiteSpace: "nowrap" }}>{e.d}</span>
              <span>{i ? e.zh : e.en}</span>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

function Liquidity({ liq, w }) {
  if (!liq || !liq.state) return null;
  return (
    <section style={card} aria-labelledby="zp-liq">
      <h2 id="zp-liq" style={h2}>{w.liquidity} · {liq.state === "inflow" ? w.inflow : liq.state === "outflow" ? w.outflow : liq.state}</h2>
      <div style={{ display: "flex", gap: 28, flexWrap: "wrap", marginTop: 12 }}>
        {[[w.stable, spct(liq.stable_supply_30d)], [w.taker, pct(liq.taker_buy_share_30d, 1)], [w.usdLiq, spct(liq.usd_net_liquidity_91d, 2)]]
          .map(([k, v]) => (
            <div key={k}>
              <div style={{ fontFamily: F.body, fontSize: 12, color: T.t3 }}>{k}</div>
              <div style={{ ...mono, fontSize: 18, color: T.t1, marginTop: 4 }}>{v}</div>
            </div>
          ))}
      </div>
      <p style={note}>{w.asOf} <span style={mono}>{liq.d}</span></p>
    </section>
  );
}

// Pieces are exported so each can be rendered on its own (a static render check); the page is the default export.
export { Call, Field, FieldChart, Liquidity, W };

function initialLang() {
  try {
    const q = new URLSearchParams(window.location.search).get("lang");
    if (q === "zh" || q === "en") return q;
    return (navigator.language || "").toLowerCase().startsWith("zh") ? "zh" : "en";
  } catch { return "en"; }
}

async function getJson(url) {
  const r = await fetch(url, { headers: { Accept: "application/json" } });
  const j = await r.json();
  if (!r.ok) throw new Error(j.why || `HTTP ${r.status}`);
  return j;
}

export default function ZeroPage() {
  const [lang, setLang] = useState(initialLang);
  const [st, setSt] = useState({ status: "loading" });
  const w = W[lang];
  const i = lang === "zh" ? 1 : 0;

  const load = async () => {
    setSt({ status: "loading" });
    const [today, layer0, shifts] = await Promise.all([
      getJson("/api/v1/today").catch(() => null),
      getJson("/api/v1/layer0").catch(() => null),
      getJson("/api/v1/state/shifts?days=180").catch(() => null),
    ]);
    if (!today && !layer0 && !shifts) { setSt({ status: "error" }); return; }
    setSt({ status: "ok", today, layer0, shifts });
  };
  useEffect(() => { load(); }, []);

  const switchLang = (l) => {
    setLang(l);
    try { const u = new URL(window.location.href); u.searchParams.set("lang", l); window.history.replaceState(null, "", u.toString()); }
    catch { /* the switch still works without the URL */ }
    document.documentElement.lang = l === "zh" ? "zh-Hans" : "en";
  };

  const today = st.today;
  const l0 = st.layer0;
  return (
    <div style={{ minHeight: "100vh", background: T.void, color: T.t1 }}>
      <style>{"@keyframes zpPulse{0%,100%{opacity:.45}50%{opacity:.75}}"}</style>
      <SiteNav activePage="zero" />
      <main style={{ maxWidth: 1080, margin: "0 auto", padding: "88px 20px 64px", display: "grid",
        gridTemplateColumns: "minmax(0, 1fr)", gap: 16 }}>
        <header style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-end", gap: 12, flexWrap: "wrap" }}>
          <div>
            <h1 style={{ fontFamily: F.brand, fontWeight: 800, fontSize: 30, margin: 0 }}>{w.title}</h1>
            <p style={{ ...note, fontSize: 13, maxWidth: 760 }}>{st.status === "loading" ? w.loading : w.sub}</p>
          </div>
          <div role="group" aria-label="Language" style={{ display: "flex", gap: 6 }}>
            {[["en", "EN"], ["zh", "中文"]].map(([k, lab]) => (
              <button key={k} onClick={() => switchLang(k)} aria-pressed={lang === k}
                style={{ ...mono, fontSize: 11, cursor: "pointer", borderRadius: 6, padding: "5px 10px",
                  background: lang === k ? T.raised : "transparent", color: lang === k ? T.t1 : T.t3,
                  border: `1px solid ${lang === k ? T.borderHi : T.border}` }}>{lab}</button>
            ))}
          </div>
        </header>
        {st.status === "loading" && (<><Skeleton h={170} /><Skeleton h={320} /><Skeleton h={220} /></>)}
        {st.status === "error" && (
          <section style={card}>
            <p style={{ fontFamily: F.body, fontSize: 14, color: T.t2, margin: 0 }}>{w.error}</p>
            <button onClick={load} style={{ ...mono, fontSize: 12, marginTop: 12, cursor: "pointer", borderRadius: 6, padding: "6px 12px",
              background: T.raised, color: T.t1, border: `1px solid ${T.borderHi}` }}>{w.retry}</button>
          </section>
        )}
        {st.status === "ok" && (
          <>
            {today && today.status === "ok" && <Call today={today} w={w} i={i} />}
            {st.shifts && st.shifts.status === "ok" && <Field shifts={st.shifts} mv={l0 && l0.movement} w={w} i={i} />}
            {today && today.zero && <ZeroGrid z={today.zero} s={TL[lang]} i={i} />}
            {l0 && <Liquidity liq={l0.liquidity} w={w} />}
            <footer style={{ ...card, background: "transparent" }}>
              <details>
                <summary style={{ fontFamily: F.body, fontSize: 12, color: T.t2, cursor: "pointer" }}>{w.howTo}</summary>
                {l0 && l0.how_to_read && <p style={note}>{l0.how_to_read}</p>}
                {st.shifts && st.shifts.how_to_read && <p style={note}>{st.shifts.how_to_read}</p>}
              </details>
              <p style={note}>{(l0 && l0.compliance) || (today && today.compliance)}</p>
              <p style={{ ...note, display: "flex", gap: 16, flexWrap: "wrap" }}>
                <a href="/today.html" style={{ color: T.lavender || T.t2 }}>{w.links}</a>
                <a href="/api/v1/layer0" style={{ color: T.lavender || T.t2 }}>/api/v1/layer0</a>
                <a href="/api/v1/state/shifts" style={{ color: T.lavender || T.t2 }}>/api/v1/state/shifts</a>
              </p>
            </footer>
          </>
        )}
      </main>
    </div>
  );
}
