import asyncio, json, os, sys
sys.path.insert(0, "/Users/sbb/Projects/looloomi-ai-lane-b")
from src.data.style.header import _read_all

async def main():
    for tbl, params in (("state_daily", {"select": "*", "order": "d.desc", "limit": "2"}),
                         ("ohlcv_daily", {"select": "*", "symbol": "eq.BTC", "order": "trade_date.desc", "limit": "1"})):
        try:
            rows = await _read_all(tbl, params)
            print(tbl, "keys:", list(rows[0].keys()) if rows else "empty")
            if rows:
                r = {k: (str(v)[:60]) for k, v in rows[0].items()}
                print(json.dumps(r, ensure_ascii=False)[:1200])
        except Exception as e:
            print(tbl, "ERR", str(e)[:300])

asyncio.run(main())
