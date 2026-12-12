#!/usr/bin/env python3
"""验收用的只读体检:不要任何凭证,只问公开接口,每一项给量出来的数。说明见 docs/ACCEPTANCE.md。

    python3 scripts/acceptance_check.py            # 打印一张表;有 FAIL 时退出码 1
    python3 scripts/acceptance_check.py --json     # 同样的内容,机器可读

判断与取数分开:`evaluate(payloads, today)` 是纯函数(`tests/test_acceptance_check.py` 用假数据逐项验它会不会咬人),
`fetch()` 只负责把接口读回来。读不到 ≠ 通过:读不到的那一项记 FAIL 并写明读不到。
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import urllib.error
import urllib.request

EDGE = "https://looloomi.ai"
DIRECT = "https://web-production-0cdf76.up.railway.app"
SIGNALS = {"STRONG OUTPERFORM", "OUTPERFORM", "NEUTRAL", "UNDERPERFORM", "UNDERWEIGHT"}
SIGNAL_KEYS = {"signal", "signal_label", "official_signal", "recommendation", "action", "stance"}
#: 状态向量里声明过的空维(台账 S-1000:stability_OS)+ 两个预留位。别的位置出现空,或这几位突然有数,都要有人知道。
#: 资金费两维(第 11、12 位)12-11 起进表(Jazz 定)—— 它们再变空,这一项就该红。
HELD_IDX = {21, 22, 23}

SOURCES = {
    "livez_edge": (EDGE, "/api/v1/livez"), "livez_direct": (DIRECT, "/livez"), "health": (EDGE, "/api/v1/health"),
    "universe": (EDGE, "/api/v1/cis/universe"), "anchors": (EDGE, "/api/v1/proof/anchors"), "books": (EDGE, "/api/v1/proof/books"),
    "today": (EDGE, "/api/v1/today"), "embeddings": (EDGE, "/api/v1/cis/embeddings"),
    "market_state": (EDGE, "/api/v1/research/market-state?start=2026-11-01"),
    "lane_anon": (DIRECT, "/lane/rest/v1/regime_daily?select=d&limit=1"),
}


def fetch() -> dict:
    out = {}
    for name, (base, path) in SOURCES.items():
        try:
            with urllib.request.urlopen(urllib.request.Request(base + path, headers={"User-Agent": "acceptance-check"}), timeout=40) as r:
                out[name] = {"status": r.status, "json": json.loads(r.read().decode("utf-8"))}
        except urllib.error.HTTPError as e:
            out[name] = {"status": e.code, "json": None}
        except Exception as e:                                           # noqa: BLE001 —— 读不到要记下来,不是跳过
            out[name] = {"status": 0, "json": None, "error": f"{type(e).__name__}: {str(e)[:120]}"}
    out["anchor_bytes"] = _anchor_bytes(out)
    return out


def _anchor_bytes(out: dict) -> dict:
    """12-12:最新一天锚的**原样字节**(/canonical)自己重算 SHA-256 —— 和 /chain 在浏览器里做的是同一件事。"""
    import hashlib
    anc = ((out.get("anchors") or {}).get("json") or {}).get("anchors") or []
    last = max((x for x in anc if isinstance(x, dict) and x.get("d") and x.get("digest")), key=lambda x: str(x["d"]), default=None)
    if not last:
        return {"status": 0, "d": None}
    try:
        req = urllib.request.Request(f"{EDGE}/api/v1/proof/anchors/{str(last['d'])[:10]}/canonical", headers={"User-Agent": "acceptance-check"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return {"status": r.status, "d": str(last["d"])[:10], "digest": last["digest"], "sha256": hashlib.sha256(r.read()).hexdigest()}
    except Exception as e:                                               # noqa: BLE001
        return {"status": getattr(e, "code", 0), "d": str(last["d"])[:10], "error": f"{type(e).__name__}: {str(e)[:120]}"}


def _signal_values(node, found: list) -> list:
    if isinstance(node, dict):
        for k, v in node.items():
            if k in SIGNAL_KEYS and isinstance(v, str):
                found.append(v)
            else:
                _signal_values(v, found)
    elif isinstance(node, list):
        for v in node:
            _signal_values(v, found)
    return found


def _age(d: str | None, today: dt.date) -> int | None:
    try:
        return (today - dt.date.fromisoformat(str(d)[:10])).days
    except (TypeError, ValueError):
        return None


def evaluate(p: dict, today: dt.date) -> list[dict]:
    """纯函数。→ [{name, ok, measured, expect}]。每一项只看自己那份数据;那份数据读不到 ⇒ 这一项 FAIL。"""
    res: list[dict] = []

    def add(name: str, ok: bool, measured, expect: str) -> None:
        res.append({"name": name, "ok": bool(ok), "measured": measured, "expect": expect})

    def body(name: str):
        x = p.get(name) or {}
        return x.get("json") if x.get("status") == 200 and isinstance(x.get("json"), dict) else None

    le, ld = body("livez_edge"), body("livez_direct")
    add("线上在答、两条入口是同一个构建", bool(le and ld and le.get("ok") and ld.get("ok") and le.get("build") == ld.get("build")),
        {"edge": (le or {}).get("build"), "direct": (ld or {}).get("build")}, "两边 ok 且 build 相同")
    h = body("health")
    add("健康端点", bool(h and h.get("status") == "healthy"), (h or {}).get("status"), "healthy")
    u = body("universe")
    uni = (u or {}).get("universe") or []
    off = (u or {}).get("official") or {}
    add("CIS 宇宙的规模", len(uni) >= 50, len(uni), "≥ 50 个资产")
    age = _age(off.get("d"), today)
    add("正式分是最近的日线", bool(off.get("applied")) and age is not None and age <= 2, {"d": off.get("d"), "age_days": age}, "已套用,且不早于前天(UTC)")
    sig = _signal_values([u, body("today")], [])
    bad = sorted({s for s in sig if s.upper() not in SIGNALS})
    add("信号用语只有五档(合规)", bool(sig) and not bad, {"n": len(sig), "outside": bad[:5]}, "全部在 STRONG OUTPERFORM … UNDERWEIGHT 之内")
    a = body("anchors")
    anc = (a or {}).get("anchors") or []
    last = max((str(x.get("d"))[:10] for x in anc if isinstance(x, dict) and x.get("d")), default=None)
    aage = _age(last, today)
    add("前向记录的锚在走", len(anc) >= 60 and aage is not None and 1 <= aage <= 3, {"count": len(anc), "latest": last}, "≥ 60 个,最新 = 今天 − 2(容 ±1)")
    ab = p.get("anchor_bytes") or {}
    add("最新一天锚的字节自己重算对得上摘要", ab.get("status") == 200 and bool(ab.get("sha256")) and ab.get("sha256") == ab.get("digest"),
        {"d": ab.get("d"), "match": ab.get("sha256") == ab.get("digest") if ab.get("sha256") else None},
        "sha256(/api/v1/proof/anchors/{d}/canonical) = digest(/chain 在浏览器里逐天做同一件事)")
    b = body("books")
    integ = (b or {}).get("integrity") or {}
    add("NAV 链没有断点", b is not None and integ.get("chain_breaks") == 0 and (integ.get("records") or 0) > 0,
        {"chain_breaks": integ.get("chain_breaks"), "records": integ.get("records")}, "chain_breaks = 0,records > 0")
    add("账本公开面", len((b or {}).get("books") or []) >= 20, len((b or {}).get("books") or []), "≥ 20 本")
    t = body("today")
    tage = _age((t or {}).get("d"), today)
    add("今天页的决定是最近的", t is not None and tage is not None and tage <= 2 and t.get("is_latest") is True, {"d": (t or {}).get("d")}, "不早于前天,is_latest")
    e = body("embeddings")
    labels = (e or {}).get("dim_labels") or []
    add("资产向量:维数与标签对得上", e is not None and e.get("dims") == len(labels) and len(labels) > 0, {"dims": (e or {}).get("dims"), "labels": len(labels)}, "dims = 标签数")
    m = body("market_state")
    rows = (m or {}).get("data") or []
    lastrow = rows[-1] if rows else {}
    nulls = {i for i, x in enumerate(lastrow.get("vec_full") or []) if x is None}
    mage = _age(lastrow.get("d"), today)
    add("状态向量:空的正好是声明过的那几维", bool(rows) and nulls == HELD_IDX, {"d": lastrow.get("d"), "null_idx": sorted(nulls)}, f"空位 = {sorted(HELD_IDX)}(S-1000)")
    add("状态向量在更新", mage is not None and mage <= 3, {"d": lastrow.get("d"), "age_days": mage}, "最新一天不早于 3 天前")
    lane = p.get("lane_anon") or {}
    add("读库入口不认匿名", lane.get("status") == 401, lane.get("status"), "没有 token ⇒ 401")
    return res


def main(argv: list[str]) -> int:
    res = evaluate(fetch(), dt.datetime.now(dt.timezone.utc).date())
    if "--json" in argv:
        print(json.dumps({"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "checks": res}, ensure_ascii=False, indent=1))
    else:
        for r in res:
            print(f"{'PASS' if r['ok'] else 'FAIL'}  {r['name']}  ——  量到 {json.dumps(r['measured'], ensure_ascii=False)}  (应当:{r['expect']})")
        bad = sum(1 for r in res if not r["ok"])
        print(f"\n{len(res) - bad} / {len(res)} 通过" + (f";{bad} 项 FAIL" if bad else ""))
    return 1 if any(not r["ok"] for r in res) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
