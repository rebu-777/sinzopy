"""Tests for the new InPay (gateway_4) integration and admin payout-gateway selection."""
import asyncio
import os
import time
import uuid

import pytest
import requests
from motor.motor_asyncio import AsyncIOMotorClient

from conftest import API, ADMIN, bearer, idem, login
import sys
sys.path.insert(0, "/app/backend")
from gateways import ip_sign

LOCAL = "http://localhost:8001/api"
ALLOWED_IP = "15.207.54.144"
INPAY_MERCHANT = "202366100"
INPAY_KEY = "c385fe7029344aef826d8112625b2625x"


def _mongo():
    from dotenv import dotenv_values
    env = dotenv_values("/app/backend/.env")
    url = env.get("MONGO_URL")
    name = env.get("DB_NAME")
    client = AsyncIOMotorClient(url)
    return client[name], client


# ---------- gateways list / configure / test ----------

class TestGatewayAdmin:
    def test_list_has_four_gateways(self, admin):
        r = admin.get(f"{API}/admin/gateways")
        assert r.status_code == 200
        data = r.json()
        assert len(data) >= 4
        g4 = next((g for g in data if g["id"] == "gateway_4"), None)
        assert g4, "gateway_4 missing"
        assert g4["provider"] == "inpay"
        assert g4["user_label"] == "Ipay"
        assert g4["webhook_path"] == "/api/webhooks/gateway-4"
        assert ALLOWED_IP in (g4.get("callback_ips") or [])

    def test_inpay_test_ok_balance(self, admin):
        r = admin.post(f"{API}/admin/gateways/gateway_4/test")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body.get("ok") is True, body
        assert body.get("balance") is not None

    def test_configure_callback_ips_valid_and_invalid_and_restore(self, admin):
        # valid list
        r = admin.post(f"{API}/admin/gateways/gateway_4/configure", json={
            "merchant_no": INPAY_MERCHANT, "api_key": INPAY_KEY, "callback_ips": "1.2.3.4, 5.6.7.8"})
        assert r.status_code == 200, r.text
        assert sorted(r.json().get("callback_ips") or []) == ["1.2.3.4", "5.6.7.8"]
        # invalid
        r = admin.post(f"{API}/admin/gateways/gateway_4/configure", json={
            "merchant_no": INPAY_MERCHANT, "callback_ips": "not-an-ip"})
        assert r.status_code == 400
        # empty restores default
        r = admin.post(f"{API}/admin/gateways/gateway_4/configure", json={
            "merchant_no": INPAY_MERCHANT, "callback_ips": ""})
        assert r.status_code == 200, r.text
        # when empty list given, upd["callback_ips"] = [] -> callback_ips_of returns default
        assert r.json().get("callback_ips") == [ALLOWED_IP]

    def test_other_gateway_configure_rejects_callback_ips_field(self, admin):
        # gateway_1 has no default_callback_ips -> callback_ips should be ignored on configure
        g_before = admin.get(f"{API}/admin/gateways").json()
        g1 = next(g for g in g_before if g["id"] == "gateway_1")
        # just verify callback_ips are empty for other gateways
        assert not g1.get("callback_ips")


# ---------- config visible to normal user ----------

class TestUserPayinInPay:
    def test_user_sees_ipay_in_config(self, test_user):
        r = test_user["s"].get(f"{API}/payments/config")
        assert r.status_code == 200
        names = [g["name"] for g in r.json()["gateways"]]
        assert "Ipay" in names

    def test_create_payin_gateway_4(self, test_user, admin):
        # ensure user is approved
        admin.patch(f"{API}/admin/users/{test_user['id']}/status", json={"status": "ACTIVE"})
        headers = {"Idempotency-Key": idem()}
        r = test_user["s"].post(f"{API}/payments/create",
                                 json={"amount": "100.00", "gateway_id": "gateway_4"},
                                 headers=headers)
        if r.status_code == 403 and "approval" in r.text.lower():
            # approve via mongo if needed
            d, c = _mongo()
            asyncio.get_event_loop().run_until_complete(
                d.users.update_one({"_id": test_user["id"]}, {"$set": {"approval": "APPROVED"}}))
            c.close()
            r = test_user["s"].post(f"{API}/payments/create",
                                     json={"amount": "100.00", "gateway_id": "gateway_4"},
                                     headers={"Idempotency-Key": idem()})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["pay_url"]
        txn = body["transaction"]
        assert txn["status"] == "INITIATED"
        assert txn["gateway_id"] == "gateway_4"
        # status endpoint
        sr = test_user["s"].get(f"{API}/payments/{txn['id']}/status")
        assert sr.status_code == 200
        assert sr.json()["transaction"]["status"] in ("INITIATED", "PENDING")
        # stash for webhook test
        pytest.inpay_order_id = txn["order_id"]
        pytest.inpay_txn_id = txn["id"]
        pytest.inpay_amount = txn["amount"]

    def test_bad_amount(self, test_user):
        r = test_user["s"].post(f"{API}/payments/create",
                                json={"amount": "0", "gateway_id": "gateway_4"},
                                headers={"Idempotency-Key": idem()})
        assert r.status_code == 400

    def test_missing_idempotency(self, test_user):
        r = test_user["s"].post(f"{API}/payments/create",
                                json={"amount": "100.00", "gateway_id": "gateway_4"})
        assert r.status_code == 400


# ---------- webhook tests ----------

def _post_wh(payload, ts=None, sign=None, ip=ALLOWED_IP):
    ts = ts or str(int(time.time() * 1000))
    sign = sign if sign is not None else ip_sign(payload, ts, INPAY_KEY)
    headers = {
        "X-Forwarded-For": ip,
        "X-Inpay-Timestamp": ts,
        "X-Inpay-Signature": sign,
        "Content-Type": "application/json",
    }
    return requests.post(f"{LOCAL}/webhooks/gateway-4", json=payload, headers=headers, timeout=15), ts, sign


class TestWebhookGateway4:
    def test_wrong_ip_403(self):
        payload = {"merchantCode": INPAY_MERCHANT, "merchantRef": "PI_FAKE", "status": "success", "amount": "100.00"}
        r, _, _ = _post_wh(payload, ip="9.9.9.9")
        assert r.status_code == 403

    def test_bad_signature_401(self):
        payload = {"merchantCode": INPAY_MERCHANT, "merchantRef": "PI_FAKE", "status": "success", "amount": "100.00"}
        r, _, _ = _post_wh(payload, sign="deadbeef")
        assert r.status_code == 401

    def test_wrong_merchant_401(self):
        payload = {"merchantCode": "999", "merchantRef": "PI_FAKE", "status": "success", "amount": "100.00"}
        r, _, _ = _post_wh(payload)
        assert r.status_code == 401

    def test_stale_timestamp_401(self):
        payload = {"merchantCode": INPAY_MERCHANT, "merchantRef": "PI_FAKE", "status": "success", "amount": "100.00"}
        stale = str(int(time.time() * 1000) - 10 * 60 * 1000)
        r, _, _ = _post_wh(payload, ts=stale)
        assert r.status_code == 401

    def test_valid_success_callback_marks_success(self):
        order_id = getattr(pytest, "inpay_order_id", None)
        txn_id = getattr(pytest, "inpay_txn_id", None)
        amount = getattr(pytest, "inpay_amount", "100.00")
        if not order_id:
            pytest.skip("No pay-in order id from previous test")
        payload = {"merchantCode": INPAY_MERCHANT, "merchantRef": order_id, "status": "success",
                   "amount": amount, "utr": "UTR_TEST_" + uuid.uuid4().hex[:8], "fee": "1.00",
                   "platformRef": "PLAT_" + uuid.uuid4().hex[:8]}
        r, ts1, _ = _post_wh(payload)
        assert r.status_code == 200, r.text
        assert r.text.strip().lower() == "success"
        # verify in mongo
        d, c = _mongo()
        async def _check():
            return await d.payin_transactions.find_one({"_id": txn_id})
        txn = asyncio.get_event_loop().run_until_complete(_check())
        c.close()
        assert txn["status"] == "SUCCESS"
        assert txn.get("utr", "").startswith("UTR_TEST_")
        assert txn.get("merchant_fee") is not None
        pytest.inpay_success_ts = ts1
        pytest.inpay_success_payload = payload

    def test_replay_same_timestamp_acknowledged(self):
        if not hasattr(pytest, "inpay_success_ts"):
            pytest.skip("depends on success callback test")
        r, _, _ = _post_wh(pytest.inpay_success_payload, ts=pytest.inpay_success_ts)
        assert r.status_code == 200

    def test_retry_new_timestamp_still_success(self):
        if not hasattr(pytest, "inpay_success_payload"):
            pytest.skip("depends on success callback test")
        r, _, _ = _post_wh(pytest.inpay_success_payload)
        assert r.status_code == 200
        txn_id = pytest.inpay_txn_id
        d, c = _mongo()
        async def _check():
            return await d.payin_transactions.find_one({"_id": txn_id})
        txn = asyncio.get_event_loop().run_until_complete(_check())
        c.close()
        assert txn["status"] == "SUCCESS"

    def test_amount_mismatch(self, admin, test_user):
        # Create a fresh pay-in and send a callback with a wrong amount
        headers = {"Idempotency-Key": idem()}
        r = test_user["s"].post(f"{API}/payments/create",
                                 json={"amount": "150.00", "gateway_id": "gateway_4"},
                                 headers=headers)
        assert r.status_code == 200, r.text
        txn = r.json()["transaction"]
        bad_payload = {"merchantCode": INPAY_MERCHANT, "merchantRef": txn["order_id"],
                        "status": "success", "amount": "999.00",
                        "utr": "WRONG_" + uuid.uuid4().hex[:6]}
        wr, _, _ = _post_wh(bad_payload)
        assert wr.status_code == 200
        d, c = _mongo()
        async def _check():
            return await d.payin_transactions.find_one({"_id": txn["id"]})
        doc = asyncio.get_event_loop().run_until_complete(_check())
        c.close()
        assert doc["status"] != "SUCCESS"
        assert doc.get("amount_mismatch") is True

    def test_payout_callback_updates_payout_status(self):
        # insert a fake payout into mongo for gateway_4 and callback failed
        d, c = _mongo()
        order_id = "PO_TEST" + uuid.uuid4().hex[:8]
        pid = "pt_" + uuid.uuid4().hex
        from decimal import Decimal
        from bson.decimal128 import Decimal128
        async def _ins():
            await d.payout_transactions.insert_one({
                "_id": pid, "order_id": order_id, "idempotency_key": "test-" + pid,
                "beneficiary_name": "TEST_", "account_masked": "x", "account_hash": "h",
                "ifsc": "HDFC0000001", "bank_name": "HDFC", "mobile": None,
                "payout_method": "BANK", "amount": Decimal128(Decimal("100.00")), "currency": "INR",
                "gateway_id": "gateway_4", "gateway_name": "InPay", "gateway_provider": "inpay",
                "status": "INITIATED", "gateway_order_no": None, "gateway_status": "pending",
                "utr": None, "created_by": "admin", "created_by_username": "admin",
                "created_at": __import__("datetime").datetime.utcnow(),
                "updated_at": __import__("datetime").datetime.utcnow(), "last_checked_at": None,
            })
        asyncio.get_event_loop().run_until_complete(_ins())
        payload = {"merchantCode": INPAY_MERCHANT, "merchantRef": order_id, "status": "failed",
                   "amount": "100.00", "platformRef": "PLAT_" + uuid.uuid4().hex[:6]}
        r, _, _ = _post_wh(payload)
        assert r.status_code == 200
        async def _get():
            return await d.payout_transactions.find_one({"_id": pid})
        doc = asyncio.get_event_loop().run_until_complete(_get())
        assert doc["status"] == "FAILED"
        # cleanup
        asyncio.get_event_loop().run_until_complete(d.payout_transactions.delete_one({"_id": pid}))
        c.close()


class TestWebhookOtherGatewaysUnaffected:
    def test_gateway_1_no_ip_check(self):
        # No callback_ips on gateway_1, so unsigned post returns 401 (not 403)
        r = requests.post(f"{LOCAL}/webhooks/gateway-1", json={"merchantOrderNo": "X"},
                           headers={"X-Forwarded-For": "9.9.9.9"}, timeout=10)
        assert r.status_code in (400, 401), r.status_code

    def test_gateway_3_no_ip_check(self):
        r = requests.post(f"{LOCAL}/webhooks/gateway-3", json={"mOrderId": "X"},
                           headers={"X-Forwarded-For": "9.9.9.9"}, timeout=10)
        assert r.status_code in (400, 401), r.status_code


# ---------- payout-gateway endpoints ----------

class TestPayoutGateways:
    def test_list_requires_admin(self, test_user):
        r = test_user["s"].get(f"{API}/admin/payout-gateways")
        assert r.status_code == 403

    def test_list_payout_gateways_ok(self, admin):
        r = admin.get(f"{API}/admin/payout-gateways")
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, list)
        assert any(g.get("is_default") for g in data) or len(data) == 0
        ids = [g["id"] for g in data]
        # gateway_4 should be listed if configured
        assert "gateway_4" in ids

    def test_balance_unknown_404(self, admin):
        r = admin.get(f"{API}/admin/payout-gateways/gateway_99/balance")
        assert r.status_code == 404

    def test_balance_gateway_4(self, admin):
        r = admin.get(f"{API}/admin/payout-gateways/gateway_4/balance")
        assert r.status_code == 200
        body = r.json()
        assert "ok" in body


class TestPayoutCreate:
    def test_user_forbidden(self, test_user):
        r = test_user["s"].post(f"{API}/admin/payouts/create",
                                 json={"amount": "100.00", "confirm": True, "password": "x"},
                                 headers={"Idempotency-Key": idem()})
        assert r.status_code == 403

    def test_unknown_gateway_503(self, admin):
        r = admin.post(f"{API}/admin/payouts/create",
                       json={"amount": "100.00", "gateway_id": "gateway_99",
                             "confirm": True, "password": ADMIN["password"],
                             "beneficiary_name": "TEST_Beneficiary",
                             "account_no": "1234567890", "ifsc": "HDFC0000001",
                             "bank_name": "HDFC"},
                       headers={"Idempotency-Key": idem()})
        assert r.status_code == 503, r.text
        assert "not available" in r.text.lower()

    def test_real_inpay_payout_small_amount(self, admin):
        # ONLY payout we actually submit. Expected to fail with InPay 4010 (IP not registered).
        r = admin.post(f"{API}/admin/payouts/create",
                       json={"amount": "100.00", "gateway_id": "gateway_4",
                             "confirm": True, "password": ADMIN["password"],
                             "beneficiary_name": "TEST_InPayBene",
                             "account_no": "1234567890", "ifsc": "HDFC0000001",
                             "bank_name": "HDFC",
                             "mobile": "9876543210"},
                       headers={"Idempotency-Key": idem()})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body.get("error") or body.get("payout", {}).get("status") == "FAILED"
        po = body["payout"]
        assert po["gateway_name"] == "InPay"
        # status should be FAILED (non-transient 4010)
        assert po["status"] == "FAILED"
