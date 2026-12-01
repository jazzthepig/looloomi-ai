"""S-930:现行规则只有一份,研究脚本必须声明它用了哪些、改了哪一条。

起因(2026-11-27):S-926 → S-929 连续四轮模拟都由 Jazz 指出不合标准 —— 空单定稿只在卡的备注里,
教义里留着被取代的写法,每个研究脚本自己重写一遍口径,预注册只核对自己的预测、从不核对现行规则。
这里钉住三件:
  1. `docs/RULEBOOK.md` 的机器可读块 == `src/data/evaluation/house_rules.py`(文档与代码说同一件事)。
  2. 生产里形态 #1 的口径从 `house_rules` 来(`setup_watch` 不再自己写常量)。
  3. 新研究脚本(`docs/research/s929_*.py` 起)在模块顶层声明 `HOUSE_RULES`:
     `{"layer": …, "ruler": …, "uses": [现行规则集名…], "varies": {改了哪条: "S-编号 + 为什么"}}`;
     `uses` 里的名字必须是 `house_rules.RULE_SETS` 里有的,`varies` 的每一条都要带 S-编号。
"""
from __future__ import annotations

import ast
import datetime as dt
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.evaluation import house_rules as H  # noqa: E402

RULEBOOK = ROOT / "docs" / "RULEBOOK.md"
FIRST_DECLARED = 929          # 这个编号起的研究脚本必须声明


def _parse(v: str):
    v = v.strip()
    if v == "None":
        return None
    if v in ("True", "False"):
        return v == "True"
    if "," in v:
        return tuple(float(x) for x in v.split(","))
    return float(v) if "." in v or v.startswith("-") else int(v)


def _rulebook_block() -> dict:
    text = RULEBOOK.read_text(encoding="utf-8")
    m = re.search(r"```house_rules\n(.*?)```", text, flags=re.S)
    assert m, "RULEBOOK.md 里找不到 ```house_rules 机器可读块"
    out = {}
    for line in m.group(1).strip().splitlines():
        k, v = line.split("=", 1)
        out[k.strip()] = _parse(v)
    return out


def _flat() -> dict:
    out = {}
    for name, rs in H.RULE_SETS.items():
        for k, v in rs.items():
            out[f"{name}.{k}"] = tuple(float(x) for x in v) if isinstance(v, tuple) else v
    return out


def test_rulebook_and_code_say_the_same_thing():
    doc, code = _rulebook_block(), _flat()
    assert set(doc) == set(code), f"只在文档里:{sorted(set(doc) - set(code))};只在代码里:{sorted(set(code) - set(doc))}"
    bad = {k: (doc[k], code[k]) for k in code if doc[k] != code[k]}
    assert not bad, f"RULEBOOK 与 house_rules 不一致(文档, 代码):{bad}"


def test_setup_watch_reads_the_house_rules():
    from src.data.evaluation import setup_watch as S
    assert (S.LOOKBACK, S.STOP_ABOVE, S.STOP_CAP, S.HORIZON_D) == (H.T370["lookback"], H.T370["stop_above"], H.T370["stop_cap"], H.T370["horizon_d"])
    src = (ROOT / "src/data/evaluation/setup_watch.py").read_text(encoding="utf-8")
    assert "from src.data.evaluation.house_rules import" in src, "setup_watch 要从 house_rules 取口径,不要自己写常量"


def _declaration(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "HOUSE_RULES" for t in node.targets):
            return ast.literal_eval(node.value)
    return None


def _new_scripts() -> list[Path]:
    out = []
    for p in sorted((ROOT / "docs" / "research").glob("s*.py")):
        m = re.match(r"s(\d+)_", p.name)
        if m and int(m.group(1)) >= FIRST_DECLARED:
            out.append(p)
    return out


#: 研究前三问第 3 问:每份新研究脚本逐条回答碰没碰到这几条裁定(RULEBOOK「研究前三问」)。
#: 11-30 加:S-947 只答了前两问,把一个单信号、条件一到就整条腿进出的机械规则当成了「乘浪」去检验 ——
#: Jazz:「也是傻瓜交易吧?应该也满足不了我们自己的标准」。第 3 问以前只写在文档里,所以被跳过了;现在 CI 查。
RULINGS = ("① 只做多现货", "条件 = 盯不是单", "空单是票、要 ⓪ 签名", "不提前止盈")
RULINGS_FROM = 948
#: 12-01:回本时间的比较只此一份(`house_rules.luw_le`);s950 起的研究脚本必须用它。
LUW_FROM = 950
#: 12-01(Jazz「200 日线是红旗线 … 最长就看 60 日」+ T-460):s956 起申报每个回看窗口的作用,水下天数只用 `house_rules.underwater`。
CYCLE_FROM = 956


def _problems(p: Path) -> list[str]:
    d = _declaration(p)
    if not isinstance(d, dict):
        return [f"{p.name}:模块顶层没有 HOUSE_RULES 声明"]
    missing = [k for k in ("layer", "ruler", "uses", "varies") if k not in d]
    if missing:
        return [f"{p.name}:HOUSE_RULES 缺 {missing}"]
    out = []
    unknown = [u for u in d["uses"] if u not in H.RULE_SETS and u != "none"]
    if unknown:
        out.append(f"{p.name}:uses 里有不认识的规则集 {unknown}(现有 {sorted(H.RULE_SETS)})")
    no_ref = [k for k, why in d["varies"].items() if not re.search(r"S-\d+", str(why))]
    if no_ref:
        out.append(f"{p.name}:varies 里这几条没写 S-编号:{no_ref}")
    m = re.match(r"s(\d+)_", p.name)
    if m and int(m.group(1)) >= LUW_FROM:
        src = p.read_text(encoding="utf-8")
        if re.search(r"def\s+luw_le\b", src) or (re.search(r"\bluw_le\(", src) and not re.search(r"house_rules\b[^\n]*\bluw_le\b|\bH\.luw_le\(", src)):
            out.append(f"{p.name}:回本时间的比较要用 `house_rules.luw_le`(唯一实现,RULEBOOK「尺」),不要自己写或借别的脚本的")
    if m and int(m.group(1)) >= CYCLE_FROM:
        src = p.read_text(encoding="utf-8")
        if "lookbacks" not in d:
            out.append(f"{p.name}:HOUSE_RULES 缺 lookbacks —— 逐个申报回看窗口 {{名字: (天数, 作用)}}(RULEBOOK「周期口径」)")
        else:
            out += [f"{p.name}:{x}" for x in H.lookback_problems(d["lookbacks"])]
        if re.search(r"def\s+(underwater|max_underwater|uw)\b", src):
            out.append(f"{p.name}:水下天数要用 `house_rules.underwater`(唯一实现),不要自己写")
    if m and int(m.group(1)) >= RULINGS_FROM:
        r = d.get("rulings")
        unanswered = [k for k in RULINGS if not isinstance(r, dict) or not str(r.get(k, "")).strip()]
        if unanswered:
            out.append(f"{p.name}:HOUSE_RULES['rulings'] 没逐条回答研究前三问第 3 问:{unanswered}"
                       "(碰到 ⇒ 先停,问 Jazz 或改设计;没碰到也要写一句为什么)")
    return out


def test_new_research_scripts_declare_which_rules_they_use_and_vary():
    problems = [x for p in _new_scripts() for x in _problems(p)]
    assert not problems, "\n".join(problems)


def test_the_rulings_check_bites():
    """第 3 问的检查要会咬人:s948 起没答 rulings 的脚本必须被挑出来;s947 及以前不追溯。"""
    import tempfile
    body = 'HOUSE_RULES = {"layer": "③", "ruler": "账户回本时间", "uses": ["EXPOSURE"], "varies": {"x": "S-948"}}\n'
    with tempfile.TemporaryDirectory() as td:
        new, old = Path(td) / "s948_x.py", Path(td) / "s947_x.py"
        new.write_text(body, encoding="utf-8")
        old.write_text(body, encoding="utf-8")
        assert any("rulings" in x for x in _problems(new)) and not _problems(old)
        ok = body.replace('"varies"', '"rulings": ' + repr({k: "没碰到:只描述" for k in RULINGS}) + ', "varies"')
        new.write_text(ok, encoding="utf-8")
        assert _problems(new) == []


def test_the_declaration_check_bites():
    """守卫自己要会咬人:一份没有声明的脚本必须被挑出来(S-294 的教训:只看调用方、不看被调方的守卫)。"""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "s999_x.py"
        p.write_text('"""x"""\nX = 1\n', encoding="utf-8")
        assert _declaration(p) is None
        p.write_text('HOUSE_RULES = {"layer": "③", "ruler": "账户回本时间", "uses": ["T370"], "varies": {"管法": "无编号"}}\n', encoding="utf-8")
        d = _declaration(p)
        assert d and not re.search(r"S-\d+", d["varies"]["管法"])


def test_recovery_time_ruler_reads_censored_spells_as_lower_bounds():
    """回本时间的比较(12-01 统一):窗口末还在水下 ⇒ 天数是下界;判不了就说不可评,不猜。"""
    done = lambda n: {"days": n, "censored_from": None}            # noqa: E731
    open_ = lambda n, p="2025-10-06": {"days": n, "censored_from": p}  # noqa: E731
    assert H.luw_le(done(200), done(300)) is True and H.luw_le(done(300), done(200)) is False
    assert H.luw_le(done(200), open_(300)) is True                  # b 只会更长
    assert H.luw_le(done(300), open_(200)) is None                  # b 还没回本,谁长未定
    assert H.luw_le(open_(300), done(200)) is False                 # a 已经比 b 长,而且还在涨
    assert H.luw_le(open_(100), done(200)) is None                  # S-940 的写法会判 True —— 偏乐观
    assert H.luw_le(open_(846, "2021-09-06"), open_(846, "2021-09-06")) is None   # 同一高点截断(S-946 w2)
    assert H.luw_le(open_(500, "2021-11-08"), open_(400, "2022-01-01")) is None


def test_underwater_marks_every_open_spell_as_censored():
    """T-460:窗口末还在水下 ⇒ 不论末段长短都标截断(s954 / s955 的写法在末段较短时漏标,luw_le 因此判出了不该有的 False)。"""
    pts = [("2025-01-01", 0.0), ("2025-02-01", 1.0), ("2025-12-28", 0.5), ("2025-12-29", 1.2), ("2026-10-07", 37.8), ("2026-11-30", 36.3)]
    u = H.underwater(pts)
    assert u == {"days": (dt.date(2025, 12, 29) - dt.date(2025, 2, 1)).days, "censored_from": "2026-10-07"}
    assert H.underwater(pts[:4]) == {"days": 331, "censored_from": None}
    assert H.underwater([("2025-01-31", 1.0), ("2025-02-28", 0.9)], end="2025-06-30") == {"days": 150, "censored_from": "2025-01-31"}
    assert H.luw_le(H.underwater(pts), {"days": 373, "censored_from": "2025-11-22"}) is None     # S-954 永续:应为不可评


def test_cycle_lookbacks_check_bites():
    """周期口径要会咬人:> 60 天的窗口拿来进场 / 加仓 / 拦着不减 ⇒ 挑出来;做红旗(挡 / 减 / 提示)⇒ 放行;s955 及以前不追溯。"""
    import tempfile
    assert H.lookback_problems({"sma200": (200, "veto"), "hh40": (40, "enter"), "dd365": (365, "data_gate")}) == []
    assert H.lookback_problems({"sma200": (200, "enter")}) and H.lookback_problems({"slow": (200, "hold")})
    assert H.lookback_problems({"m90": (90, "tilt")}) and H.lookback_problems({"x": 60})
    head = 'HOUSE_RULES = {"layer": "pod", "ruler": "回本时间", "uses": ["CYCLE"], "rulings": ' + repr({k: "没碰到" for k in RULINGS}) + ', "varies": {"x": "S-956"}'
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "s956_x.py"
        p.write_text(head + "}\n", encoding="utf-8")
        assert any("lookbacks" in x for x in _problems(p))
        p.write_text(head + ', "lookbacks": {"sma200": (200, "enter")}}\n', encoding="utf-8")
        assert any("红旗线" in x for x in _problems(p))
        p.write_text(head + ', "lookbacks": {"sma200": (200, "veto"), "r60": (60, "enter")}}\n', encoding="utf-8")
        assert _problems(p) == []
        p.write_text(head + ', "lookbacks": {"r60": (60, "enter")}}\ndef underwater(x):\n    return x\n', encoding="utf-8")
        assert any("underwater" in x for x in _problems(p))
        old = Path(td) / "s955_x.py"
        old.write_text(head + "}\n", encoding="utf-8")
        assert not any("lookbacks" in x for x in _problems(old))


def test_new_scripts_must_use_the_one_recovery_time_ruler():
    import tempfile
    head = 'HOUSE_RULES = {"layer": "③", "ruler": "回本时间", "uses": ["EXPOSURE"], "rulings": ' + repr({k: "没碰到" for k in RULINGS}) + ', "varies": {"x": "S-949"}}\n'
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "s950_x.py"
        p.write_text(head + "import s940_multi_asset as B\nj = B.luw_le(a, b)\n", encoding="utf-8")
        assert any("luw_le" in x for x in _problems(p))
        p.write_text(head + "from src.data.evaluation.house_rules import EXPOSURE, luw_le\nj = luw_le(a, b)\n", encoding="utf-8")
        assert _problems(p) == []
        old = Path(td) / "s949_x.py"
        old.write_text(head + "import s940_multi_asset as B\nj = B.luw_le(a, b)\n", encoding="utf-8")
        assert not any("luw_le" in x for x in _problems(old))   # 不追溯
