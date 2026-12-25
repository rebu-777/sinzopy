"""YLpay (ylpayys.com) signing: upper(MD5(ASCII-sorted k=v + "&secretKey=" + KEY.upper())).

Standalone: `python backend/tests/test_ylpayys_signing.py`
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateways import GatewayError, YLPayYSGateway, _ar_cents, _ar_rupees, ylpayys_sign  # noqa: E402

KEY = "YOUR_SECRET_KEY"


def gateway(**over):
    creds = {"merchant_no": "10", "api_key": KEY, "channel_no": "3021", "channel_no_payout": "3020",
             "base_url": "https://api.ylpayys.com", "sign_salt": "", "proxy_url": "", "callback_pub_key": ""}
    creds.update(over)
    return YLPayYSGateway(creds)


def test_signature_matches_docs_example():
    # docs: amount=100&mchId=10000&notifyUrl=http://example.com/notify&orderId=ORDER123456&secretKey=YOUR_SECRET_KEY
    params = {"amount": "100", "mchId": "10000", "notifyUrl": "http://example.com/notify", "orderId": "ORDER123456"}
    assert ylpayys_sign(params, KEY) == "0EEB8864BB4F6A9929509AEC9E04A730"


def test_key_is_uppercased_values_are_not():
    params = {"mchId": "10", "mchOrderNo": "Abc-123", "amount": "100"}
    assert ylpayys_sign(params, "abc") == ylpayys_sign(params, "ABC")
    assert ylpayys_sign(params, "ABC") != ylpayys_sign({**params, "mchOrderNo": "abc-123"}, "ABC")


def test_null_empty_and_sign_are_excluded():
    base = {"mchId": "10", "mchOrderNo": "X", "amount": "100"}
    assert ylpayys_sign(base, KEY) == ylpayys_sign(
        {**base, "param1": None, "param2": "", "utr": "null", "sign": "IGNORED"}, KEY)


def test_new_unknown_fields_are_signed():
    assert ylpayys_sign({"mchId": "10", "zzNewField": "v"}, KEY) != ylpayys_sign({"mchId": "10"}, KEY)


def test_amounts_are_integer_paise():
    assert _ar_cents("100.00") == 10000 and _ar_cents("269.50") == 26950
    assert _ar_rupees(10000) == "100.00"


def test_status_mapping():
    m = YLPayYSGateway.map_status
    assert [m("payin", s) for s in ("0", "1", "2", "3", "10", "11")] == \
        ["PENDING", "SUCCESS", "FAILED", "EXPIRED", "PENDING", "FAILED"]
    assert m("payin", "99") is None
    # payout: 5 (rejecting) and 7 (rejected) both count as failed per callback docs; 9 is a reversal
    assert [m("payout", s) for s in ("0", "1", "3", "5", "7", "9", "10", "11")] == \
        ["PROCESSING", "SUCCESS", "FAILED", "FAILED", "FAILED", "REVERSED", "PROCESSING", "FAILED"]


def test_webhook_verifies_query_string_params():
    gw = gateway()
    payload = {"payOrderId": "P1", "mchId": "10", "productId": "3021", "mchOrderNo": "PI123", "amount": "10000",
               "realAmount": "10000", "paidAmount": "10000", "income": "9900", "status": "1",
               "paySuccessTime": "1700000000000", "utr": "532254308123", "param1": "abc"}
    payload["sign"] = ylpayys_sign({k: v for k, v in payload.items()}, KEY)
    assert gw.verify_webhook("POST", "/api/webhooks/gateway-9", {}, payload) == (True, "ok")
    assert gw.verify_webhook("POST", "/api/webhooks/gateway-9", {}, {**payload, "status": "2"}) == (False, "bad_signature")
    assert gw.verify_webhook("POST", "/api/webhooks/gateway-9", {}, {**payload, "sign": payload["sign"].lower()}) == (True, "ok")
    assert gw.verify_webhook("POST", "/api/webhooks/gateway-9", {}, {**payload, "mchId": "999"}) == (False, "merchant_mismatch")
    assert gw.verify_webhook("POST", "/api/webhooks/gateway-9", {}, {"mchOrderNo": "X"}) == (False, "missing_signature")


def test_webhook_nonce_changes_when_status_changes():
    gw = gateway()
    a = {"mchOrderNo": "PI1", "status": "0", "payOrderId": "P1", "paySuccessTime": None}
    b = {**a, "status": "1"}
    assert gw.webhook_nonce({}, a) != gw.webhook_nonce({}, b)
    assert gw.webhook_nonce({}, a) == gw.webhook_nonce({}, dict(a))


def test_payin_webhook_result_fields():
    gw = gateway()
    out = gw.process_webhook({"mchOrderNo": "PI123", "payOrderId": "P1", "status": "1", "amount": "10000",
                              "income": "9900", "paidAmount": "10000", "utr": "532254308123"})
    assert out["order_id"] == "PI123" and out["gateway_order_no"] == "P1"
    assert out["status"] == "SUCCESS" and out["amount"] == "100.00"
    assert out["utr"] == "532254308123" and out["merchant_fee"] == "1.00"
    assert out["currency"] == "INR" and out["failure_reason"] is None


def test_payout_webhook_result_fields():
    gw = gateway()
    cb = {"mchOrderNo": "PO1", "payOrderId": "P2", "status": "7", "amount": "50000", "rejectReason": "invalid IFSC"}
    out = gw.process_webhook(cb)
    assert out["order_id"] == "PO1" and out["gateway_status"] == "7"
    assert out["failure_reason"] == "invalid IFSC" and out["merchant_fee"] is None
    # payments._handle_webhook re-maps the status with the payout table because the id starts with PO
    assert YLPayYSGateway.map_status("payout", out["gateway_status"]) == "FAILED"


def test_pay_url_extraction():
    assert YLPayYSGateway._pay_url({"payUrl": "https://pay.x/1"}) == "https://pay.x/1"
    assert YLPayYSGateway._pay_url({"payParams": '{"link":"https://pay.x/2"}'}) == "https://pay.x/2"
    assert YLPayYSGateway._pay_url({"payParams": {"link": "https://pay.x/3"}}) == "https://pay.x/3"
    assert YLPayYSGateway._pay_url({}) is None
    # a upi:// intent is a deep link, not a page: never used as pay_url (the VPA is extracted instead)
    assert YLPayYSGateway._pay_url({"payParams": {"link": "upi://pay?pa=a@b&am=1"}}) is None


CARD_INFO_LINK = ("upi://pay?ver=01&orgid=159052&mode=01&pa=1234567@kbl"
                  "&pn=KUMMARI%20CHINNA%20NARASIMHULU&mc=5199&cu=INR&tn=&am=")


def test_payee_upi_extraction():
    upi = YLPayYSGateway._payee_upi
    # documented create-order example: requestCardInfo=true returns cardInfo.link with pa=<VPA>
    assert upi({"payUrl": "https://pay.x/1", "cardInfo": {"bankCard": "565", "link": CARD_INFO_LINK}}) == "1234567@kbl"
    # key casing is inconsistent between the schema (CardInfo) and the example (cardInfo)
    assert upi({"CardInfo": {"link": CARD_INFO_LINK}}) == "1234567@kbl"
    # payParams can be an object or a JSON string
    assert upi({"payParams": {"link": CARD_INFO_LINK}}) == "1234567@kbl"
    assert upi({"payParams": '{"link": "%s"}' % CARD_INFO_LINK}) == "1234567@kbl"
    # plain VPA fields used by sibling vendors / possible channel extensions
    assert upi({"vpa": "merchant@okaxis"}) == "merchant@okaxis"
    assert upi({"cardInfo": {"upi": "merchant@ybl"}}) == "merchant@ybl"
    assert upi({"payee_upi": "upi://pay?pa=foo@bar&am=10"}) == "foo@bar"
    # empty / unusable values are ignored
    assert upi({"retCode": "SUCCESS", "payUrl": "https://pay.x/1", "cardInfo": None, "payParams": {}}) is None
    assert upi({}) is None
    assert upi({"cardInfo": {"link": "https://example.com/pay"}}) is None
    assert upi({"vpa": "not a vpa"}) is None


def _capture(gw, response):
    calls = []

    async def fake_call(path, payload):
        calls.append((path, payload))
        return response

    gw._call = fake_call
    return calls


def test_create_payin_payload():
    gw = gateway()
    calls = _capture(gw, {"retCode": "SUCCESS", "payOrderId": "P9", "payUrl": "https://pay.x/9"})
    out = asyncio.run(gw.create_payin("PI1", "100.00", "INR", "https://games.sinzopy.com/api/webhooks/gateway-9",
                                      "https://games.sinzopy.com/return"))
    path, payload = calls[0]
    assert path == "/v1.0/api/order/create"
    # requestCardInfo is a string ("TRUE"): the vendor signs values as text, so a JSON boolean
    # would be signed "True" here and "true" there
    assert payload == {"productId": "3021", "mchOrderNo": "PI1", "amount": 10000, "clientIp": "0.0.0.0",
                       "notifyUrl": "https://games.sinzopy.com/api/webhooks/gateway-9",
                       "returnUrl": "https://games.sinzopy.com/return", "requestCardInfo": "TRUE"}
    assert isinstance(payload["requestCardInfo"], str)
    assert out["pay_url"] == "https://pay.x/9" and out["gateway_order_no"] == "P9" and out["status"] == "INITIATED"
    # the response carried no card info: the order still works, just without a VPA
    assert out["payee_upi"] is None


def test_create_payin_returns_payee_upi_from_card_info():
    gw = gateway()
    response = {"retCode": "SUCCESS", "payOrderId": "P9", "payUrl": "https://pay.x/9", "payParams": {},
                "cardInfo": {"bankCard": "5656656565611", "userName": "asdf aaaa", "bankName": None,
                             "amount": 10000, "timeoutMinutes": 15, "link": CARD_INFO_LINK}}
    calls = _capture(gw, response)
    out = asyncio.run(gw.create_payin("PI1", "100.00", "INR", "https://x/api/webhooks/gateway-9", None))
    assert out["payee_upi"] == "1234567@kbl"
    assert out["pay_url"] == "https://pay.x/9"
    assert out["raw"] is response and "returnUrl" not in calls[0][1]


def test_create_payin_retries_without_request_card_info_on_any_definite_refusal():
    # whatever code the vendor uses to reject the flag (FAIL, param error, bad sign), the retry goes
    # out without it and a working account keeps taking pay-ins
    for code in ("FAIL", "PARAM_ERROR", "SIGN_ERROR", None):
        gw = gateway()
        calls = []

        async def fake_call(path, payload):
            calls.append(dict(payload))
            if "requestCardInfo" in payload:
                raise GatewayError("request rejected", code=code)
            return {"retCode": "SUCCESS", "payOrderId": "P10", "payUrl": "https://pay.x/10"}

        gw._call = fake_call
        out = asyncio.run(gw.create_payin("PI2", "100.00", "INR", "https://x/api/webhooks/gateway-9", None))
        assert len(calls) == 2 and calls[0]["requestCardInfo"] == "TRUE" and "requestCardInfo" not in calls[1], code
        assert out["gateway_order_no"] == "P10" and out["pay_url"] == "https://pay.x/10" and out["payee_upi"] is None


def test_create_payin_raises_when_retry_without_flag_also_fails():
    gw = gateway()
    calls = []

    async def fake_call(path, payload):
        calls.append(dict(payload))
        raise GatewayError("添加订单时出错: 资源不足", code="FAIL")

    gw._call = fake_call
    try:
        asyncio.run(gw.create_payin("PI4", "100.00", "INR", "https://x/api/webhooks/gateway-9", None))
    except GatewayError as exc:
        assert str(exc) == "添加订单时出错: 资源不足" and exc.code == "FAIL" and not exc.transient
    else:
        raise AssertionError("expected GatewayError")
    assert len(calls) == 2 and "requestCardInfo" in calls[0] and "requestCardInfo" not in calls[1]


def test_create_payin_does_not_retry_transient_error():
    gw = gateway()
    calls = []

    async def fake_call(path, payload):
        calls.append(dict(payload))
        raise GatewayError("Gateway unreachable: TimeoutException", transient=True)

    gw._call = fake_call
    try:
        asyncio.run(gw.create_payin("PI3", "100.00", "INR", "https://x/api/webhooks/gateway-9", None))
    except GatewayError as exc:
        assert exc.transient
    else:
        raise AssertionError("expected GatewayError for transient failure")
    assert len(calls) == 1  # outcome unknown: retrying could create a second order


def test_request_card_info_is_signed_as_sent():
    # the signed text must contain the same string value the vendor will parse from the JSON body
    gw = gateway()
    payload = {"mchId": "10", "productId": "3021", "mchOrderNo": "PI1", "amount": 10000, "clientIp": "0.0.0.0",
               "notifyUrl": "https://x/api/webhooks/gateway-9", "requestCardInfo": "TRUE"}
    assert gw._sig(payload) == ylpayys_sign(
        {"mchId": "10", "productId": "3021", "mchOrderNo": "PI1", "amount": "10000", "clientIp": "0.0.0.0",
         "notifyUrl": "https://x/api/webhooks/gateway-9", "requestCardInfo": "TRUE"}, KEY)


def test_query_result_includes_payee_upi_when_present_and_none_otherwise():
    gw = gateway()
    _capture(gw, {"retCode": "SUCCESS", "mchOrderNo": "PI1", "status": 1, "amount": 10000})
    assert asyncio.run(gw.get_transaction_status("PI1"))["payee_upi"] is None
    _capture(gw, {"retCode": "SUCCESS", "mchOrderNo": "PI1", "status": 1, "amount": 10000,
                  "cardInfo": {"link": CARD_INFO_LINK}})
    assert asyncio.run(gw.get_transaction_status("PI1"))["payee_upi"] == "1234567@kbl"


def test_create_payout_payload_bank_and_upi():
    gw = gateway()
    calls = _capture(gw, {"retCode": "SUCCESS", "payOrderId": "P10"})
    bank = {"method": "BANK", "name": "Asha", "account_no": "1234567890", "ifsc": "HDFC0000001", "bank_name": "HDFC"}
    asyncio.run(gw.create_payout("PO1", "500.00", "INR", bank, "https://games.sinzopy.com/api/webhooks/gateway-9"))
    path, payload = calls[0]
    assert path == "/v1.0/api/order/create"
    assert payload == {"productId": "3020", "mchOrderNo": "PO1", "amount": 50000, "clientIp": "0.0.0.0",
                       "notifyUrl": "https://games.sinzopy.com/api/webhooks/gateway-9", "userName": "Asha",
                       "cardNumber": "1234567890", "ifscCode": "HDFC0000001", "bankName": "HDFC", "accountType": "bank"}
    upi = {"method": "UPI", "name": "Asha", "account_no": "asha@okaxis"}
    asyncio.run(gw.create_payout("PO2", "50.00", "INR", upi, "https://games.sinzopy.com/api/webhooks/gateway-9"))
    _, payload = calls[1]
    assert payload["accountType"] == "upi" and payload["cardNumber"] == "asha@okaxis"
    # YLpay refuses a UPI payout whose ifscCode is blank ("ifscCode cannot be null."), so the
    # bank-only fields are left out entirely rather than sent as empty strings
    assert "ifscCode" not in payload and "bankName" not in payload


def test_payout_channel_defaults_to_3020():
    gw = gateway(channel_no_payout="")
    calls = _capture(gw, {"retCode": "SUCCESS", "payOrderId": "P10"})
    bank = {"method": "BANK", "name": "Asha", "account_no": "1", "ifsc": "HDFC0000001", "bank_name": "HDFC"}
    asyncio.run(gw.create_payout("PO1", "1.00", "INR", bank, "https://x/api/webhooks/gateway-9"))
    assert calls[0][1]["productId"] == "3020"


def test_query_maps_status_and_amount():
    gw = gateway()
    calls = _capture(gw, {"retCode": "SUCCESS", "mchOrderNo": "PO1", "payOrderId": "P10", "status": 1,
                          "amount": 50000, "income": 49500, "utr": "U1"})
    out = asyncio.run(gw.get_payout_status("PO1"))
    assert calls[0] == ("/v1.0/api/order/query", {"mchOrderNo": "PO1"})
    assert out["status"] == "SUCCESS" and out["gateway_status"] == "1"
    assert out["amount"] == "500.00" and out["merchant_fee"] == "5.00" and out["utr"] == "U1"


def test_query_rejects_mismatched_order():
    gw = gateway()
    _capture(gw, {"retCode": "SUCCESS", "mchOrderNo": "OTHER", "status": 1})
    try:
        asyncio.run(gw.get_transaction_status("PI1"))
    except GatewayError as exc:
        assert exc.transient
    else:
        raise AssertionError("expected GatewayError for mismatched order")


def test_fail_retcode_is_definite_refusal():
    gw = gateway()

    async def fake_post(path, payload):
        return {"retCode": "FAIL", "retMsg": "添加订单时出错: 资源不足"}, 200

    gw._post = fake_post
    try:
        asyncio.run(gw.create_payin("PI1", "10.00", "INR", "https://x/api/webhooks/gateway-9", None))
    except GatewayError as exc:
        assert str(exc) == "添加订单时出错: 资源不足" and exc.code == "FAIL" and not exc.transient
    else:
        raise AssertionError("expected GatewayError for retCode FAIL")


def test_missing_retcode_on_5xx_is_transient():
    gw = gateway()

    async def fake_post(path, payload):
        return {"error": "upstream"}, 502

    gw._post = fake_post
    try:
        asyncio.run(gw.get_transaction_status("PI1"))
    except GatewayError as exc:
        assert exc.transient
    else:
        raise AssertionError("expected GatewayError for 5xx without retCode")


def test_non_json_body_reports_http_status():
    import httpx

    gw = gateway()
    transport = httpx.MockTransport(lambda request: httpx.Response(404, text=""))
    orig_init = httpx.AsyncClient.__init__

    def patched_init(self, *args, **kwargs):
        kwargs.pop("proxy", None)
        kwargs["transport"] = transport
        orig_init(self, *args, **kwargs)

    httpx.AsyncClient.__init__ = patched_init
    try:
        asyncio.run(gw.get_transaction_status("PI1"))
    except GatewayError as exc:
        assert str(exc) == "Gateway returned HTTP 404 with a non-JSON body" and exc.code == 404 and not exc.transient
    else:
        raise AssertionError("expected GatewayError for non-JSON body")
    finally:
        httpx.AsyncClient.__init__ = orig_init


def test_balance_parses_fen_and_errors():
    gw = gateway()
    posts = []

    async def fake_post(path, payload):
        posts.append((path, payload))
        return fake_post.reply, 200

    gw._post = fake_post
    fake_post.reply = {"code": "200", "msg": "", "data": 10000}
    out = asyncio.run(gw.get_balance())
    assert posts[0][0] == "/v1.0/api/order/queryMerchantBalance" and posts[0][1] == {}
    assert out["balances"][0]["balance"] == "100.00" and out["balances"][0]["currency"] == "INR"
    fake_post.reply = {"code": "500", "msg": "bad sign"}
    try:
        asyncio.run(gw.get_balance())
    except GatewayError as exc:
        assert str(exc) == "bad sign"
    else:
        raise AssertionError("expected GatewayError for non-200 balance code")
    fake_post.reply = {"code": "200", "data": "abc"}
    try:
        asyncio.run(gw.get_balance())
    except GatewayError as exc:
        assert exc.transient
    else:
        raise AssertionError("expected GatewayError for non-numeric balance")


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("all YLpay (ylpayys) signing checks passed")
