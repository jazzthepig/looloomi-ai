"""⓪ 台(scripts/zero_desk.py):Claude 准备草稿,Jazz 在本机页面手打确认才签;别的网站、别的 Host、没有密钥都签不了。"""
from __future__ import annotations

import importlib.util
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location("zero_desk", Path(__file__).resolve().parents[1] / "scripts" / "zero_desk.py")
Z = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(Z)

GOOD = {"state": "off", "confirm": "off", "conviction": "2", "battlefield": "hype, uni", "close": "", "days": "7",
        "note": "流动性在转向"}


def test_a_good_form_becomes_the_same_body_regime_call_sends():
    call, why = Z.validate_call(GOOD)
    assert why == [] and call == {"state": "off", "conviction": 2, "days": 7, "battlefield": ["HYPE", "UNI"], "close": [],
                                  "note": "流动性在转向"}


@pytest.mark.parametrize("patch,needle", [
    ({"confirm": ""}, "确认词"), ({"confirm": "on"}, "确认词"), ({"state": "buy", "confirm": "buy"}, "状态"),
    ({"conviction": "5"}, "档位"), ({"days": "90"}, "到期"), ({"battlefield": "HYPE,../etc"}, "不像币名"),
    ({"note": ""}, "为什么"), ({"note": "x" * 501}, "500"),
])
def test_each_bad_field_is_refused_with_its_reason(patch, needle):
    call, why = Z.validate_call({**GOOD, **patch})
    assert call is None and any(needle in w for w in why), why


def test_only_local_hosts_are_accepted():
    assert Z.host_ok("127.0.0.1:8737", 8737) and Z.host_ok("localhost:8737", 8737)
    for h in ("evil.example:8737", "127.0.0.1:9999", "", None, "127.0.0.1.evil.example:8737"):
        assert not Z.host_ok(h, 8737), h


def test_the_signature_never_reaches_the_screen():
    assert Z.strip_sig({"call": {"state": "on", "signed": "x", "sig": "y"}, "j": [{"sig": 1, "a": 2}]}) == {"call": {"state": "on"}, "j": [{"a": 2}]}


@pytest.fixture()
def desk(tmp_path):
    draft, audit = tmp_path / "draft.json", tmp_path / "audit.jsonl"
    draft.write_text(json.dumps({"state": "flat", "conviction": 1, "note": "草稿理由", "prepared_by": "claude", "battlefield": ["BTC"]}), encoding="utf-8")
    posted, key = [], {"have": True}
    srv = Z.make_server(0, signer=lambda b: {**b, "signed": "S", "sig": "G"}, poster=lambda b: posted.append(b) or {"call": b},
                        status_fn=lambda: {"next_cycle": {"call": {"state": "on", "sig": "secret"}}}, today_fn=lambda: {"governing": "x"},
                        has_key=lambda: key["have"], draft_path=draft, audit_path=audit, token="T0K")
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv.server_address[1], posted, key, draft, audit
    srv.shutdown()


def _req(port, path, *, body=None, token="T0K", host=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method="POST" if body is not None else "GET",
                                 data=json.dumps(body).encode() if body is not None else None)
    if token:
        req.add_header("X-Desk-Token", token)
    if host:
        req.add_header("Host", host)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def test_the_page_carries_the_draft_and_the_token(desk):
    port, *_ = desk
    code, page = _req(port, "/", token=None)
    assert code == 200 and "T0K" in page and "草稿理由" in page and "claude" in page and 'value="flat" selected' in page


def test_status_needs_the_token_and_hides_signatures(desk):
    port, *_ = desk
    assert _req(port, "/api/status", token=None)[0] == 403
    code, body = _req(port, "/api/status")
    assert code == 200 and "secret" not in body and '"state": "on"' in body


def test_signing_needs_token_local_host_confirm_and_a_key(desk):
    port, posted, key, draft, audit = desk
    assert _req(port, "/api/sign", body=GOOD, token="wrong")[0] == 403
    assert _req(port, "/api/sign", body=GOOD, host="evil.example")[0] == 403
    assert _req(port, "/api/sign", body={**GOOD, "confirm": "on"})[0] == 400
    key["have"] = False
    code, body = _req(port, "/api/sign", body=GOOD)
    assert code == 409 and "keygen" in body and posted == []
    key["have"] = True
    code, body = _req(port, "/api/sign", body=GOOD)
    assert code == 200 and len(posted) == 1 and posted[0]["sig"] == "G" and posted[0]["state"] == "off"
    assert "\"sig\"" not in body, "回给页面的结果里不带签名"
    assert not draft.exists() and list(draft.parent.glob("draft.signed-*.json")), "签完草稿归档,不会被签第二次"
    line = json.loads(audit.read_text(encoding="utf-8").splitlines()[-1])
    assert line["call"]["state"] == "off" and not {"sig", "signed"} & set(line["call"]), "审计行里不带签名"


def test_there_is_no_machine_endpoint_that_signs_without_the_page():
    """agent 不签:签名只有一个入口 /api/sign,它要页面里的口令和手打的确认词;模块里没有别的提交路径。"""
    src = (Path(__file__).resolve().parents[1] / "scripts" / "zero_desk.py").read_text(encoding="utf-8")
    assert src.count("def do_POST") == 1 and src.count('"/api/sign"') == 2
    assert "127.0.0.1" in src and "0.0.0.0" not in src
