"""xfnnn (openapi.xfnnn.com) signing: Base64(HMAC-SHA256(ASCII-sorted k=v, merchant key)).

Standalone: `python backend/tests/test_xfnnn_signing.py`

The vendor doc's worked example does NOT reproduce under the documented algorithm — it was
generated from a different string or key (and the page contains unescaped `&notifyUrl`,
which browsers render as `¬ifyUrl`). We test the documented rule, not the example. The live
proof is the admin Test connection button, which calls /api/v1/openapi/balance.
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateways import GatewayError, XfnnnGateway, xfnnn_sign  # noqa: E402

KEY = "test_merchant_key"


def gateway(**over):
    creds = {"merchant_no": "105", "api_key": KEY, "base_url": "https://openapi.xfnnn.com",
             "sign_salt": "", "proxy_url": "", "callback_pub_key": "", "channel_no": "", "channel_no_payout": ""}
    creds.update(over)
    return XfnnnGateway(creds)


def _capture(gw, response):
    """Replace the HTTP client with a recorder at the transport layer (so merchantId/timestamp/sign
    are built by the real _call); return the captured (path, body) list."""
    calls = []

    class FakeResponse:
        status_code = 200

        def json(self):
            return response

    class FakeHttp:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, json=None, headers=None):
            calls.append((url, dict(json or {})))
            return FakeResponse()

    gw._http = lambda: FakeHttp()
    return calls


# ------------------------------------------------------------------ signing

def test_signature_matches_documented_rule():
    # independently computed: Base64(HMAC-SHA256("a=1&b=2", key))
    import base64, hashlib, hmac
    expected = base64.b64encode(hmac.new(KEY.encode(), b"a=1&b=2", hashlib.sha256).digest()).decode()
    assert xfnnn_sign({"b": "2", "a": "1"}, KEY) == expected


def test_keys_sorted_ascii_and_sign_excluded():
    params = {"merchantId": "105", "outOrderNo": "PI1", "timestamp": 1747157192396, "sign": "IGNORED"}
    import base64, hashlib, hmac
    s = "merchantId=105&outOrderNo=PI1&timestamp=1747157192396"
    expected = base64.b64encode(hmac.new(KEY.encode(), s.encode(), hashlib.sha256).digest()).decode()
    assert xfnnn_sign(params, KEY) == expected


def test_null_and_empty_string_skipped():
    # docs: "Fields with null or empty string values should be skipped."
    base = {"merchantId": "105", "outOrderNo": "PI1", "amount": 100}
    assert xfnnn_sign({**base, "notifyUrl": None}, KEY) == xfnnn_sign(base, KEY)
    assert xfnnn_sign({**base, "returnUrl": ""}, KEY) == xfnnn_sign(base, KEY)
    # "null" as a literal string is NOT null — it is signed
    assert xfnnn_sign({**base, "returnUrl": "null"}, KEY) != xfnnn_sign(base, KEY)


def test_unknown_new_field_changes_signature():
    base = {"merchantId": "105", "outOrderNo": "PI1"}
    assert xfnnn_sign({**base, "zzNewField": "v"}, KEY) != xfnnn_sign(base, KEY)


def test_key_compared_exactly():
    params = {"merchantId": "105"}
    assert xfnnn_sign(params, "abc") != xfnnn_sign(params, "ABC")


# ------------------------------------------------------------------ payload shape

def test_payin_payload_fields():
    gw = gateway()
    calls = _capture(gw, {"code": 200, "msg": "success", "data": {"payUrl": "https://cashdesk.example/1", "upi": "x@y", "upiLink": "upi://pay?pa=x@y"}})
    res = asyncio.run(gw.create_payin("PI001", "100.00", "INR", "https://cb.example/api/webhooks/gateway-10",
                                      "https://app.example/result", {"name": "A"}))
    url, body = calls[0]
    assert url == "https://openapi.xfnnn.com/api/v1/openapi/payin/create"
    assert body["merchantId"] == "105"
    assert body["outOrderNo"] == "PI001"
    assert body["amount"] == 10000          # paise integer, no decimal
    assert body["notifyUrl"] == "https://cb.example/api/webhooks/gateway-10"
    assert body["returnUrl"] == "https://app.example/result"
    assert isinstance(body["timestamp"], int) and body["timestamp"] > 10**12
    assert body["sign"] == xfnnn_sign({k: v for k, v in body.items() if k != "sign"}, KEY)
    assert res["pay_url"] == "https://cashdesk.example/1"
    assert res["payee_upi"] == "x@y"
    assert res["status"] == "INITIATED"


def test_payin_payee_upi_falls_back_to_upiLink():
    gw = gateway()
    _capture(gw, {"code": 200, "data": {"payUrl": "https://p/1", "upiLink": "upi://pay?pa=jkb@jkb&pn=X"}})
    res = asyncio.run(gw.create_payin("PI002", "5.00", "INR", "https://cb", None))
    assert res["payee_upi"] == "jkb@jkb"


def test_payin_no_pay_url_returns_none():
    gw = gateway()
    _capture(gw, {"code": 200, "data": {"merchantId": "105"}})
    res = asyncio.run(gw.create_payin("PI003", "5.00", "INR", "https://cb", None))
    assert res["pay_url"] is None


def test_payout_payload_fields():
    gw = gateway()
    calls = _capture(gw, {"code": 200, "data": {"merchantId": "105", "outOrderNo": "PO001"}})
    asyncio.run(gw.create_payout("PO001", "500.00", "INR",
                                 {"method": "BANK", "name": "A B", "account_no": "1234567890",
                                  "ifsc": "HDFC0001234", "bank_name": "HDFC"},
                                 "https://cb.example"))
    url, body = calls[0]
    assert url == "https://openapi.xfnnn.com/api/v1/openapi/payout/create"
    assert body["merchantId"] == "105"
    assert body["outOrderNo"] == "PO001"
    assert body["ifsc"] == "HDFC0001234"
    assert body["name"] == "A B"
    assert body["account"] == "1234567890"
    assert body["amount"] == 50000
    assert body["notifyUrl"] == "https://cb.example"
    assert body["sign"] == xfnnn_sign({k: v for k, v in body.items() if k != "sign"}, KEY)


def test_payout_upi_method_is_refused():
    gw = gateway()
    with pytest_raises(GatewayError):
        asyncio.run(gw.create_payout("PO002", "10.00", "INR",
                                     {"method": "UPI", "name": "A", "account_no": "a@b", "ifsc": "", "bank_name": "UPI"},
                                     "https://cb"))


# ------------------------------------------------------------------ status mapping

def test_status_mapping():
    m = XfnnnGateway.map_status
    assert m("payin", "Paying") == "PENDING"
    assert m("payin", "Success") == "SUCCESS"
    assert m("payin", "FAILED") == "FAILED"
    assert m("payin", "weird") is None
    assert m("payout", "Paying") == "PROCESSING"
    assert m("payout", "Success") == "SUCCESS"
    assert m("payout", "Failed") == "FAILED"
    assert m("payout", "Failure") == "FAILED"
    assert m("payout", "Revoke") == "REVERSED"


# ------------------------------------------------------------------ query / balance

def test_query_payin_result():
    gw = gateway()
    _capture(gw, {"code": 200, "msg": "success", "data": {
        "merchantId": "105", "outOrderNo": "PI001", "amount": "10000",
        "realAmount": "10000", "status": "Success", "utr": "1122233445566"}})
    res = asyncio.run(gw.get_transaction_status("PI001"))
    assert res["status"] == "SUCCESS"
    assert res["amount"] == "100.00"
    assert res["utr"] == "1122233445566"


def test_query_payout_result():
    gw = gateway()
    _capture(gw, {"code": 200, "msg": "success", "data": {
        "merchantId": "105", "outOrderNo": "PO001", "amount": "50000", "status": "Revoke", "utr": "999"}})
    res = asyncio.run(gw.get_payout_status("PO001"))
    assert res["status"] == "REVERSED"
    assert res["amount"] == "500.00"


def test_balance_in_paise():
    gw = gateway()
    _capture(gw, {"code": 200, "msg": "success", "data": {
        "merchantId": "105", "balance": "100", "availBalance": "50"}})
    res = asyncio.run(gw.get_balance())
    b = res["balances"][0]
    assert b["currency"] == "INR"
    assert b["balance"] == "1.00"
    assert b["availableBalance"] == "0.50"
    assert b["frozenBalance"] == "0.50"


# ------------------------------------------------------------------ webhook

def test_verify_webhook_ok():
    gw = gateway()
    payload = {"merchantId": "105", "outOrderNo": "PI001", "amount": "10000", "realAmount": "10000",
               "status": "Success", "utr": "1122233445566", "upi": "x@y", "timestamp": "1791788432"}
    payload["sign"] = xfnnn_sign(payload, KEY)
    ok, reason = gw.verify_webhook("POST", "/api/webhooks/gateway-10", {}, payload)
    assert ok and reason == "ok"


def test_verify_webhook_rejects_bad_signature():
    gw = gateway()
    payload = {"merchantId": "105", "outOrderNo": "PI001", "status": "Success", "sign": "wrong"}
    ok, reason = gw.verify_webhook("POST", "/", {}, payload)
    assert not ok and reason == "bad_signature"


def test_verify_webhook_rejects_wrong_merchant():
    gw = gateway()
    payload = {"merchantId": "999", "outOrderNo": "PI001", "status": "Success"}
    payload["sign"] = xfnnn_sign(payload, KEY)
    ok, reason = gw.verify_webhook("POST", "/", {}, payload)
    assert not ok and reason == "merchant_mismatch"


def test_verify_webhook_missing_signature():
    gw = gateway()
    ok, reason = gw.verify_webhook("POST", "/", {}, {"merchantId": "105", "outOrderNo": "PI001"})
    assert not ok and reason == "missing_signature"


def test_webhook_nonce_stable():
    gw = gateway()
    p = {"outOrderNo": "PI001", "status": "Success", "utr": "1122"}
    assert gw.webhook_nonce({}, p) == gw.webhook_nonce({}, dict(p))


def test_webhook_nonce_ignores_status_spelling_for_same_order():
    # the vendor spells a failed payout "Failed" in the query and "Failure" in the callback;
    # a retry with the other spelling must dedupe to the same nonce once a utr exists
    gw = gateway()
    a = {"outOrderNo": "PO9", "status": "Failed", "utr": "555"}
    b = {"outOrderNo": "PO9", "status": "Failure", "utr": "555"}
    assert gw.webhook_nonce({}, a) == gw.webhook_nonce({}, b)


def test_webhook_ack_is_success():
    assert XfnnnGateway.webhook_ack == "success"


# ------------------------------------------------------------------ gateway error handling

def test_non_200_code_raises_gateway_error():
    gw = gateway()

    async def fake(path, payload):
        raise GatewayError("Verification signature failed.", code="400", transient=False)

    gw._call = fake
    try:
        asyncio.run(gw.get_balance())
        assert False, "should raise"
    except GatewayError as exc:
        assert exc.code == "400"


# ------------------------------------------------------------------ tiny helper

class pytest_raises:
    def __init__(self, exc_type):
        self.exc_type = exc_type

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            raise AssertionError(f"{self.exc_type.__name__} not raised")
        return issubclass(exc_type, self.exc_type)


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok  {name}")
            except Exception as exc:
                failed += 1
                print(f"FAIL {name}: {exc.__class__.__name__}: {exc}")
    if failed:
        sys.exit(1)
    print("all xfnnn signing checks passed")
