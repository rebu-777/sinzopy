"""ArunPay signing: MD5 over ASCII-sorted k=v plus &key=<secret>, uppercase hex.

Standalone: `python backend/tests/test_arunpay_signing.py`
"""
import base64
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateways import ArunPayGateway, ar_sign  # noqa: E402

SECRET = "8BC149038F3960ACDE2094626902DF1D"


def gateway(**over):
    creds = {"merchant_no": "1710397698", "api_key": SECRET, "channel_no": "1111",
             "base_url": "https://pay.arunxx.test", "sign_salt": "", "proxy_url": "", "callback_pub_key": ""}
    creds.update(over)
    return ArunPayGateway(creds)


def test_signature_matches_docs_example():
    # docs: attach=test&channelNo=1001&mchNo=1710397698&mchOrderNo=OUT0123456789101&
    #       notifyUrl=https://notify.com/callback&orderAmount=10000&reqTime=20190723141000 + &key=<secret>
    params = {"mchNo": "1710397698", "channelNo": "1001", "mchOrderNo": "OUT0123456789101", "orderAmount": "10000",
              "notifyUrl": "https://notify.com/callback", "reqTime": "20190723141000", "attach": "test"}
    assert ar_sign(params, SECRET) == "48A206024DED37E2529A970492D838C4"


def test_null_empty_and_sign_are_excluded():
    base = {"mchNo": "1", "mchOrderNo": "X", "orderAmount": "100"}
    assert ar_sign(base, "k") == ar_sign({**base, "attach": None, "notifyUrl": "", "sign": "IGNORED"}, "k")


def test_new_unknown_fields_are_signed():
    # docs: fields added later must participate automatically, so the rule is generic
    assert ar_sign({"mchNo": "1", "zzNewField": "v"}, "k") != ar_sign({"mchNo": "1"}, "k")


def test_amounts_are_paise_integers():
    gw = gateway()
    assert ArunPayGateway._result(gw, {"orderAmount": 26900, "payAmount": 26900})["amount"] == "269.00"
    assert ArunPayGateway._result(gw, {"orderAmount": 26900, "payAmount": 22200})["amount"] == "269.00"


def test_status_mapping():
    m = ArunPayGateway.map_status
    assert [m("payin", s) for s in ("1", "2", "3")] == ["PENDING", "SUCCESS", "FAILED"]
    assert m("payin", "9") is None


def test_webhook_verifies_query_string_params():
    gw = gateway()
    payload = {"utr": "532254308123", "orderAmount": "10000", "orderNo": "O2002019383704076290", "payAmount": "10000",
               "mchOrderNo": "20160427210604000490", "mchNo": "1710397698", "orderState": "2", "msg": "success"}
    payload["sign"] = ar_sign(payload, SECRET)
    assert gw.verify_webhook("POST", "/api/webhooks/gateway-8", {}, payload) == (True, "ok")
    assert gw.verify_webhook("POST", "/api/webhooks/gateway-8", {}, {**payload, "orderState": "3"}) == (False, "bad_signature")
    assert gw.verify_webhook("POST", "/api/webhooks/gateway-8", {}, {**payload, "mchNo": "999"}) == (False, "merchant_mismatch")
    assert gw.verify_webhook("POST", "/api/webhooks/gateway-8", {}, {"mchOrderNo": "X"}) == (False, "missing_signature")


def test_webhook_result_maps_callback_fields():
    gw = gateway()
    out = gw.process_webhook({"mchOrderNo": "PO1", "orderNo": "O1", "orderState": "3", "orderAmount": "10000",
                              "payAmount": "0", "utr": "532254308123", "msg": "insufficient balance"})
    assert out["order_id"] == "PO1" and out["status"] == "FAILED" and out["utr"] == "532254308123"
    assert out["failure_reason"] == "insufficient balance"


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("all ArunPay signing checks passed")
