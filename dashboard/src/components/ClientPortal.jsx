/**
 * Client portal (/client) — 2026-12-07.
 *
 * Access is by invitation: a client enters the email we registered and signs in with a one-time code. The view
 * that follows is configured for that client (product lines, modules, language) and is built from the same
 * records that are public elsewhere - nothing is drawn for a section that could not be read, and no amounts.
 * The session lives in HttpOnly cookies scoped to /api/v1/client: this page never sees or stores a token.
 * Within a product line every book is listed, retired and frozen ones included - nothing is picked by result.
 */
import { useCallback, useEffect, useState } from "react";
import SiteNav from "./SiteNav";
import { T, FONTS as F } from "../tokens";
import { Receipt, ZeroGrid, Legs, Bridge, Pods, AccountCurve, L as TL } from "./TodayPage";

const W = {
  en: {
    title: "Client access",
    signIn: "Sign in",
    signInSub: "Access is by invitation. Enter the email address we registered for you and we will send a one-time code.",
    email: "Email address",
    sendCode: "Send code",
    sending: "Sending…",
    codeSent: (e) => `If ${e} is registered with us, a sign-in code is on its way. It can take a minute to arrive.`,
    code: "One-time code",
    verify: "Sign in",
    verifying: "Checking…",
    otherEmail: "Use a different email",
    resend: "Send a new code",
    resendIn: (n) => `A new code can be requested in ${n}s`,
    badCode: "That code is not valid or has expired. Request a new one.",
    tooMany: "Too many attempts. Please wait a while and try again.",
    badEmail: "That does not look like an email address.",
    netErr: "The server could not be reached. Please try again.",
    linkErr: "That sign-in link has expired or was already used. Request a code instead.",
    checking: "Checking your session…",
    preparedFor: "Prepared for",
    linesIn: "Product lines in this view",
    signOut: "Sign out",
    missing: (names) => `Not readable just now, so left out rather than filled in: ${names}.`,
    loadErr: "Your view could not be loaded just now. Nothing is shown in its place.",
    retry: "Try again",
    evidence: "Forward evidence",
    evidenceNote: "Every book in your product lines, including retired, frozen and young ones. Total return over the book's own window, the named benchmark over the same days, and the difference. Annualised figures appear only after 20 forward days.",
    colBook: "Book", colClass: "Evidence", colWindow: "Window", colDays: "Days", colRet: "Return",
    colBench: "Benchmark", colEx: "Difference", colAnn: "Annualised",
    live: "Live", opens: (d) => `Opens ${d}`, ddCut: "Drawdown cut vs the core",
    noRows: "No books in this line yet.",
    asOf: "As of",
    execution: "Execution quality",
    executionNote: "Real fills against the mid price at decision time, cumulative per execution sleeve. A small count is a thin estimate, not a good one.",
    colSleeve: "Sleeve", colIntents: "Intents", colFill: "Filled", colSlip: "Slippage", colFee: "Fee", colIS: "Shortfall",
    sleeve: { t25_legs_live: "Live account, four legs", t25_legs_host_dry: "Dry run (intents only, no orders)" },
    wallet: "Linked wallet",
    walletNone: "No wallet linked. Linking one records your on-chain address with us; it moves nothing and grants nothing.",
    walletLink: "Link a Solana wallet",
    walletUnlink: "Unlink",
    walletBusy: "Waiting for the wallet…",
    walletNoPhantom: "No Solana wallet (Phantom) was found in this browser.",
    walletErr: (w) => ({
      wallet_linked_to_another_account: "That wallet is already linked to another account.",
      signature_invalid: "The signature did not verify.",
      nonce_expired_or_mismatch: "The request expired. Please try again.",
    }[w] || "The wallet could not be linked."),
    since: "since",
    howTo: "How to read this view",
    ccy: (c) => `Reporting currency on file: ${c}. Figures here are US-dollar percentage returns; no amounts are shown.`,
  },
  zh: {
    title: "客户入口",
    signIn: "登录",
    signInSub: "仅限受邀客户。输入我们为你登记的邮箱,我们会发一个一次性验证码。",
    email: "邮箱",
    sendCode: "发送验证码",
    sending: "发送中…",
    codeSent: (e) => `如果 ${e} 在我们这里登记过,验证码已经在路上,可能要一分钟左右。`,
    code: "一次性验证码",
    verify: "登录",
    verifying: "核对中…",
    otherEmail: "换一个邮箱",
    resend: "重新发送",
    resendIn: (n) => `${n} 秒后可以重新发送`,
    badCode: "验证码不对或已过期,请重新获取。",
    tooMany: "尝试次数太多,请稍后再试。",
    badEmail: "这看起来不是一个邮箱地址。",
    netErr: "连不上服务器,请重试。",
    linkErr: "这个登录链接已过期或已用过,请改用验证码。",
    checking: "正在确认登录状态…",
    preparedFor: "为你准备",
    linesIn: "这一页包含的产品线",
    signOut: "退出",
    missing: (names) => `暂时读不到,所以留空而不是拿别的顶替:${names}。`,
    loadErr: "暂时读不到你的页面,这里不放任何替代内容。",
    retry: "重试",
    evidence: "前向证据",
    evidenceNote: "你的产品线里的每一本账,包括已退役、已冻结、刚开始的。账本自己窗口内的总收益、同期对应基准的收益、两者之差。满 20 个前向日才给年化。",
    colBook: "账本", colClass: "证据", colWindow: "窗口", colDays: "天数", colRet: "收益",
    colBench: "基准", colEx: "差值", colAnn: "年化",
    live: "真钱", opens: (d) => `${d} 开始`, ddCut: "相对核心削掉的回撤",
    noRows: "这条线里还没有账本。",
    asOf: "截至",
    execution: "执行质量",
    executionNote: "真实成交对决策时中间价,按执行账累计。样本少只是估计粗,不代表好。",
    colSleeve: "执行账", colIntents: "意图", colFill: "成交", colSlip: "滑点", colFee: "费用", colIS: "执行缺口",
    sleeve: { t25_legs_live: "真钱账户,四条腿", t25_legs_host_dry: "空跑(只记意图,不下单)" },
    wallet: "绑定的钱包",
    walletNone: "还没有绑定钱包。绑定只是把你的链上地址登记在我们这里,不动任何资产,也不授予任何权限。",
    walletLink: "绑定 Solana 钱包",
    walletUnlink: "解除绑定",
    walletBusy: "等待钱包确认…",
    walletNoPhantom: "这个浏览器里没有找到 Solana 钱包(Phantom)。",
    walletErr: (w) => ({
      wallet_linked_to_another_account: "这个钱包已经绑定在另一个账户上。",
      signature_invalid: "签名没有通过验证。",
      nonce_expired_or_mismatch: "请求已过期,请重试。",
    }[w] || "钱包没有绑定成功。"),
    since: "自",
    howTo: "怎么读这一页",
    ccy: (c) => `登记的报告货币:${c}。这里的数字都是以美元计的百分比收益,不显示金额。`,
  },
};

// ── numbers ───────────────────────────────────────────────────────────────────────────────────────────
const pct = (x, d = 1) => (x == null ? "—" : `${(x * 100).toFixed(d)}%`);
const spct = (x, d = 1) => (x == null ? "—" : `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x * 100).toFixed(d)}%`);
const tone = (x) => (x == null ? T.t2 : x > 0 ? T.green : x < 0 ? T.red : T.t2);
const bps = (x) => (x == null ? "—" : `${Number(x).toFixed(1)} bps`);

// ── styles ────────────────────────────────────────────────────────────────────────────────────────────
const card = { background: T.surface, border: `1px solid ${T.border}`, borderRadius: 10, padding: "20px 22px" };
const h2 = { fontFamily: F.brand, fontWeight: 700, fontSize: 15, letterSpacing: "0.02em", color: T.t1, margin: 0 };
const note = { fontFamily: F.body, fontSize: 12, color: T.t3, lineHeight: 1.55, margin: "6px 0 0" };
const mono = { fontFamily: F.mono };
const btn = (primary) => ({
  ...mono, fontSize: 12, cursor: "pointer", borderRadius: 7, padding: "9px 16px", letterSpacing: "0.03em",
  background: primary ? `linear-gradient(135deg, ${T.indigo}, ${T.cyan || T.indigo})` : "transparent",
  color: primary ? "#0a1020" : T.t2, border: primary ? "none" : `1px solid ${T.borderHi}`, fontWeight: primary ? 700 : 500,
});
const input = {
  ...mono, fontSize: 15, width: "100%", boxSizing: "border-box", background: T.raised, color: T.t1,
  border: `1px solid ${T.borderMd}`, borderRadius: 8, padding: "12px 14px", outline: "none", colorScheme: "dark",
};
const th = { fontFamily: F.body, fontSize: 11, color: T.t3, fontWeight: 500, textAlign: "left", padding: "8px 10px",
  borderBottom: `1px solid ${T.border}`, whiteSpace: "nowrap" };
const td = { fontFamily: F.body, fontSize: 12.5, color: T.t2, padding: "9px 10px", borderBottom: `1px solid ${T.border}`,
  verticalAlign: "top" };

function Chip({ children, color = T.t2, border = T.borderMd }) {
  return <span style={{ ...mono, fontSize: 10, letterSpacing: "0.06em", color, border: `1px solid ${border}`,
    borderRadius: 999, padding: "2px 8px", whiteSpace: "nowrap" }}>{children}</span>;
}

function Skeleton({ h = 120 }) {
  return <div style={{ ...card, height: h, opacity: 0.55, animation: "cpPulse 1.6s ease-in-out infinite" }} />;
}

async function post(url, body) {
  const r = await fetch(url, { method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", Accept: "application/json" }, body: JSON.stringify(body || {}) });
  let j = {};
  try { j = await r.json(); } catch { /* an empty body is still an answer */ }
  return { status: r.status, ok: r.ok && j.ok !== false, j };
}

// ── sign-in ───────────────────────────────────────────────────────────────────────────────────────────
function Login({ w, onDone, initialMsg }) {
  const [step, setStep] = useState("email");
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(initialMsg || null);
  const [cool, setCool] = useState(0);

  useEffect(() => {
    if (cool <= 0) return undefined;
    const t = setTimeout(() => setCool((c) => c - 1), 1000);
    return () => clearTimeout(t);
  }, [cool]);

  const send = async (e) => {
    if (e) e.preventDefault();
    if (busy) return;
    setBusy(true); setMsg(null);
    try {
      const r = await post("/api/v1/client/login/start", { email: email.trim() });
      if (r.ok) { setStep("code"); setCode(""); setCool(60); setMsg({ kind: "info", text: w.codeSent(email.trim()) }); }
      else if (r.status === 429) setMsg({ kind: "error", text: w.tooMany });
      else if (r.status === 400) setMsg({ kind: "error", text: w.badEmail });
      else setMsg({ kind: "error", text: w.netErr });
    } catch { setMsg({ kind: "error", text: w.netErr }); }
    setBusy(false);
  };

  const verify = async (e) => {
    if (e) e.preventDefault();
    if (busy) return;
    setBusy(true);
    try {
      const r = await post("/api/v1/client/login/verify", { email: email.trim(), code: code.trim() });
      if (r.ok) { setMsg(null); setBusy(false); onDone(); return; }
      setMsg({ kind: "error", text: r.status === 429 ? w.tooMany : r.status === 401 ? w.badCode : w.netErr });
    } catch { setMsg({ kind: "error", text: w.netErr }); }
    setBusy(false);
  };

  return (
    <section style={{ ...card, maxWidth: 460, margin: "6vh auto 0", padding: "30px 30px 26px" }} aria-labelledby="cp-signin">
      <h1 id="cp-signin" style={{ fontFamily: F.brand, fontWeight: 800, fontSize: 24, margin: 0, color: T.t1 }}>{w.signIn}</h1>
      <p style={{ ...note, fontSize: 13, marginTop: 8 }}>{w.signInSub}</p>
      {step === "email" ? (
        <form onSubmit={send} style={{ display: "grid", gap: 12, marginTop: 22 }}>
          <label style={{ fontFamily: F.body, fontSize: 12, color: T.t3 }} htmlFor="cp-email">{w.email}</label>
          <input id="cp-email" type="email" autoComplete="email" required value={email} autoFocus placeholder="name@company.com"
            onChange={(e) => setEmail(e.target.value)} style={input} />
          <button type="submit" disabled={busy || !email.trim()} style={{ ...btn(true), opacity: busy || !email.trim() ? 0.6 : 1 }}>
            {busy ? w.sending : w.sendCode}</button>
        </form>
      ) : (
        <form onSubmit={verify} style={{ display: "grid", gap: 12, marginTop: 22 }}>
          <label style={{ fontFamily: F.body, fontSize: 12, color: T.t3 }} htmlFor="cp-code">{w.code}</label>
          <input id="cp-code" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9 ]*" maxLength={12} autoFocus
            value={code} onChange={(e) => setCode(e.target.value.replace(/[^0-9 ]/g, ""))}
            style={{ ...input, fontSize: 22, letterSpacing: "0.35em", textAlign: "center" }} />
          <button type="submit" disabled={busy || code.replace(/\s/g, "").length < 6}
            style={{ ...btn(true), opacity: busy || code.replace(/\s/g, "").length < 6 ? 0.6 : 1 }}>
            {busy ? w.verifying : w.verify}</button>
          <div style={{ display: "flex", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
            <button type="button" onClick={() => { setStep("email"); setMsg(null); }}
              style={{ ...btn(false), padding: "6px 10px", fontSize: 11 }}>{w.otherEmail}</button>
            <button type="button" onClick={send} disabled={cool > 0 || busy}
              style={{ ...btn(false), padding: "6px 10px", fontSize: 11, opacity: cool > 0 ? 0.55 : 1 }}>
              {cool > 0 ? w.resendIn(cool) : w.resend}</button>
          </div>
        </form>
      )}
      {msg && (
        <p role={msg.kind === "error" ? "alert" : "status"} style={{ fontFamily: F.body, fontSize: 13, lineHeight: 1.55,
          margin: "16px 0 0", color: msg.kind === "error" ? T.red : T.t2 }}>{msg.text}</p>
      )}
    </section>
  );
}

// ── dashboard sections ────────────────────────────────────────────────────────────────────────────────
const clamp2 = { display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical", overflow: "hidden" };

function Evidence({ ev, w, zh = false }) {
  return (
    <section style={card} aria-labelledby="cp-evidence">
      <h2 id="cp-evidence" style={h2}>{w.evidence}</h2>
      <p style={note}>{w.evidenceNote} {ev.as_of && <span>{w.asOf} <span style={mono}>{ev.as_of}</span>.</span>}</p>
      {(ev.lines || []).map((g) => {
        const benches = [...new Set(g.rows.map((r) => r.benchmark_label).filter(Boolean))];
        const oneBench = benches.length === 1 && g.rows.every((r) => r.benchmark_label === benches[0]) ? benches[0] : null;
        return (
        <div key={g.id} style={{ marginTop: 22 }}>
          <div style={{ fontFamily: F.brand, fontWeight: 700, fontSize: 13.5, color: T.t1 }}>{g.label}</div>
          <p style={{ ...note, marginTop: 3 }}>{g.desc}</p>
          {oneBench && <p style={{ ...note, marginTop: 2 }}>{w.colBench}: <span style={{ color: T.t2 }}>{oneBench}</span></p>}
          {g.rows.length === 0 ? <p style={note}>{w.noRows}</p> : (
            <div style={{ overflowX: "auto", marginTop: 8 }}>
              <table style={{ width: "100%", borderCollapse: "collapse", minWidth: 760 }}>
                <thead><tr>
                  <th style={th}>{w.colBook}</th><th style={th}>{w.colClass}</th><th style={th}>{w.colWindow}</th>
                  <th style={{ ...th, textAlign: "right" }}>{w.colDays}</th><th style={{ ...th, textAlign: "right" }}>{w.colRet}</th>
                  <th style={th}>{w.colBench}</th><th style={{ ...th, textAlign: "right" }}>{w.colEx}</th>
                  <th style={{ ...th, textAlign: "right" }}>{w.colAnn}</th>
                </tr></thead>
                <tbody>
                  {g.rows.map((r) => {
                    const dim = r.evidence_class === "retired" || r.evidence_class === "frozen";
                    const zr = r.zero_ruler;
                    return (
                      <tr key={r.id} style={{ opacity: dim ? 0.62 : 1 }}>
                        <td style={{ ...td, color: T.t1, minWidth: 220 }} title={r.desc || undefined}>
                          <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                            <span style={{ fontWeight: 600 }}>{r.name}</span>
                            {r.live && <Chip color={T.green} border={T.green}>{w.live}</Chip>}
                            {r.layer_label && <span style={{ ...mono, fontSize: 10.5, color: T.t3 }}>{r.layer_label}</span>}
                          </div>
                          {r.desc && !zh && <div style={{ fontSize: 11.5, color: T.t3, marginTop: 3, lineHeight: 1.45, maxWidth: 420, ...clamp2 }}>{r.desc}</div>}
                          {zr && zr.dd_cut != null &&
                            <div style={{ ...mono, fontSize: 11, color: T.t3, marginTop: 3 }}>{w.ddCut}: {spct(zr.dd_cut)}</div>}
                        </td>
                        <td style={td}><Chip>{r.evidence_label || r.evidence_class}</Chip></td>
                        <td style={{ ...td, ...mono, fontSize: 11.5, whiteSpace: "nowrap" }}>
                          {r.window ? `${r.window[0]} → ${r.window[1]}` : r.opens ? w.opens(r.opens) : "—"}</td>
                        <td style={{ ...td, ...mono, textAlign: "right" }}>{r.forward_days ?? "—"}</td>
                        <td style={{ ...td, ...mono, textAlign: "right", color: tone(r.total_return) }}>{spct(r.total_return)}</td>
                        <td style={{ ...td, fontSize: 11.5 }} title={r.benchmark_label || undefined}>
                          <span style={{ ...mono, color: T.t2 }}>{spct(r.benchmark_return)}</span>
                          {!oneBench && r.benchmark_label &&
                            <div style={{ color: T.t3, marginTop: 2, maxWidth: 180, ...clamp2 }}>{r.benchmark_label}</div>}</td>
                        <td style={{ ...td, ...mono, textAlign: "right", color: tone(r.excess) }}>{spct(r.excess)}</td>
                        <td style={{ ...td, ...mono, textAlign: "right", color: T.t3 }}>{spct(r.excess_ann)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
        );
      })}
    </section>
  );
}

function Execution({ ex, w }) {
  return (
    <section style={card} aria-labelledby="cp-exec">
      <h2 id="cp-exec" style={h2}>{w.execution}</h2>
      <p style={note}>{w.executionNote}</p>
      <div style={{ overflowX: "auto", marginTop: 10 }}>
        <table style={{ width: "100%", borderCollapse: "collapse", minWidth: 620 }}>
          <thead><tr>
            <th style={th}>{w.colSleeve}</th><th style={{ ...th, textAlign: "right" }}>{w.colIntents}</th>
            <th style={{ ...th, textAlign: "right" }}>{w.colFill}</th><th style={{ ...th, textAlign: "right" }}>{w.colSlip}</th>
            <th style={{ ...th, textAlign: "right" }}>{w.colFee}</th><th style={{ ...th, textAlign: "right" }}>{w.colIS}</th>
          </tr></thead>
          <tbody>
            {(ex.rows || []).map((r) => (
              <tr key={r.sleeve}>
                <td style={{ ...td, color: T.t1 }}>{w.sleeve[r.sleeve] || r.sleeve}
                  {r.first_d && <span style={{ ...mono, fontSize: 11, color: T.t3 }}> · {w.since} {r.first_d}</span>}</td>
                <td style={{ ...td, ...mono, textAlign: "right" }}>{r.n_intents ?? "—"}</td>
                <td style={{ ...td, ...mono, textAlign: "right" }}>{pct(r.fill_rate, 0)}</td>
                <td style={{ ...td, ...mono, textAlign: "right" }}>{bps(r.mean_slippage_bps)}</td>
                <td style={{ ...td, ...mono, textAlign: "right" }}>{bps(r.mean_fee_bps)}</td>
                <td style={{ ...td, ...mono, textAlign: "right" }}>{bps(r.implementation_shortfall_bps)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function hex(bytes) {
  return Array.from(bytes).map((b) => b.toString(16).padStart(2, "0")).join("");
}

function Wallet({ client, w, onChange }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const wl = client.wallet;

  const link = async () => {
    setErr(null);
    const provider = (window.phantom && window.phantom.solana) || (window.solana && window.solana.isPhantom ? window.solana : null);
    if (!provider) { setErr(w.walletNoPhantom); return; }
    setBusy(true);
    try {
      const { publicKey } = await provider.connect();
      const address = publicKey.toString();
      const r = await fetch(`/api/v1/client/wallet/nonce?address=${encodeURIComponent(address)}`,
        { credentials: "same-origin", headers: { Accept: "application/json" } });
      const n = await r.json();
      if (!r.ok || !n.ok) throw new Error(n.why || "nonce");
      const { signature } = await provider.signMessage(new TextEncoder().encode(n.message), "utf8");
      const res = await post("/api/v1/client/wallet/link", { address, nonce: n.nonce, signature: hex(signature) });
      if (!res.ok) throw new Error(res.j.why || "link");
      onChange(res.j.client);
    } catch (e) {
      setErr(w.walletErr(e && e.message));
    }
    setBusy(false);
  };

  const unlink = async () => {
    setBusy(true); setErr(null);
    const res = await post("/api/v1/client/wallet/unlink", {});
    if (res.ok) onChange(res.j.client); else setErr(w.walletErr(res.j.why));
    setBusy(false);
  };

  return (
    <section style={{ ...card, padding: "16px 22px" }} aria-labelledby="cp-wallet">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
        <div>
          <h2 id="cp-wallet" style={{ ...h2, fontSize: 13.5 }}>{w.wallet}</h2>
          {wl ? (
            <p style={{ ...note, color: T.t2 }}><span style={mono}>{wl.address.slice(0, 6)}…{wl.address.slice(-6)}</span>
              {" "}· Solana{wl.linked_at && <span> · {w.since} <span style={mono}>{String(wl.linked_at).slice(0, 10)}</span></span>}</p>
          ) : <p style={{ ...note, maxWidth: 620 }}>{w.walletNone}</p>}
        </div>
        <button onClick={wl ? unlink : link} disabled={busy} style={{ ...btn(false), opacity: busy ? 0.6 : 1 }}>
          {busy ? w.walletBusy : wl ? w.walletUnlink : w.walletLink}</button>
      </div>
      {err && <p role="alert" style={{ ...note, color: T.red }}>{err}</p>}
    </section>
  );
}

function Dashboard({ dash, lang, w, onSignOut, onLang, onClient }) {
  const i = lang === "zh" ? 1 : 0;
  const s = TL[lang];
  const sec = dash.sections || {};
  const t = sec.today;
  const mods = (dash.modules || []).map((m) => m.id);
  const c = dash.client || {};
  const label = Object.fromEntries((dash.modules || []).map((m) => [m.id, m.label]));
  const missingNames = (dash.missing || []).flatMap((m) =>
    m.section === "today" ? mods.filter((x) => ["today", "curve", "pods"].includes(x)).map((x) => label[x]) : [label[m.section]])
    .filter(Boolean);

  return (
    <>
      <header style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-end", gap: 16, flexWrap: "wrap" }}>
        <div>
          <div style={{ fontFamily: F.body, fontSize: 12, color: T.t3, letterSpacing: "0.04em" }}>{w.preparedFor}</div>
          <h1 style={{ fontFamily: F.brand, fontWeight: 800, fontSize: 28, margin: "4px 0 0", color: T.t1 }}>
            {c.display_name || c.email}</h1>
          {c.organisation && <div style={{ fontFamily: F.body, fontSize: 14, color: T.t2, marginTop: 4 }}>{c.organisation}</div>}
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 12, alignItems: "center" }}>
            <span style={{ fontFamily: F.body, fontSize: 11, color: T.t3, marginRight: 4 }}>{w.linesIn}</span>
            {(dash.lines || []).map((l) => <Chip key={l.id} color={T.t1}>{l.label}</Chip>)}
          </div>
        </div>
        <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
          <LangSwitch lang={lang} onLang={onLang} />
          <button onClick={onSignOut} style={{ ...btn(false), padding: "5px 12px", fontSize: 11 }}>{w.signOut}</button>
        </div>
      </header>

      {missingNames.length > 0 && (
        <div role="status" style={{ ...card, padding: "12px 16px", borderColor: T.gold, background: T.goldDim,
          fontFamily: F.body, fontSize: 13, color: T.t1 }}>{w.missing(missingNames.join(" · "))}</div>
      )}

      {t && mods.includes("today") && (
        <>
          {t.desk && <Receipt d={t} s={s} i={i} lang={lang} />}
          {t.zero && <ZeroGrid z={t.zero} s={s} i={i} />}
          {t.legs && t.legs.length > 0 && <Legs legs={t.legs} other={t.legs_other} tickets={t.tickets} s={s} i={i} />}
        </>
      )}
      {t && mods.includes("curve") && (
        <>
          {t.account_curve && <AccountCurve c={t.account_curve} s={s} />}
          {t.bridge && <Bridge bridge={t.bridge} s={s} i={i} />}
        </>
      )}
      {t && mods.includes("pods") && t.pods && t.pods.length > 0 && <Pods pods={t.pods} s={s} i={i} />}
      {sec.evidence && <Evidence ev={sec.evidence} w={w} zh={lang === "zh"} />}
      {sec.execution && <Execution ex={sec.execution} w={w} />}
      {sec.account && (
        <section style={card} aria-labelledby="cp-account">
          <h2 id="cp-account" style={h2}>{label.account}</h2>
          <p style={{ fontFamily: F.body, fontSize: 14, color: T.t2, lineHeight: 1.6, margin: "10px 0 0" }}>{sec.account.text}</p>
        </section>
      )}
      <Wallet client={c} w={w} onChange={onClient} />
      <footer style={{ ...card, background: "transparent" }}>
        <p style={{ ...note, marginTop: 0 }}>{w.ccy(c.base_ccy || "USD")}</p>
        <details style={{ marginTop: 10 }}>
          <summary style={{ fontFamily: F.body, fontSize: 12, color: T.t2, cursor: "pointer" }}>{w.howTo}</summary>
          {Object.entries(dash.how_to_read || {}).map(([k, v]) => (
            <p key={k} style={note}><span style={{ ...mono, color: T.t2 }}>{k}</span> — {v}</p>
          ))}
        </details>
        <p style={note}>{dash.compliance}</p>
      </footer>
    </>
  );
}

function LangSwitch({ lang, onLang }) {
  return (
    <div role="group" aria-label="Language" style={{ display: "flex", gap: 6 }}>
      {[["en", "EN"], ["zh", "中文"]].map(([k, lab]) => (
        <button key={k} onClick={() => onLang(k)} aria-pressed={lang === k}
          style={{ ...mono, fontSize: 11, cursor: "pointer", borderRadius: 6, padding: "5px 10px",
            background: lang === k ? T.raised : "transparent", color: lang === k ? T.t1 : T.t3,
            border: `1px solid ${lang === k ? T.borderHi : T.border}` }}>{lab}</button>
      ))}
    </div>
  );
}

// Pieces are exported so each can be rendered on its own (a static render check); the page is the default export.
export { Login, Dashboard, Evidence, Execution, Wallet, W };

// ── page ──────────────────────────────────────────────────────────────────────────────────────────────
function langParam() {
  try {
    const q = new URLSearchParams(window.location.search).get("lang");
    return q === "zh" || q === "en" ? q : "";
  } catch { return ""; }
}

function browserLang() {
  try { return (navigator.language || "").toLowerCase().startsWith("zh") ? "zh" : "en"; } catch { return "en"; }
}

export default function ClientPortal() {
  const [lang, setLang] = useState(() => langParam() || browserLang());
  const [chosen, setChosen] = useState(() => langParam());
  const [phase, setPhase] = useState("checking");
  const [dash, setDash] = useState(null);
  const [loginMsg, setLoginMsg] = useState(null);
  const w = W[lang];

  const load = useCallback(async (l) => {
    try {
      const r = await fetch(`/api/v1/client/dashboard${l ? `?lang=${l}` : ""}`,
        { credentials: "same-origin", headers: { Accept: "application/json" } });
      if (r.status === 401 || r.status === 403) { setDash(null); setPhase("login"); return; }
      const j = await r.json();
      if (!r.ok || j.status !== "ok") throw new Error(j.why || `HTTP ${r.status}`);
      setDash(j);
      if (!l && j.lang) setLang(j.lang);
      setPhase("dashboard");
    } catch {
      setPhase("error");
    }
  }, []);

  useEffect(() => {
    (async () => {
      // Back from the e-mailed link: the tokens arrive in the address-bar fragment. Hand them to the API (which
      // turns them into HttpOnly cookies) and wipe them from the address bar before anything else happens.
      const h = new URLSearchParams((window.location.hash || "").replace(/^#/, ""));
      if (h.get("access_token") || h.get("error")) {
        window.history.replaceState(null, "", window.location.pathname + window.location.search);
        if (h.get("access_token") && h.get("refresh_token")) {
          const r = await post("/api/v1/client/login/adopt", { access_token: h.get("access_token"),
            refresh_token: h.get("refresh_token"), expires_in: Number(h.get("expires_in")) || null }).catch(() => null);
          if (!r || !r.ok) setLoginMsg({ kind: "error", text: W[lang].linkErr });
        } else {
          setLoginMsg({ kind: "error", text: W[lang].linkErr });
        }
      }
      await load(chosen);
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const switchLang = (l) => {
    setLang(l); setChosen(l);
    try {
      const u = new URL(window.location.href);
      u.searchParams.set("lang", l);
      window.history.replaceState(null, "", u.toString());
    } catch { /* the switch still works without the URL */ }
    document.documentElement.lang = l === "zh" ? "zh-Hans" : "en";
    if (phase === "dashboard") load(l);
  };

  const signOut = async () => {
    await post("/api/v1/client/logout", {}).catch(() => null);
    setDash(null); setLoginMsg(null); setPhase("login");
  };

  return (
    <div style={{ minHeight: "100vh", background: T.void, color: T.t1 }}>
      <style>{"@keyframes cpPulse{0%,100%{opacity:.45}50%{opacity:.75}}"}</style>
      <SiteNav activePage="client" />
      <main style={{ maxWidth: 1080, margin: "0 auto", padding: "88px 20px 64px", display: "grid",
        gridTemplateColumns: "minmax(0, 1fr)", gap: 16 }}>
        {phase !== "dashboard" && (
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12 }}>
            <div style={{ fontFamily: F.body, fontSize: 12, color: T.t3, letterSpacing: "0.06em", textTransform: "uppercase" }}>
              {w.title}</div>
            <LangSwitch lang={lang} onLang={switchLang} />
          </div>
        )}
        {phase === "checking" && (<><p style={note}>{w.checking}</p><Skeleton h={160} /><Skeleton h={240} /></>)}
        {phase === "login" && <Login w={w} initialMsg={loginMsg} onDone={() => { setPhase("checking"); load(chosen); }} />}
        {phase === "error" && (
          <section style={card}>
            <p style={{ fontFamily: F.body, fontSize: 14, color: T.t2, margin: 0 }}>{w.loadErr}</p>
            <button onClick={() => { setPhase("checking"); load(chosen); }} style={{ ...btn(false), marginTop: 12 }}>{w.retry}</button>
          </section>
        )}
        {phase === "dashboard" && dash && (
          <Dashboard dash={dash} lang={lang} w={w} onSignOut={signOut} onLang={switchLang}
            onClient={(c) => c && setDash((d) => ({ ...d, client: c }))} />
        )}
      </main>
    </div>
  );
}
