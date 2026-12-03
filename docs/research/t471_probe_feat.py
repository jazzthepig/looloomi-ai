import asyncio, json, sys
sys.path.insert(0, "/Users/sbb/Projects/looloomi-ai-lane-b")
from src.data.style.header import _read_all

async def main():
    st = await _read_all("state_daily", {"select": "d,entity,feature,value", "entity": "eq.panel", "order": "d.asc"})
    feats = {}
    for r in st:
        f = r.get("feature")
        feats.setdefault(f, {})[str(r["d"])[:10]] = r.get("value")
    print("features:", sorted(f for f in feats if f))
    last = max(max(v) for v in feats.values())
    for f in sorted(feats):
        v = feats[f].get(last)
        if v is not None:
            print(f"  {f:26s} @ {last} = {v}")
    px = await _read_all("ohlcv_daily", {"select": "trade_date,close,source", "symbol": "eq.BTC", "order": "trade_date.asc"})
    rows = [(str(r["trade_date"])[:10], float(r["close"]), r.get("source")) for r in px if r.get("close")]
    rows.sort()
    last60 = [r for r in rows if r[0] >= rows[-1][0][:4] + rows[-1][0][4:8] and False] or rows[-60:]
    print("BTC n:", len(rows), "last:", rows[-1])
    print("last60 min/max:", min(r[1] for r in rows[-60:]), max(r[1] for r in rows[-60:]))
    print("top5 values:", sorted(rows, key=lambda r: -r[1])[:5])
    print("sources:", sorted({r[2] for r in rows}))

asyncio.run(main())
