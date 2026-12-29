"""CollaPay (api.collapay.cc) signing: lowercase MD5 over ASCII-sorted k=v joined by & plus &key=<secret>.

Standalone: `python backend/tests/test_collapay_signing.py`

The vendor publishes two checkable samples (the pay-in order and the pay-in callback pages). Both
are asserted here, so a change to the canonical string fails the test before it reaches a live order.
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateways import CollaPayGateway, GatewayError, collapay_sign  # noqa: E402

KEY = "abcdefg"
# vendor sample 1: POST /api/order body (pay-in create page)
DOC_ORDER = {"app_id": "123456", "out_trade_no": "202001016447", "notify_url": "http://my_notify_url",
             "amount": "100", "ip": "125.16.121.203", "phone": "9876543210", "name": "customer",
             "email": "abc@gmail.com", "sign": "52560e82fa2c854cf8570a05df2d0bef"}
# vendor sample 2: POST /api/order/replenish body (replenish page) — same rule, three fields
DOC_REPLENISH = {"app_id": "123456", "out_trade_no": "202001016447", "utr": "431223970603",
                 "sign": "aee10deeb2b6474a09e8b239e43691f8"}
# a pay-in callback as the platform posts it (form body, every non-empty field signed)
CALLBACK = {"trade_no": "IN565056672225993", "app_id": "123456", "out_trade_no": "202001016447",
            "trade_status": "1", "amount": "100.00", "real_amount": "100.00",
            "complete_time": "2026-01-01 12:00:00", "desc": "test", "utr": "123456789012"}
CALLBACK["sign"] = collapay_sign(CALLBACK, KEY)


def gateway(**over):
    creds = {"merchant_no": "123456", "api_key": KEY, "base_url": "https://api.collapay.cc",
             "sign_salt": "", "proxy_url": "", "callback_pub_key": "", "channel_no": "", "channel_no_payout": ""}
    creds.update(over)
    return CollaPayGateway(creds)


def _capture(gw, response, status_code=200):
    """Swap the HTTP client for a recorder at the transport layer, so headers and body are built
    by the real _call. Returns the captured [(url, json_body, headers)] list."""
    calls = []

    class FakeResponse:
        def __init__(self):
            self.status_code = status_code

        def json(self):
            if isinstance(response, Exception):
                raise response
            return response

    class FakeHttp:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, json=None, headers=None):
            calls.append((url, dict(json or {}), dict(headers or {})))
            return FakeResponse()

    gw._http = lambda: FakeHttp()
    return calls


def pytest_raises(exc_type):
    """This file runs without pytest on the server, so it carries its own minimal raises()."""

    class _Ctx:
        value = None

        def __enter__(self):
            return self

        def __exit__(self, et, ev, tb):
            if et is None:
                raise AssertionError(f"{exc_type.__name__} was not raised")
            if not issubclass(et, exc_type):
                return False
            self.value = ev
            return True

    return _Ctx()


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


# ------------------------------------------------------------------ signing

def test_documented_order_sample():
    assert collapay_sign(DOC_ORDER, KEY) == DOC_ORDER["sign"]


def test_documented_replenish_sample():
    assert collapay_sign(DOC_REPLENISH, KEY) == DOC_REPLENISH["sign"]


def test_rule_sort_skip_empty_null_and_sign():
    # keys ASCII-sorted, `sign`, null, "" and objects/arrays skipped, raw strings kept
    got = collapay_sign({"b": "2", "a": "1", "sign": "x", "empty": "", "none": None,
                         "obj": {"k": "v"}, "arr": ["x"], "c": 3}, "k")
    import hashlib
    assert got == hashlib.md5(b"a=1&b=2&c=3&key=k").hexdigest()


def test_rule_is_case_sensitive_and_lowercase_hex():
    sig = collapay_sign({"A": "1", "a": "2"}, "k")
    assert sig != collapay_sign({"a": "1"}, "k")
    assert len(sig) == 32 and sig == sig.lower() and all(c in "0123456789abcdef" for c in sig)


def test_secret_is_part_of_the_signature():
    assert collapay_sign({"a": "1"}, "k") != collapay_sign({"a": "1"}, "K")


# ------------------------------------------------------------------ transport

def test_call_posts_json_with_app_id_and_sign():
    gw = gateway()
    calls = _capture(gw, {"code": 200, "message": "OK", "data": {}})
    run(gw._call("/api/account", {}))
    url, body, headers = calls[0]
    assert url == "https://api.collapay.cc/api/account"
    assert body["app_id"] == "123456" and body["sign"] == collapay_sign({"app_id": "123456"}, KEY)
    assert headers["Content-Type"].startswith("application/json")


def test_base_url_trailing_slash_is_tolerated():
    gw = gateway(base_url="https://api.collapay.cc/")
    calls = _capture(gw, {"code": 200, "data": {}})
    run(gw._call("/api/account", {}))
    assert calls[0][0] == "https://api.collapay.cc/api/account"


def test_error_codes_become_gateway_errors():
    gw = gateway()
    _capture(gw, {"code": 1004, "message": "ip forbidden"})
    with pytest_raises(GatewayError) as c:
        run(gw._call("/api/account", {}))
    assert c.value.code == "1004" and "whitelist" in c.value.message and not c.value.transient


def test_bad_signature_message_is_explained():
    gw = gateway()
    _capture(gw, {"code": 400, "message": "签名错误"})
    with pytest_raises(GatewayError) as c:
        run(gw._call("/api/account", {}))
    assert "Merchant secret" in c.value.message and c.value.code == "400"


def test_system_exception_and_duplicate_are_transient():
    gw = gateway()
    _capture(gw, {"code": 500, "message": "系统异常"})
    with pytest_raises(GatewayError) as c:
        run(gw._call("/api/order", {}))
    assert c.value.transient and c.value.code == "500"
    _capture(gw, {"code": 3001, "message": "订单重复"})
    with pytest_raises(GatewayError) as c:
        run(gw._call("/api/order", {}))
    assert c.value.transient and c.value.code == "3001"


def test_not_found_code_is_kept_for_the_refresh_loop():
    gw = gateway()
    _capture(gw, {"code": 10400, "message": "订单不存在"})
    with pytest_raises(GatewayError) as c:
        run(gw.get_payout_status("PO1"))
    assert c.value.code in gw.not_found_codes and not c.value.transient


def test_non_json_body_is_reported():
    gw = gateway()
    _capture(gw, ValueError("no json"), status_code=502)
    with pytest_raises(GatewayError) as c:
        run(gw._call("/api/account", {}))
    assert c.value.transient and c.value.code == 502


# ------------------------------------------------------------------ pay-in

def test_payin_sends_derived_identity_and_returns_hosted_link():
    gw = gateway()
    calls = _capture(gw, {"code": 200, "message": "OK",
                          "data": {"type": "url", "url": "https://api.collapay.cc/api/payin/link/IN1",
                                   "upiLink": "upi://pay?pa=example@upi&am=100"}})
    out = run(gw.create_payin("PI1", "100", "INR", "https://games.sinzopy.com/api/webhooks/gateway-12", None,
                              {"name": "Real Person", "email": "real@user.com", "phone": "9999999999"}))
    body = calls[0][1]
    assert calls[0][0].endswith("/api/order") and body["out_trade_no"] == "PI1" and body["amount"] == "100"
    assert body["notify_url"].endswith("/api/webhooks/gateway-12") and body["ip"] == "0.0.0.0"
    assert body["name"] != "Real Person" and body["email"] != "real@user.com" and body["phone"] != "9999999999"
    assert body["sign"] == collapay_sign(body, KEY)
    assert out["pay_url"] == "https://api.collapay.cc/api/payin/link/IN1"
    assert out["payee_upi"] == "example@upi" and out["status"] == "INITIATED" and out["gateway_status"] == "-1"
    assert out["gateway_order_no"] is None  # the create response carries no trade_no


def test_payin_without_a_link_is_refused_by_the_caller():
    gw = gateway()
    _capture(gw, {"code": 200, "data": {"type": "url", "url": "javascript:alert(1)"}})
    out = run(gw.create_payin("PI2", "100", "INR", "https://x/cb", None))
    assert out["pay_url"] is None and out["payee_upi"] is None


def test_payin_query_maps_status_and_utr():
    gw = gateway()
    _capture(gw, {"code": 200, "data": {"trade_no": "IN9", "out_trade_no": "PI1", "trade_status": 1,
                                        "amount": "100.00", "real_amount": "100.00", "utr": "431223970603"}})
    out = run(gw.get_transaction_status("PI1"))
    assert out["status"] == "SUCCESS" and out["gateway_status"] == "1" and out["utr"] == "431223970603"
    assert out["gateway_order_no"] == "IN9" and out["amount"] == "100.00"


def test_query_for_a_different_order_is_rejected():
    gw = gateway()
    _capture(gw, {"code": 200, "data": {"out_trade_no": "OTHER", "trade_status": 1}})
    with pytest_raises(GatewayError) as c:
        run(gw.get_transaction_status("PI1"))
    assert c.value.transient


# ------------------------------------------------------------------ payout

def _payout_response(gw, over=None):
    d = {"trade_no": "PO1", "app_id": "123456", "out_trade_no": "PO1", "trade_status": -1, "amount": "100.00",
         "real_amount": "0.00", "desc": "", "complete_time": ""}
    d.update(over or {})
    d["sign"] = collapay_sign(d, KEY)
    return {"code": 200, "data": d}


BEN_BANK = {"id": "b1", "name": "Priya Sharma", "account_no": "123456789012", "ifsc": "hdfc0001234",
            "bank_name": "HDFC Bank", "mobile": "9876543210", "method": "BANK"}
BEN_UPI = {"id": "b2", "name": "Priya Sharma", "account_no": "priya@okaxis", "ifsc": "", "bank_name": "UPI",
           "mobile": "9876543210", "method": "UPI"}


def test_payout_bank_sends_ifsc_and_checks_data_signature():
    gw = gateway()
    calls = _capture(gw, _payout_response(gw))
    out = run(gw.create_payout("PO1", "100", "INR", BEN_BANK, "https://x/cb"))
    body = calls[0][1]
    assert calls[0][0].endswith("/api/payment")
    assert body["accountNumber"] == "123456789012" and body["ifsc"] == "HDFC0001234"
    assert body["accountName"] == "Priya Sharma" and body["bankName"] == "HDFC Bank" and body["amount"] == "100"
    assert body["sign"] == collapay_sign(body, KEY)
    assert out["gateway_order_no"] == "PO1" and out["gateway_status"] == "-1"


def test_payout_upi_has_no_ifsc():
    gw = gateway()
    calls = _capture(gw, _payout_response(gw))
    run(gw.create_payout("PO2", "100.00", "INR", BEN_UPI, None))
    body = calls[0][1]
    assert body["accountNumber"] == "priya@okaxis" and body["bankName"] == "UPI" and "ifsc" not in body


def test_payout_rejects_paise_before_any_http_call():
    gw = gateway()
    calls = _capture(gw, {"code": 200, "data": {}})
    with pytest_raises(GatewayError) as c:
        run(gw.create_payout("PO3", "100.10", "INR", BEN_BANK, None))
    assert "whole-rupee" in c.value.message and not calls


def test_payout_with_an_unsigned_or_tampered_response_is_not_trusted():
    gw = gateway()
    tampered = _payout_response(gw, {"trade_no": "PO9"})
    tampered["data"]["amount"] = "999.00"  # sign was computed over the original fields
    _capture(gw, tampered)
    with pytest_raises(GatewayError) as c:
        run(gw.create_payout("PO4", "100", "INR", BEN_BANK, None))
    assert c.value.transient and "signature" in c.value.message
    _capture(gw, {"code": 200, "data": {"trade_no": "PO9", "trade_status": -1}})
    with pytest_raises(GatewayError):
        run(gw.create_payout("PO4", "100", "INR", BEN_BANK, None))


def test_payout_query_reads_utr_and_failure_reason_from_message():
    gw = gateway()
    _capture(gw, {"code": 200, "data": {"trade_no": "PO1", "out_trade_no": "PO1", "trade_status": 1,
                                        "amount": "100.00", "real_amount": "100.00", "message": "123456789012"}})
    ok = run(gw.get_payout_status("PO1"))
    assert ok["status"] == "SUCCESS" and ok["utr"] == "123456789012" and "failure_reason" not in ok
    _capture(gw, {"code": 200, "data": {"trade_no": "PO1", "out_trade_no": "PO1", "trade_status": 2,
                                        "amount": "100.00", "real_amount": "0.00", "message": "Invalid IFSC"}})
    bad = run(gw.get_payout_status("PO1"))
    assert bad["status"] == "FAILED" and bad["failure_reason"] == "Invalid IFSC" and bad["utr"] is None
    _capture(gw, {"code": 200, "data": {"out_trade_no": "PO1", "trade_status": -1, "message": "-"}})
    mid = run(gw.get_payout_status("PO1"))
    assert mid["status"] == "PROCESSING" and "failure_reason" not in mid and mid["utr"] is None


# ------------------------------------------------------------------ status / webhook / balance

def test_status_tables():
    assert CollaPayGateway.map_status("payin", "1") == "SUCCESS"
    assert CollaPayGateway.map_status("payin", "-1") == "PENDING"
    assert CollaPayGateway.map_status("payin", "2") == "FAILED"
    assert CollaPayGateway.map_status("payout", "-1") == "PROCESSING"
    assert CollaPayGateway.map_status("payout", 2) == "FAILED"
    assert CollaPayGateway.map_status("payin", "9") is None


def test_webhook_signature_is_checked():
    gw = gateway()
    assert gw.verify_webhook("POST", "/api/webhooks/gateway-12", {}, CALLBACK) == (True, "ok")
    assert gw.verify_webhook("POST", "/", {}, dict(CALLBACK, amount="1.00"))[1] == "bad_signature"
    assert gw.verify_webhook("POST", "/", {}, dict(CALLBACK, app_id="999"))[1] == "merchant_mismatch"
    assert gw.verify_webhook("POST", "/", {}, {k: v for k, v in CALLBACK.items() if k != "sign"})[1] == "missing_signature"


def test_webhook_ack_is_plain_success():
    assert gateway().webhook_ack == "success"


def test_webhook_nonce_distinguishes_states():
    gw = gateway()
    a = gw.webhook_nonce({}, CALLBACK)
    b = gw.webhook_nonce({}, dict(CALLBACK, trade_status="2"))
    assert a == gw.webhook_nonce({}, dict(CALLBACK)) and a != b and "202001016447" in a


def test_process_webhook_infers_the_kind_from_the_order_prefix():
    gw = gateway()
    payin = gw.process_webhook(dict(CALLBACK))
    assert payin["status"] == "SUCCESS" and payin["utr"] == "123456789012" and payin["gateway_order_no"] == "IN565056672225993"
    payout = gw.process_webhook({"trade_no": "PO1", "out_trade_no": "PO1", "trade_status": "1", "amount": "100.00",
                                 "real_amount": "100.00", "message": "123456789012"})
    assert payout["status"] == "SUCCESS" and payout["utr"] == "123456789012"


def test_balance_reads_the_three_accounts():
    gw = gateway()
    calls = _capture(gw, {"code": 200, "data": {"account": "1000.00", "frozen_account": "200.00", "total_account": "1200.00"}})
    out = run(gw.get_balance())
    assert calls[0][0].endswith("/api/account")
    b = out["balances"][0]
    assert b["currency"] == "INR" and b["balance"] == "1200.00" and b["availableBalance"] == "1000.00"
    assert b["frozenBalance"] == "200.00"
    _capture(gw, {"code": 200, "data": {"account": "abc"}})
    with pytest_raises(GatewayError):
        run(gw.get_balance())


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"ok   {name}")
        except Exception as exc:
            failed += 1
            print(f"FAIL {name}: {exc.__class__.__name__}: {exc}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
