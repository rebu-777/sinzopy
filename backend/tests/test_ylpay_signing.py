"""Unit tests for the YLpay signing scheme (verified against the official Node.js reference)."""
import sys

sys.path.insert(0, "/app/backend")

from gateways import YLPayGateway, stable_json, yl_sign  # noqa: E402


def test_stable_json_cleans_and_sorts():
    assert stable_json({"merchantOrderNo": "MP001", "amount": "500.00", "currency": "INR", "utr": None}) == \
        '{"amount":"500.00","currency":"INR","merchantOrderNo":"MP001"}'


def test_keeps_zero_and_false():
    assert stable_json({"b": 0, "a": False, "c": "0", "d": " "}) == '{"a":false,"b":0,"c":"0"}'


def test_signature_matches_node_reference():
    payload = {"merchantOrderNo": "MP001", "amount": "500.00", "currency": "INR", "utr": None, "attach": " ",
               "n": {"b": 2, "a": [1, None, "x"]}, "ok": False, "z": 0, "name": "Ünï"}
    sig = yl_sign("POST", "/open/mc/merchantPayin/create", "M1", "1700000000", "abcdefghijklmnop1234", payload, "KEY")
    assert sig == "c63c39b8096d82fa1b0fae956a43a0fec541555a906735cc7556ad34967284ee"


def test_webhook_verification_rejects_tampering():
    import time
    gw = YLPayGateway({"merchant_no": "M1", "api_key": "KEY", "base_url": "https://x"})
    payload = {"merchantOrderNo": "PI1", "status": "SUCCESS", "amount": "10.00", "currency": "INR"}
    ts, nonce = str(int(time.time())), "n" * 20
    sig = yl_sign("POST", "/api/webhooks/gateway-1", "M1", ts, nonce, payload, "KEY")
    h = {"x-merchant-no": "M1", "x-timestamp": ts, "x-nonce": nonce, "x-sign-version": "v2", "x-sign": sig}
    assert gw.verify_webhook("POST", "/api/webhooks/gateway-1", h, payload)[0]
    assert not gw.verify_webhook("POST", "/api/webhooks/gateway-1", h, {**payload, "amount": "99.00"})[0]
    assert not gw.verify_webhook("POST", "/api/webhooks/gateway-1", {**h, "x-timestamp": "1"}, payload)[0]


def test_astropay_sign_and_webhook():
    import hashlib
    from gateways import AstroPayGateway, ap_sign
    p = {"orderId": "ORD-1001", "amount": "500.0000", "commission": "35.0000", "status": "10", "utr": "437558231943"}
    raw = "amount=500.0000&commission=35.0000&orderId=ORD-1001&status=10&utr=437558231943&secret=Sk_test_9f8e7d6c"
    assert ap_sign(p, "Sk_test_9f8e7d6c") == hashlib.md5(raw.encode()).hexdigest().upper()
    assert ap_sign({**p, "utr": ""}, "k") == ap_sign({k: v for k, v in p.items() if k != "utr"}, "k")
    gw = AstroPayGateway({"merchant_no": "m", "api_key": "Sk_test_9f8e7d6c", "base_url": "https://x"})
    good = {**p, "remark": "", "sign": ap_sign(p, "Sk_test_9f8e7d6c")}
    assert gw.verify_webhook("POST", "/", {}, good) == (True, "ok")
    assert gw.verify_webhook("POST", "/", {}, {**good, "status": "9"})[0] is False
    assert gw.verify_webhook("POST", "/", {}, p)[0] is False
    assert gw.map_status("payout", "1") == "PROCESSING" and gw.map_status("payin", 10) == "SUCCESS"


def test_silkpay_signatures_match_docs():
    from gateways import SilkPayGateway, sp_sign
    s = "example-secret"
    assert sp_sign(s, "100.00", "DEMO-MID", "IN-1001", 1700000000000) == "14573d377aeca430c3d470611d220e63"
    assert sp_sign(s, "DEMO-MID", "OUT-1001", "100.00", 1700000000000) == "92ae54b29f4d76f320a2e6e837200d23"
    assert sp_sign(s, "DEMO-MID", "IN-1001", "100.00", 1700000000000) == "b5854357178fd7454b2c7800aee2c3a7"
    assert sp_sign(s, "DEMO-MID", "IN-1001", 1700000000000) == "5472abcea883ecce807255cb4e9938a5"
    assert sp_sign(s, "DEMO-MID", 1700000000500) == "51a772076fe5a6ef3c74ae49cfdde1b7"
    gw = SilkPayGateway({"merchant_no": "DEMO-MID", "api_key": s, "base_url": "https://x"})
    cb = {"mId": "DEMO-MID", "mOrderId": "PI-1", "payOrderId": "X", "amount": "100.00", "status": 1, "timestamp": 1700000000000}
    cb["sign"] = sp_sign(s, "100.00", "DEMO-MID", "PI-1", 1700000000000)
    assert gw.verify_webhook("POST", "/", {}, cb) == (True, "ok")
    assert gw.verify_webhook("POST", "/", {}, {**cb, "amount": "900.00"})[0] is False
    assert gw.verify_webhook("POST", "/", {}, {**cb, "mId": "OTHER"})[0] is False
    po = {**cb, "mOrderId": "PO-1", "sign": sp_sign(s, "DEMO-MID", "PO-1", "100.00", 1700000000000)}
    assert gw.verify_webhook("POST", "/", {}, po) == (True, "ok")
    assert gw.process_webhook(cb)["confirm_by_query"] is True
    assert gw.map_status("payin", 1) == "SUCCESS" and gw.map_status("payout", 1) == "PROCESSING" and gw.map_status("payout", 2) == "SUCCESS"
