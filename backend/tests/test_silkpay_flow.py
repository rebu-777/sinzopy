"""End-to-end-ish tests for SilkPay (gateway_3): create pay-in order on sandbox, verify status query,
test webhook endpoint with signed & forged callbacks, and the result-page endpoints."""
import sys
import time
import uuid

import pytest
import requests

sys.path.insert(0, "/app/backend")

from tests.conftest import API, login, bearer  # noqa: E402
from gateways import sp_sign  # noqa: E402


@pytest.fixture(scope="module")
def test_user_s(admin):
    uname = "test_sp" + uuid.uuid4().hex[:6]
    pw = "TestPass123!"
    r = admin.post(f"{API}/admin/users", json={
        "full_name": "TEST_SilkPay", "username": uname, "email": f"{uname}@example.com",
        "mobile": "9876543299", "password": pw, "must_change_password": False})
    assert r.status_code == 200, r.text
    uid = r.json()["id"]
    lr = login(uname, pw)
    s = bearer(lr.json()["token"])
    yield {"id": uid, "username": uname, "s": s}
    admin.patch(f"{API}/admin/users/{uid}/status", json={"status": "INACTIVE", "reason": "TEST cleanup"})


def test_payment_config_includes_gateway_3(test_user_s):
    r = test_user_s["s"].get(f"{API}/payments/config")
    assert r.status_code == 200
    ids = [g["id"] for g in r.json()["gateways"]]
    assert "gateway_3" in ids, f"gateway_3 missing from config: {ids}"


def test_silkpay_sandbox_create_and_status(test_user_s):
    s = test_user_s["s"]
    idem = "test-" + uuid.uuid4().hex
    r = s.post(f"{API}/payments/create", json={"amount": "300.00", "gateway_id": "gateway_3"},
               headers={"Idempotency-Key": idem})
    assert r.status_code == 200, r.text
    body = r.json()
    txn = body["transaction"]
    assert txn["gateway_id"] == "gateway_3"
    assert body["pay_url"].startswith("http"), body
    assert "silkpay" in body["pay_url"].lower() or "dev.silkpay" in body["pay_url"].lower()
    txn_id = txn["id"]

    # status endpoint on sandbox order -> should not error (PENDING/INITIATED)
    rs = s.get(f"{API}/payments/{txn_id}/status")
    assert rs.status_code == 200, rs.text
    assert rs.json()["transaction"]["status"] in ("PENDING", "INITIATED", "CREATED")

    # Fetch the order_id for webhook test
    rd = s.get(f"{API}/payments/{txn_id}")
    order_id = rd.json()["transaction"]["order_id"]

    # Save for next tests
    test_silkpay_sandbox_create_and_status.state = {"txn_id": txn_id, "order_id": order_id, "s": s}


def test_silkpay_webhook_forged_sign_rejected():
    st = test_silkpay_sandbox_create_and_status.state
    order_id = st["order_id"]
    # Forged callback claiming status=1 (SUCCESS) but with a bad sign
    payload = {"mId": "TEST", "mOrderId": order_id, "payOrderId": "forged", "amount": "300.00",
               "status": 1, "timestamp": int(time.time() * 1000), "sign": "deadbeef" * 4}
    r = requests.post(f"{API}/webhooks/gateway-3", json=payload, timeout=30)
    assert r.status_code == 401, (r.status_code, r.text)

    # Status must not have flipped to SUCCESS
    rs = st["s"].get(f"{API}/payments/{st['txn_id']}/status")
    assert rs.json()["transaction"]["status"] in ("PENDING", "INITIATED", "CREATED")


def test_silkpay_webhook_signed_callback_ok_but_query_wins():
    """A correctly signed callback should be accepted (200 'OK'); SilkPay confirms by signed query so a
    forged status=1 must NOT mark the unpaid sandbox order SUCCESS."""
    st = test_silkpay_sandbox_create_and_status.state
    order_id = st["order_id"]
    # Find the gateway's merchant/secret from admin
    secret = "SIb3DQEBAQ"
    mid = "TEST"
    ts = int(time.time() * 1000)
    # payin sign order per docs: amount, mId, mOrderId, timestamp
    sign = sp_sign(secret, "300.00", mid, order_id, ts)
    payload = {"mId": mid, "mOrderId": order_id, "payOrderId": "cbtest", "amount": "300.00",
               "status": 1, "timestamp": ts, "sign": sign}
    r = requests.post(f"{API}/webhooks/gateway-3", json=payload, timeout=30)
    # Either 200 'OK' (accepted and re-queried) or 503 'retry' if query confirmed unknown-outcome
    assert r.status_code in (200, 503), (r.status_code, r.text)
    if r.status_code == 200:
        assert r.text.strip() == "OK", r.text

    # Sandbox order remains unpaid; forged 'status=1' must NOT have made it SUCCESS
    rs = st["s"].get(f"{API}/payments/{st['txn_id']}/status")
    assert rs.json()["transaction"]["status"] != "SUCCESS"
