"""AmberPay (in-open.amberpay.in) signing: lowercase-hex HMAC-SHA256 over five lines.

Standalone: `python backend/tests/test_amberpay_signing.py`

The vendor publishes one checkable sample (on the Balance Query page): key `test-secret`,
body `{}`, timestamp 1760140800, nonce n-example1, path /v1/balance/query must sign to
63114f2695abb43f34fcaf2ac4827e8ccdc7ac8eec6896b2fd7e4d44df3629a8. That vector is asserted
here, so a change to the canonical string fails the test before it reaches a live order.
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateways import AmberPayGateway, GatewayError, _ap_nonce, amberpay_sign  # noqa: E402

KEY = "test-secret"
DOC_SIGNATURE = "63114f2695abb43f34fcaf2ac4827e8ccdc7ac8eec6896b2fd7e4d44df3629a8"


def gateway(**over):
    creds = {"merchant_no": "1042", "api_key": KEY, "base_url": "https://in-open.amberpay.in",
             "sign_salt": "", "proxy_url": "", "callback_pub_key": "", "channel_no": "", "channel_no_payout": ""}
    creds.update(over)
    return AmberPayGateway(creds)


def _capture(gw, response, status_code=200):
    """Swap the HTTP client for a recorder at the transport layer, so the headers and body are
    built by the real _call. Returns the captured [(url, headers, content)] list."""
    calls = []

    class FakeResponse:
        def __init__(self):
            self.status_code = status_code

        def json(self):
            return response

    class FakeHttp:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, headers=None, content=None):
            calls.append((url, dict(headers or {}), content))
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


# ------------------------------------------------------------------ signing

def test_documented_sample():
    raw = b"{}"
    assert amberpay_sign("POST", "/v1/balance/query", "1760140800", "n-example1", raw, KEY) == DOC_SIGNATURE


def test_canonical_string_is_five_lines_without_trailing_newline():
    import hashlib, hmac
    raw = b'{"a":1}'
    digest = hashlib.sha256(raw).hexdigest()
    expected = hmac.new(KEY.encode(), f"POST\n/v1/order/query\n1700000000\nn12345678\n{digest}".encode(),
                        hashlib.sha256).hexdigest()
    assert amberpay_sign("POST", "/v1/order/query", "1700000000", "n12345678", raw, KEY) == expected


def test_signature_is_lowercase_hex_of_64():
    sig = amberpay_sign("POST", "/v1/balance/query", "1760140800", "n-example1", b"{}", KEY)
    assert len(sig) == 64 and sig == sig.lower() and all(c in "0123456789abcdef" for c in sig)


def test_body_bytes_are_signed_exactly():
    # A re-serialised body that differs by one space or one key order is a different signature.
    a = amberpay_sign("POST", "/v1/collect/create", "1760140800", "n-example1", b'{"amount":100}', KEY)
    b = amberpay_sign("POST", "/v1/collect/create", "1760140800", "n-example1", b'{"amount": 100}', KEY)
    assert a != b


def test_path_and_nonce_are_signed():
    base = ("POST", "1760140800", b"{}")
    assert amberpay_sign(base[0], "/v1/balance/query", base[1], "n-example1", base[2], KEY) != \
           amberpay_sign(base[0], "/v1/collect/create", base[1], "n-example1", base[2], KEY)
    assert amberpay_sign(base[0], "/v1/balance/query", base[1], "n-example2", base[2], KEY) != DOC_SIGNATURE


def test_method_is_upper_cased():
    assert amberpay_sign("post", "/v1/balance/query", "1760140800", "n-example1", b"{}", KEY) == DOC_SIGNATURE


def test_nonce_is_hex_and_within_vendor_limits():
    # vendor: 8-64 chars, only [A-Za-z0-9_-]
    seen = {_ap_nonce() for _ in range(50)}
    assert len(seen) == 50
    assert all(8 <= len(n) <= 64 and all(c in "0123456789abcdef" for c in n) for n in seen)


# ------------------------------------------------------------------ request shape

def test_balance_request_headers_and_body():
    gw = gateway()
    calls = _capture(gw, {"code": "OK", "message": "success",
                          "data": {"merchantNo": "1042", "mode": "test", "available": 89170,
                                   "frozen": 10830, "balance": 100000}})
    out = asyncio.run(gw.get_balance())
    (url, headers, raw), = calls
    assert url == "https://in-open.amberpay.in/v1/balance/query"
    assert raw == b"{}"
    assert headers["Merchant-No"] == "1042"
    assert headers["Content-Type"].startswith("application/json")
    assert headers["Signature"] == amberpay_sign("POST", "/v1/balance/query", headers["Timestamp"],
                                                 headers["Nonce"], raw, KEY)
    assert out["mode"] == "test"
    assert out["balances"][0] == {"currency": "INR", "balance": "1000.00", "availableBalance": "891.70",
                                  "frozenBalance": "108.30"}


def test_payin_sends_paise_as_integer_and_keeps_our_order_id():
    gw = gateway()
    calls = _capture(gw, {"code": "OK", "message": "success",
                          "data": {"merchantOrderNo": "PI001", "platformOrderNo": "TX17601408001234ab",
                                   "status": "PENDING", "currency": "INR", "amount": 10000,
                                   "cashierUrl": "https://pay.example/cashier/TX17601408001234ab",
                                   "upi": "", "upiLink": ""}})
    res = asyncio.run(gw.create_payin("PI001", "100.00", "INR", "https://cb.example/api/webhooks/gateway-11",
                                      "https://cb.example/payment/result?txn=1"))
    (url, _headers, raw), = calls
    body = __import__("json").loads(raw)
    assert url.endswith("/v1/collect/create")
    # amounts are integers in paise: a string, a decimal or a negative is BAD_REQUEST at the vendor
    assert body["amount"] == 10000 and isinstance(body["amount"], int)
    assert body["merchantOrderNo"] == "PI001"
    assert body["notifyUrl"] == "https://cb.example/api/webhooks/gateway-11"
    assert body["returnUrl"] == "https://cb.example/payment/result?txn=1"
    assert res["status"] == "PENDING" and res["gateway_order_no"] == "TX17601408001234ab"
    assert res["pay_url"] == "https://pay.example/cashier/TX17601408001234ab"
    assert res["payee_upi"] is None  # an empty string is not a payee


def test_payout_sends_bank_fields():
    gw = gateway()
    calls = _capture(gw, {"code": "OK", "message": "success",
                          "data": {"merchantOrderNo": "PO001", "platformOrderNo": "TX9", "status": "CREATED",
                                   "currency": "INR", "amount": 10000, "available": 89170}})
    res = asyncio.run(gw.create_payout("PO001", "100.00", "INR",
                                       {"name": "Rahul", "ifsc": "HDFC0001234", "account_no": "123456789012"},
                                       "https://cb.example/api/webhooks/gateway-11"))
    (url, _headers, raw), = calls
    body = __import__("json").loads(raw)
    assert url.endswith("/v1/payout/create")
    assert body == {"merchantOrderNo": "PO001", "amount": 10000, "ifsc": "HDFC0001234", "holder": "Rahul",
                    "cardNo": "123456789012", "notifyUrl": "https://cb.example/api/webhooks/gateway-11"}
    assert res["status"] == "PROCESSING"


def test_queries_share_one_path_and_differ_by_kind():
    gw = gateway()
    calls = _capture(gw, {"code": "OK", "message": "success",
                          "data": {"merchantOrderNo": "PI001", "platformOrderNo": "TX9", "status": "UNPAID",
                                   "currency": "INR", "amount": 10000, "paidAmount": 0, "utr": ""}})
    asyncio.run(gw.get_transaction_status("PI001"))
    asyncio.run(gw.get_payout_status("PO001"))
    assert [__import__("json").loads(c[2]) for c in calls] == [
        {"kind": "collect", "merchantOrderNo": "PI001"},
        {"kind": "payout", "merchantOrderNo": "PO001"},
    ]
    assert all(c[0].endswith("/v1/order/query") for c in calls)


# ------------------------------------------------------------------ results and errors

def test_status_maps():
    m = AmberPayGateway.map_status
    assert m("payin", "PENDING") == "PENDING" and m("payin", "UNPAID") == "PENDING"
    assert m("payin", "SUCCESS") == "SUCCESS"
    # AmberPay says the payer sent a different amount; we still treat it as paid, as before
    assert m("payin", "AMOUNT_MISMATCH") == "SUCCESS"
    assert m("payin", "FAILED") == "FAILED"
    assert m("payout", "CREATED") == "PROCESSING" and m("payout", "PENDING") == "PROCESSING"
    assert m("payout", "SUCCESS") == "SUCCESS"
    assert m("payout", "RETURNED") == "FAILED"
    assert m("payin", "SOMETHING_NEW") is None


def test_result_reports_the_ordered_amount_not_the_paid_one():
    gw = gateway()
    out = gw._result("payin", {"merchantOrderNo": "PI001", "platformOrderNo": "TX9", "status": "SUCCESS",
                               "currency": "INR", "amount": 10000, "paidAmount": 9998, "utr": "123456789012"})
    assert out["amount"] == "100.00"
    assert out["utr"] == "123456789012" and out["order_id"] == "PI001" and out["gateway_order_no"] == "TX9"
    assert out["status"] == "SUCCESS"


def test_error_maps_to_plain_cause():
    gw = gateway()
    _capture(gw, {"code": "UNAUTHORIZED", "message": "unauthorized", "data": None}, status_code=401)
    with pytest_raises(GatewayError) as ctx:
        asyncio.run(gw.get_balance())
    assert "Merchant ID and API key" in ctx.value.message
    assert ctx.value.transient is False  # a bad key will not fix itself on retry


def test_server_error_is_transient():
    gw = gateway()
    _capture(gw, {"code": "SYSTEM_BUSY", "message": "system busy", "data": None}, status_code=429)
    with pytest_raises(GatewayError) as ctx:
        asyncio.run(gw.get_balance())
    assert ctx.value.transient is True  # the outcome is unknown, so the caller verifies


def test_success_envelope_without_data_is_an_error():
    gw = gateway()
    _capture(gw, {"code": "OK", "message": "success", "data": None})
    with pytest_raises(GatewayError):
        asyncio.run(gw.get_balance())


# ------------------------------------------------------------------ webhook

CALLBACK = {"kind": "collect", "merchantNo": "1042", "merchantOrderNo": "PI001",
            "platformOrderNo": "TX17601408001234ab", "status": "SUCCESS", "currency": "INR",
            "amount": 10000, "paidAmount": 10000, "utr": "123456789012", "upi": "merchant@upi"}


def _signed_headers(gw, payload, ts=None, nonce="n-callback1", path="/api/webhooks/gateway-11"):
    import json, time as _t
    raw = json.dumps(payload, separators=(",", ":")).encode()
    ts = str(int(_t.time())) if ts is None else ts
    return raw, {"Merchant-No": "1042", "Timestamp": ts, "Nonce": nonce,
                 "Signature": amberpay_sign("POST", path, ts, nonce, raw, KEY)}


def test_webhook_verifies_signed_callback():
    gw = gateway()
    raw, headers = _signed_headers(gw, CALLBACK)
    gw.raw_body = raw
    ok, reason = gw.verify_webhook("POST", "/api/webhooks/gateway-11", headers, CALLBACK)
    assert (ok, reason) == (True, "ok")


def test_webhook_rejects_bad_signature():
    gw = gateway()
    raw, headers = _signed_headers(gw, CALLBACK)
    headers["Signature"] = "0" * 64
    gw.raw_body = raw
    assert gw.verify_webhook("POST", "/api/webhooks/gateway-11", headers, CALLBACK) == (False, "bad_signature")


def test_webhook_rejects_other_merchant_and_stale_timestamp():
    import time as _t
    gw = gateway()
    raw, headers = _signed_headers(gw, CALLBACK)
    gw.raw_body = raw
    other = dict(headers, **{"Merchant-No": "9999"})
    assert gw.verify_webhook("POST", "/api/webhooks/gateway-11", other, CALLBACK) == (False, "merchant_mismatch")
    stale = _signed_headers(gw, CALLBACK, ts=str(int(_t.time()) - 400))[1]
    assert gw.verify_webhook("POST", "/api/webhooks/gateway-11", stale, CALLBACK) == (False, "timestamp_out_of_window")


def test_webhook_nonce_includes_status():
    gw = gateway()
    _, headers = _signed_headers(gw, CALLBACK)
    a = gw.webhook_nonce(headers, CALLBACK)
    b = gw.webhook_nonce(headers, dict(CALLBACK, status="AMOUNT_MISMATCH"))
    # the same vendor nonce with a different status must not dedupe away the second callback
    assert a != b and "TX17601408001234ab" in a


def test_process_webhook_returns_the_order_id_without_a_local_status():
    gw = gateway()
    out = gw.process_webhook(CALLBACK)
    assert out["order_id"] == "PI001" and out["gateway_status"] == "SUCCESS"
    assert out["amount"] == "100.00" and out["utr"] == "123456789012"
    assert "status" not in out and "raw" not in out  # the route decides the local status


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
