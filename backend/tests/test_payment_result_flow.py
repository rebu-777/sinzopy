"""Tests for payment-result flow fixes: gw_money, apply_gateway_result, status endpoint ownership."""
import sys, asyncio, os, uuid, datetime
sys.path.insert(0, "/app/backend")
from decimal import Decimal
import pytest
import requests
from bson.decimal128 import Decimal128

from core import gw_money, db, new_id, now, d128
from transactions import apply_gateway_result

from tests.conftest import API, login, bearer  # noqa


# ---- core.gw_money unit ----
def test_gw_money_four_decimals():
    assert gw_money("35.0000") == Decimal("35.00")
    assert gw_money("500.0000") == Decimal("500.00")
    assert gw_money("12.345") == Decimal("12.35")


# ---- apply_gateway_result accepts merchant_fee with 4 decimals ----
def test_apply_gateway_result_merchant_fee_4_decimals(event_loop=None):
    async def _run():
        txn_id = new_id()
        doc = {"_id": txn_id, "order_id": "PI_TEST_" + uuid.uuid4().hex[:8],
               "user_id": "u", "username": "u", "amount": d128(Decimal("500.00")),
               "currency": "INR", "gateway_id": "gateway_1", "gateway_name": "YLpay",
               "gateway_provider": "ylpay", "payment_method": "UPI", "status": "PENDING",
               "gateway_order_no": None, "gateway_status": None, "utr": None,
               "pay_url": "https://example.com/pay", "idempotency_key": "test-"+uuid.uuid4().hex,
               "created_at": now(), "updated_at": now(), "last_checked_at": None}
        await db.payin_transactions.insert_one(doc)
        try:
            result = {"status": "SUCCESS", "gateway_status": "SUCCESS", "amount": "500.0000",
                      "merchant_fee": "35.0000", "utr": "TESTUTR001"}
            updated = await apply_gateway_result("payin", doc, result, "test")
            assert updated["status"] == "SUCCESS"
            assert updated["merchant_fee"].to_decimal() == Decimal("35.00")
            assert updated["utr"] == "TESTUTR001"
        finally:
            await db.payin_transactions.delete_one({"_id": txn_id})
            await db.transaction_status_history.delete_many({"txn_id": txn_id})

    asyncio.get_event_loop().run_until_complete(_run())


# ---- API ownership + status polling ----

@pytest.fixture(scope="module")
def payin_fixture(admin):
    # create TEST_ user
    uname = "test_pr" + uuid.uuid4().hex[:6]
    pw = "TestPass123!"
    r = admin.post(f"{API}/admin/users", json={"full_name": "TEST_PR", "username": uname,
                   "email": f"{uname}@example.com", "mobile": "9876543210", "password": pw,
                   "must_change_password": False})
    assert r.status_code == 200, r.text
    uid = r.json()["id"]
    s = bearer(login(uname, pw).json()["token"])

    # another user for cross-user negative test
    uname2 = "test_pr" + uuid.uuid4().hex[:6]
    r2 = admin.post(f"{API}/admin/users", json={"full_name": "TEST_PR2", "username": uname2,
                    "email": f"{uname2}@example.com", "mobile": "9876543211", "password": pw,
                    "must_change_password": False})
    uid2 = r2.json()["id"]
    s2 = bearer(login(uname2, pw).json()["token"])

    # insert PENDING payin directly in Mongo
    async def _insert():
        doc = {"_id": new_id(), "order_id": "PI_TEST_" + uuid.uuid4().hex[:8].upper(),
               "user_id": uid, "username": uname, "amount": d128(Decimal("500.00")),
               "currency": "INR", "gateway_id": "gateway_1", "gateway_name": "YLpay",
               "gateway_provider": "ylpay", "payment_method": "UPI", "status": "PENDING",
               "gateway_order_no": None, "gateway_status": None, "utr": None,
               "pay_url": "https://example.com/pay/test",
               "idempotency_key": "test-" + uuid.uuid4().hex,
               "created_at": now(), "updated_at": now(), "last_checked_at": None}
        await db.payin_transactions.insert_one(doc)
        return doc
    doc = asyncio.get_event_loop().run_until_complete(_insert())

    yield {"user_session": s, "other_session": s2, "txn_id": doc["_id"],
           "uid": uid, "uid2": uid2, "uname": uname, "uname2": uname2}

    async def _cleanup():
        await db.payin_transactions.delete_many({"user_id": {"$in": [uid, uid2]}})
        await db.transaction_status_history.delete_many({"txn_id": doc["_id"]})
    asyncio.get_event_loop().run_until_complete(_cleanup())
    admin.patch(f"{API}/admin/users/{uid}/status", json={"status": "INACTIVE", "reason": "TEST cleanup"})
    admin.patch(f"{API}/admin/users/{uid2}/status", json={"status": "INACTIVE", "reason": "TEST cleanup"})


def test_status_owner_pending(payin_fixture):
    s = payin_fixture["user_session"]
    r = s.get(f"{API}/payments/{payin_fixture['txn_id']}/status")
    assert r.status_code == 200, r.text
    txn = r.json()["transaction"]
    assert txn["id"] == payin_fixture["txn_id"]
    assert txn["status"] in ("PENDING", "INITIATED", "CREATED")
    assert txn["pay_url"] == "https://example.com/pay/test"


def test_status_other_user_forbidden(payin_fixture):
    s2 = payin_fixture["other_session"]
    r = s2.get(f"{API}/payments/{payin_fixture['txn_id']}/status")
    assert r.status_code in (403, 404)


def test_status_transition_to_success(payin_fixture):
    # Flip to SUCCESS directly in Mongo, poll status
    async def _upd():
        await db.payin_transactions.update_one(
            {"_id": payin_fixture["txn_id"]},
            {"$set": {"status": "SUCCESS", "utr": "TESTUTR999", "updated_at": now()}})
    asyncio.get_event_loop().run_until_complete(_upd())
    s = payin_fixture["user_session"]
    r = s.get(f"{API}/payments/{payin_fixture['txn_id']}/status")
    assert r.status_code == 200
    txn = r.json()["transaction"]
    assert txn["status"] == "SUCCESS"
    assert txn["utr"] == "TESTUTR999"
