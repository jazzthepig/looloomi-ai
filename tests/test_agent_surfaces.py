"""12-07(前端升级 P0):agent 读到的门面必须和代码说同一件事。

实测(12-07):/robots.txt 与 /.well-known/agent-card.json(A2A 现行路径)在 Pages 上都回落成首页 HTML、状态 200;
agent 卡写着 23 个工具、84 个资产,llms.txt 写着 34 个工具 —— 源码里注册的是 42 个,最该先读的 get_design /
get_layer0 / get_proof 一个都没列。这些文件是给机器读的,所以由测试守:工具名单从 MCP 源码现取,不手抄。
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PUB = ROOT / "dashboard" / "public"
CARDS = (ROOT / ".well-known" / "agent.json", PUB / ".well-known" / "agent.json", PUB / ".well-known" / "agent-card.json")


def mcp_tools() -> list[str]:
    """MCP 源码里注册的工具名:`@mcp.tool(name="…")` 取 name,`@mcp.tool()` 取函数名。"""
    src = (ROOT / "src" / "mcp" / "cometcloud_mcp.py").read_text(encoding="utf-8")
    out = []
    for m in re.finditer(r"@mcp\.tool\((.*?)\)\s*\n\s*async def (\w+)", src, re.S):
        n = re.match(r'\s*name="([a-z0-9_]+)"', m.group(1))
        out.append(n.group(1) if n else m.group(2))
    return out


def test_tool_names_are_unique_and_found():
    t = mcp_tools()
    assert len(t) == len(set(t)) and len(t) >= 40, t
    assert {"cometcloud_get_design", "cometcloud_get_layer0", "cometcloud_get_proof"} <= set(t)


def test_three_card_copies_are_identical():
    """FastAPI 源站读根目录那份,Pages 发 public 那两份(agent.json 旧路径、agent-card.json 现行路径)。"""
    texts = {p.read_text(encoding="utf-8") for p in CARDS}
    assert len(texts) == 1, "三份 agent 卡不一致 —— 改一份要改三份"


def test_card_lists_every_registered_tool():
    card = json.loads(CARDS[0].read_text(encoding="utf-8"))
    tools = mcp_tools()
    assert sorted(card["mcp"]["tools"]) == sorted(tools)
    assert card["mcp"]["tool_count"] == len(tools)
    assert card["a2a"]["discovery"].endswith("/.well-known/agent-card.json")
    assert "84 assets" not in card["description"] and "assets" not in card["capabilities"]["cis_scoring"]


def test_llms_txt_lists_every_registered_tool_with_the_right_count():
    text = (PUB / "llms.txt").read_text(encoding="utf-8")
    tools = mcp_tools()
    listed = set(re.findall(r"`(cometcloud_[a-z0-9_]+)`", text))
    assert set(tools) <= listed, sorted(set(tools) - listed)
    assert listed <= set(tools), f"llms.txt 列了源码里没有的工具:{sorted(listed - set(tools))}"
    n = int(re.search(r"## MCP Tools \((\d+) available\)", text).group(1))
    assert n == len(tools), (n, len(tools))
    start = text.index("### Start here")
    assert text.index("cometcloud_get_design", start) < text.index("cometcloud_get_layer0", start) \
        < text.index("cometcloud_get_proof", start), "思考路径的顺序:design → layer0 → proof"


def test_robots_txt_is_a_real_file():
    t = (PUB / "robots.txt").read_text(encoding="utf-8")
    assert "<html" not in t.lower() and "User-agent: *" in t
    assert "Content-Signal:" in t and "ai-input=yes" in t
    assert "Disallow: /internal/" in t
    assert not re.search(r"^Disallow:\s*/\s*$", t, re.M), "不许整站禁止"
    assert "Sitemap: https://looloomi.ai/sitemap.xml" in t


def test_sitemap_lists_only_pages_that_exist():
    """Pages 去掉 .html:/today → today.html 必须是构建入口;/privacy、/llms.txt 是 public 里的文件。"""
    xml = (PUB / "sitemap.xml").read_text(encoding="utf-8")
    vite = (ROOT / "dashboard" / "vite.config.js").read_text(encoding="utf-8")
    built = set(re.findall(r"resolve\(__dirname,\s*'([\w\-]+)\.html'\)", vite))
    for loc in re.findall(r"<loc>https://looloomi\.ai(/[^<]*)</loc>", xml):
        name = loc.strip("/")
        if not name:
            continue
        ok = name in built or (PUB / name).is_file() or (PUB / f"{name}.html").is_file()
        assert ok, f"sitemap 里的 {loc} 不是构建入口也不是 public 文件"


def test_origin_serves_the_card_at_both_paths():
    src = (ROOT / "src" / "api" / "main.py").read_text(encoding="utf-8")
    assert '@app.get("/.well-known/agent.json"' in src and '@app.get("/.well-known/agent-card.json"' in src


if __name__ == "__main__":
    import inspect as _inspect
    print("── agent 门面:卡、llms.txt、robots、sitemap 与源码一致 ──")
    for _name, _fn in list(globals().items()):
        if _name.startswith("test_") and callable(_fn) and not list(_inspect.signature(_fn).parameters):
            _fn()
            print("  ✓ " + _name)
    print("\n✅ passed")
