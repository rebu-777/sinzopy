"""RWPayPro signing: DSA/SHA1 over plain concatenation, plus callback verification.

The reference message form comes from the vendor docs (Java/PHP samples):
    sign(payin/payout) = merchant_id + merchant_order_no + order_amount + noncestr + timestamp + action
    sign(query/balance) = merchant_id [+ merchant_order_no]
    sign(callback)      = merchant_order_no + order_no + order_amount + noncestr + timestamp

Standalone: `python backend/tests/test_rwpaypro_signing.py` (no pytest/conftest needed).
"""
import base64
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import dsa  # noqa: E402

from gateways import GatewayError, RWPayProGateway, _rw_identity, _rw_name, _rw_phone, rw_message, rw_sign, rw_verify  # noqa: E402


def keypair() -> str:
    """Base64 PKCS8 private key, the format RWPayPro issues."""
    key = dsa.generate_private_key(key_size=1024)
    der = key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    return base64.b64encode(der).decode()


def gateway(key_b64: str, callback_pub_b64: str = "") -> RWPayProGateway:
    return RWPayProGateway({"merchant_no": "288889", "api_key": key_b64, "callback_pub_key": callback_pub_b64,
                            "base_url": "https://api.example.test", "sign_salt": "", "proxy_url": ""})


def test_message_matches_docs_example():
    # docs: "288889a170964134871008Dsr5c1729585712879payout"
    assert rw_message(288889, "a17096413487", "100", "8Dsr5c", "1729585712879", "payout") == \
        "288889a170964134871008Dsr5c1729585712879payout"


def test_sign_is_dsa_sha1_and_verifies():
    key_b64 = keypair()
    gw = gateway(key_b64)
    message = rw_message(288889, "a17096413487", "100", "8Dsr5c", "1729585712879", "payin")
    sig = rw_sign(gw._key(), message)
    # request signing uses OUR private key; its public half verifies
    assert rw_verify(gw._key().public_key(), message, sig)
    # raw DSA-SHA1 signature is DER-encoded, 40-48 bytes for a 1024-bit key
    assert 40 <= len(base64.b64decode(sig)) <= 48


def test_tampered_message_fails_verification():
    gw = gateway(keypair())
    sig = rw_sign(gw._key(), rw_message(288889, "ORD1", "100", "abc123", "1729585712879", "payin"))
    other = rw_message(288889, "ORD1", "101", "abc123", "1729585712879", "payin")
    assert not rw_verify(gw._key().public_key(), other, sig)


def test_webhook_verification_accepts_valid_and_rejects_forged():
    # callbacks are signed by RWPayPro with THEIR key; we verify with the callback public key they issued
    signing = keypair()
    cb_pair = dsa.generate_private_key(key_size=1024)
    cb_pub_b64 = base64.b64encode(cb_pair.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).decode()
    gw = gateway(signing, cb_pub_b64)
    payload = {"merchant_order_no": "PI20241210120000ABCD1234", "order_no": "I202411201859204325008220160",
               "order_amount": "500.00", "noncestr": "WlVqsP", "timestamp": "1732608338371", "status": "2"}
    content = rw_message(payload["merchant_order_no"], payload["order_no"],
                         payload["order_amount"], payload["noncestr"], payload["timestamp"])
    payload["sign"] = rw_sign(cb_pair, content)
    assert gw.verify_webhook("POST", "/api/webhooks/gateway-7", {}, payload) == (True, "ok")

    forged = {**payload, "status": "2", "order_amount": "9999.00"}
    assert gw.verify_webhook("POST", "/api/webhooks/gateway-7", {}, forged) == (False, "bad_signature")

    assert gw.verify_webhook("POST", "/api/webhooks/gateway-7", {}, {"merchant_order_no": "X"}) == (False, "missing_signature")

    # a callback public key that is not a real key surfaces as a config error, not a signature mismatch
    bad = gateway(signing, "not-a-key")
    assert bad.verify_webhook("POST", "/api/webhooks/gateway-7", {}, payload) == (False, "bad_callback_public_key")


def test_status_mapping():
    m = RWPayProGateway.map_status
    assert [m("payin", s) for s in ("0", "1", "2", "3", "5")] == ["PENDING", "PENDING", "SUCCESS", "FAILED", "CANCELLED"]
    assert [m("payout", s) for s in ("0", "1", "2", "3", "5")] == ["PROCESSING", "PROCESSING", "SUCCESS", "FAILED", "CANCELLED"]


def test_webhook_nonce_is_stable_per_event():
    gw = gateway(keypair())
    payload = {"merchant_order_no": "PI1", "status": "2", "noncestr": "abc123"}
    assert gw.webhook_nonce({}, payload) == gw.webhook_nonce({}, payload) == "PI1:2:abc123"


def test_phone_is_normalized_and_placeholders_rejected():
    # RWPayPro answers "phone number format error" (SV-000000) for these, so the adapter refuses them first
    assert _rw_phone("+91 98765 43210") == "9876543210"
    assert _rw_phone("9876543210") == "9876543210"
    for bad in (None, "", "abc", "12345", "9000000000"):
        try:
            _rw_phone(bad)
        except GatewayError:
            continue
        raise AssertionError(f"{bad!r} should have been rejected")


def test_payer_identity_is_synthetic_consistent_and_stable():
    # RWPayPro must never receive our user's real details: the payin identity
    # is derived from the order id alone.
    for order in ("PI20241210120000ABCD1234", "PI1", "PI2", "PI3", "PI4", "PI5", "PI6", "PI7"):
        ident = _rw_identity(order)
        first, last = ident["name"].split(" ")
        assert ident["email"].startswith(f"{first.lower()}.{last.lower()}")
        assert _rw_phone(ident["phone"]) == ident["phone"]  # passes RWPayPro's own validation
        assert _rw_name(ident["name"]) == ident["name"]      # survives RWPayPro's name filter
        assert ident == _rw_identity(order)                  # stable per order (safe for retries)


def test_payer_identity_varies_across_orders():
    names = {_rw_identity(f"PI{i}")["name"] for i in range(40)}
    assert len(names) > 10


def test_create_payin_sends_only_the_synthetic_identity():
    import asyncio
    import json

    gw = gateway(keypair())
    sent = {}

    async def capture(path, payload):
        sent.update(payload)
        return {"order_no": "G1", "pay_url_H5": "https://pay.example.test/x"}

    gw._call = capture
    real = {"name": "Real User", "phone": "9876543210", "email": "real@user.com"}
    asyncio.run(gw.create_payin("PI20241210120000ABCD1234", "100", "INR", "https://pay.example.test/cb", None, real))
    ident = _rw_identity("PI20241210120000ABCD1234")
    assert (sent["name"], sent["email"], sent["phone"]) == (ident["name"], ident["email"], ident["phone"])
    blob = json.dumps(sent)
    for secret in real.values():
        assert secret not in blob


def test_create_payout_hides_contact_but_keeps_destination():
    import asyncio

    gw = gateway(keypair())
    sent = {}

    async def capture(path, payload):
        sent.update(payload)
        return {"order_no": "G2", "status": "1"}

    gw._call = capture
    bene = {"name": "Real Holder", "account_no": "50100012345678", "ifsc": "HDFC0000123",
            "email": "real@holder.com", "mobile": "9876543210"}
    ident = _rw_identity("PO1")
    asyncio.run(gw.create_payout("PO1", "100", "INR", bene, "https://pay.example.test/cb"))
    # contact details are synthetic...
    assert (sent["email"], sent["phone"]) == (ident["email"], ident["phone"])
    assert "real@holder.com" not in str(sent) and "9876543210" not in str(sent)
    # ...but the money destination and holder name are untouched
    assert (sent["account"], sent["ifsc"], sent["name"]) == (bene["account_no"], bene["ifsc"], "Real Holder")
    # a BANK payout mirrors doc04's example: vpa empty, no stray type
    assert (sent["type"], sent["vpa"]) == ("BANK", "")


def test_create_upi_payout_sends_vpa_and_no_bank_fields():
    import asyncio

    gw = gateway(keypair())
    sent = {}

    async def capture(path, payload):
        sent.update(payload)
        return {"order_no": "G3", "status": "1"}

    gw._call = capture
    bene = {"name": "Raja Shppp", "method": "UPI", "account_no": "8453735592@airtel"}
    ident = _rw_identity("PO2")
    asyncio.run(gw.create_payout("PO2", "300", "INR", bene, "https://pay.example.test/cb"))
    # doc04: vpa is required for UPI, account/ifsc are "required when type=BANK" - omit them
    assert (sent["type"], sent["vpa"], sent["name"]) == ("UPI", "8453735592@airtel", "Raja Shppp")
    assert "account" not in sent and "ifsc" not in sent
    assert (sent["email"], sent["phone"]) == (ident["email"], ident["phone"])
    assert sent["order_amount"] == "300"


def test_failure_message_shows_the_vendor_reason():
    # RWPayPro replies {"code":500,"msg":"SV-000000","data":"Policy configuration exception"}:
    # the code stays in `.code` (AO-000105 lookups depend on it) and the reason is in the message.
    exc = RWPayProGateway._error({"code": 500, "msg": "SV-000000", "data": "Policy configuration exception"}, 200)
    assert exc.code == "SV-000000"
    assert exc.message == "SV-000000: Policy configuration exception"
    assert exc.data == "Policy configuration exception"
    # no explanation string -> code alone
    bare = RWPayProGateway._error({"code": 500, "msg": "AO-000105", "data": {"x": 1}}, 200)
    assert bare.message == "AO-000105" and bare.code == "AO-000105"


def test_vpa_comes_from_the_upi_deep_link():
    # RWPayPro has no payee_upi field: the collection VPA is only in data.pay_url (upi://pay?pa=...)
    from gateways import _rw_vpa
    d = {"pay_url": "upi://pay?pa=6289784462@ptyes&pn=pg&am=99.99&cu=INR&tn=826121904194596900",
         "pay_url_H5": "https://icheckstand.iwmik.com/?orderNo=I098"}
    assert _rw_vpa(d) == "6289784462@ptyes"
    assert _rw_vpa({"pay_url": "https://icheckstand.iwmik.com/?orderNo=I098"}) is None
    assert _rw_vpa({}) is None


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("all RWPayPro signing checks passed")
