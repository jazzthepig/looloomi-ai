"""思维路径走 MCP(Jazz 12-01):设计内核是一份、三处同源(文件 / API / MCP),⓪ 案卷只描述、读不到就说读不到。"""
from __future__ import annotations

import asyncio
import datetime as dt
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

KERNEL = ROOT / "docs" / "DESIGN_KERNEL.md"
MCP = ROOT / "src" / "mcp" / "cometcloud_mcp.py"


def test_kernel_is_short_has_problem_zero_and_names_the_path():
    t = KERNEL.read_text(encoding="utf-8")
    assert len(t) <= 5000, f"设计内核 {len(t)} 字符 —— 它是每一次思考的第一步,要短到每次都读得完"
    for must in ("问题 0", "0a.", "0b.", "0c.", "一个组合", "大象无形", "名册外的账不是组合"):
        assert must in t, must
    from src.api.routers.agent import THINKING_PATH
    tools = set(re.findall(r'name="(cometcloud_[a-z_0-9]+)"', MCP.read_text(encoding="utf-8")))
    assert set(THINKING_PATH) <= tools, f"思维路径里有 MCP 没有的工具:{set(THINKING_PATH) - tools}"
    assert all(n in t for n in THINKING_PATH)
    for banned in ("Railway", "FastAPI", "Mac Mini", "Ollama", "Supabase", "BUY", "SELL"):
        assert banned not in t, banned                    # 对外原样提供:不出现内部设施与买卖字样


def test_api_serves_the_file_verbatim():
    from src.api.routers import agent
    body = asyncio.run(agent.design_kernel())
    assert body["markdown"] == KERNEL.read_text(encoding="utf-8") and body["thinking_path"][0] == "cometcloud_get_design"


def test_layer0_case_file_describes_and_says_what_it_could_not_read():
    from src.data.state.layer0_case import case_file, ret_over
    today = dt.date(2026, 12, 1)
    rows = [(f"2026-{m:02d}-{d:02d}", float(i + 1)) for i, (m, d) in enumerate([(8, 31), (9, 15), (11, 30)])]
    assert abs(ret_over(rows, "2026-11-30") - (3 / 1 - 1)) < 1e-12
    state = {"dist_200": [{"d": "2026-11-29", "value": -0.17}], "vratio_30_180": [{"d": "2026-11-29", "value": 1.4}],
             "stable_supply_30d": [{"d": "2026-11-29", "value": -0.01}], "taker_buy_share_30d": [{"d": "2026-11-29", "value": 0.48}]}
    styles = {"majors": [("2026-08-30", 100.0), ("2026-11-29", 80.0)], "top_l1": [("2026-08-30", 100.0), ("2026-11-29", 60.0)],
              "second_l1_l2": [("2026-08-30", 100.0), ("2026-11-29", 50.0)]}
    legs = {"crypto_core": [("2026-08-28", 1.0), ("2026-11-27", 0.7)], "global_equities": [("2026-08-28", 1.0), ("2026-11-27", 1.05)],
            "gold": [("2026-08-28", 1.0), ("2026-11-27", 0.95)]}
    out = case_file(state, styles, legs, [], today)
    assert out["weather"]["state"] == "down_hot" and out["liquidity"]["state"] == "outflow"
    assert out["crypto_style"]["state"] == "majors_lead" and out["cross_asset"]["leader"] == "global_equities"
    assert out["checklist"]["state"] is None and out["missing"] == ["checklist"]       # 清单还没首行 ⇒ 说出来,不猜
    old = {k: [{"d": "2026-10-01", "value": v[0]["value"]}] for k, v in state.items()}
    assert case_file(old, styles, legs, [], today)["weather"]["state"] is None             # 读数太旧 ⇒ 不给状态
