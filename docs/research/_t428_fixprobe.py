"""T-428 补丁探针:fixture 逐日复算的键类型 / 重基配方核对(只读,不改任何东西)。"""
import json
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import src.data.universe.state_book as sb

fx = json.load(open("tests/fixtures/s642_fixture.json"))
keys = ("trade_date", "open", "high", "low", "close", "volume")
bars = {s: [dict(zip(keys, r)) for r in rows] for s, rows in fx["bars"].items()}
gate_rows = [{"d": d, "ret": r} for d, r in fx["gate"]]

m = sb._s642_member(bars, gate_rows, fx["meta"]["signal_to"],
                    d_from=fx["meta"]["signal_from"], known_to=fx["meta"]["segment"][1])
nav = m["nav"]
print("nav n:", len(nav), "first:", min(nav), "last:", max(nav))
print("known_to:", m["known_to"], "reason:", m["reason"])

exp = {}
for d, v in fx["expected"]:
    exp[dt.date.fromisoformat(d)] = float(v)
seg = fx["meta"]["segment"]
seg0 = dt.date.fromisoformat(seg[0])
seg1 = dt.date.fromisoformat(seg[1])
in_nav = [d for d in exp if d in nav]
print("expected days:", len(exp), "present in nav:", len(in_nav))
print("nav covers seg:", sum(1 for d in nav if seg0 <= d <= seg1))

base_day = seg0 - dt.timedelta(days=1)
base = nav.get(base_day)
print("base day", base_day, "nav:", base)
raw = max(((d, nav[d] - exp[d]) for d in in_nav), key=lambda x: abs(x[1]))
print("no-rebase max abs diff:", raw[1], "at", raw[0])
rel = max(((d, abs(nav[d] - exp[d]) / max(1.0, abs(exp[d]))) for d in in_nav), key=lambda x: x[1])
print("no-rebase max rel diff:", rel[1], "at", rel[0])
print("nav[seg0]:", nav.get(seg0), "expected[seg0]:", exp.get(seg0))
print("rets keys sample:", sorted(m["rets"])[:2], "last:", sorted(m["rets"])[-1] if m["rets"] else None)
