import json

rb = json.load(open('/Users/sbb/Projects/looloomi-ai-lane-b/docs/research/t471_rebuild.json'))
ck = json.load(open('/Users/sbb/Projects/looloomi-ai-lane-b/docs/research/t471_checks.json'))

print("sha", rb["state_prob_sha256"][:16], "| vector_days", rb["vector_days"], "| last", rb["last_vector_date"])
print("levels:", json.dumps(rb["level_span"], ensure_ascii=False))
print("--- per cell: mine vs ref ---")
for k, v in rb["vs_ref"].items():
    print(f'{k:22s} bss {v["bss"][0]:>8} vs {v["bss"][1]:>8}  d={v["bss_delta"]:+.4f}  n {v["n"][0]}/{v["n"][1]}  '
          f'ci {v["ci90"][0]} vs {v["ci90"][1]}  br {v["base_rate"][0]} vs {v["base_rate"][1]}  '
          f'bsk {v["bs_knn"][0]} vs {v["bs_knn"][1]}  bsu {v["bs_unc"][0]} vs {v["bs_unc"][1]}')
print("gate", rb["gate"], "ref", rb["ref_gate"])
print("--- neighbor age / segs ---")
for k, v in ck["check_bc"].items():
    a = v["neighbor_age_days"]
    print(f'{k:22s} segs med {v["segs_median"]:>3} (min {v["segs_min"]}, max {v["segs_max"]})  '
          f'age med {a["median_of_medians"]:>6.0f}d  max {a["median_max"]:>5}d  within365 {a["median_within_365d"]}/150  '
          f'bss_coded {v["bss_coded_baseline"]["bss"]:>8}  bss_raw {v["bss_with_raw_p_no_shrink"]["bss"]:>8}  '
          f'bss_honest_unc {v["bss_with_honest_p_unc"]["bss"]:>8}  '
          f'raw_ci {v["bss_with_raw_p_no_shrink"]["bss_ci90"]}')
print("--- contamination arms ---")
print(json.dumps(ck["contamination"]["by_arm"], ensure_ascii=False, indent=1))
print("--- contamination cells ---")
print(json.dumps(ck["contamination"]["cells"], ensure_ascii=False, indent=1)[:1200])
