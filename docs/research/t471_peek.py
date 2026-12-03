import json

d = json.load(open('/Users/sbb/Projects/looloomi-ai/docs/research/s962_results.json'))
print("top keys:", list(d.keys()))
for k, v in d.items():
    if k not in ("calibration", "today"):
        print("  ", k, "=", v)
print("--- calibration cells ---")
for k, v in d["calibration"].items():
    print(k, {kk: vv for kk, vv in v.items() if kk != "reliability"})
print("--- today ---")
print(json.dumps(d.get("today"), ensure_ascii=False)[:900])
