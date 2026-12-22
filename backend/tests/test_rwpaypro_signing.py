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

from gateways import GatewayError, RWPayProGateway, _rw_phone, rw_message, rw_sign, rw_verify  # noqa: E402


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


def test_create_payin_refuses_bad_phone_without_calling_the_gateway():
    import asyncio

    gw = gateway(keypair())

    async def boom(path, payload):
        raise AssertionError("the gateway must not be called for an invalid phone")

    gw._call = boom
    try:
        asyncio.run(gw.create_payin("PI1", "100", "INR", "https://pay.example.test/cb", None,
                                    {"name": "Test User", "email": "a@b.co"}))
    except GatewayError as exc:
        assert "mobile" in exc.message.lower()
    else:
        raise AssertionError("expected GatewayError")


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
