"""Regression suite for PayGate (pay-in, payouts, webhooks, gateways, admin). Run serially: pytest -n 0"""
import time
import uuid

import pyotp
import pytest
import requests

from conftest import API, MOCK, ADMIN, login, bearer, idem


def settle(order_id, status="SUCCESS", **kw):
    return requests.post(f"{MOCK}/__test/settle", json={"merchantOrderNo": order_id, "status": status, **kw}, timeout=30).json()


def create_payin(s, amount="500.00", key=None):
    return s.post(f"{API}/payments/create", json={"amount": amount}, headers={"Idempotency-Key": key or idem()})


# ---------------- Auth
class TestAuth:
    def test_admin_login_and_me(self, admin):
        r = admin.get(f"{API}/auth/me")
        assert r.status_code == 200 and r.json()["role"] == "admin" and "password_hash" not in r.json()

    def test_wrong_password(self):
        r = login("admin", "WrongPass999")
        assert r.status_code == 401 and "Invalid" in r.json()["detail"]

    def test_unauthenticated(self):
        assert requests.get(f"{API}/auth/me").status_code == 401
        assert requests.get(f"{API}/admin/users").status_code == 401
        assert requests.post(f"{API}/payments/create", json={"amount": "500"}).status_code == 401

    def test_no_signup_endpoint(self):
        r = requests.post(f"{API}/auth/signup", json={"username": "x", "password": "y"})
        assert r.status_code in (404, 405)

    def test_csrf_cookie_post_without_header(self):
        s = requests.Session()
        r = s.post(f"{API}/auth/login", json=ADMIN)
        assert r.status_code == 200
        assert "pg_session" in s.cookies and "pg_csrf" in s.cookies
        r2 = s.patch(f"{API}/admin/settings", json={})
        assert r2.status_code == 403 and "CSRF" in r2.json()["detail"]
        r3 = s.patch(f"{API}/admin/settings", json={}, headers={"X-CSRF-Token": s.cookies["pg_csrf"]})
        assert r3.status_code == 200
        s.post(f"{API}/auth/logout", headers={"X-CSRF-Token": s.cookies["pg_csrf"]})


# ---------------- Role isolation
class TestRoles:
    def test_user_cannot_hit_admin(self, test_user):
        s = test_user["s"]
        for path in ("/admin/users", "/admin/dashboard", "/admin/payouts", "/admin/gateways", "/admin/audit-logs"):
            assert s.get(f"{API}{path}").status_code == 403, path

    def test_user_cannot_create_payout(self, test_user):
        r = test_user["s"].post(f"{API}/admin/payouts/create", json={"amount": "100", "password": "x", "confirm": True},
                                headers={"Idempotency-Key": idem()})
        assert r.status_code == 403

    def test_admin_cannot_create_payin(self, admin):
        assert create_payin(admin).status_code == 403

    def test_user_cannot_see_other_payment(self, admin, test_user):
        items = admin.get(f"{API}/payments", params={"page_size": 50}).json()["items"]
        other = [i for i in items if i["user_id"] != test_user["id"]]
        if not other:
            pytest.skip("no other user's payment")
        assert test_user["s"].get(f"{API}/payments/{other[0]['id']}").status_code == 404
        mine = test_user["s"].get(f"{API}/payments").json()["items"]
        assert all(i["user_id"] == test_user["id"] for i in mine)


# ---------------- User management
class TestUserManagement:
    def test_create_edit_suspend_reset(self, admin, created_users):
        uname = "test_m" + uuid.uuid4().hex[:6]
        r = admin.post(f"{API}/admin/users", json={"full_name": "TEST_Must", "username": uname, "email": f"{uname}@example.com",
                                                    "mobile": "9876543211", "password": "Initial123"})
        assert r.status_code == 200 and r.json()["must_change_password"] is True
        uid = r.json()["id"]
        created_users.append(uid)
        # duplicate
        assert admin.post(f"{API}/admin/users", json={"full_name": "TEST_Dup", "username": uname, "email": f"x{uname}@example.com",
                                                       "mobile": "9876543211", "password": "Initial123"}).status_code == 409
        # edit
        e = admin.patch(f"{API}/admin/users/{uid}", json={"full_name": "TEST_Edited"})
        assert e.status_code == 200 and e.json()["full_name"] == "TEST_Edited"
        assert admin.get(f"{API}/admin/users/{uid}").json()["full_name"] == "TEST_Edited"
        # login, then change password
        lr = login(uname, "Initial123")
        assert lr.status_code == 200 and lr.json()["user"]["must_change_password"] is True
        us = bearer(lr.json()["token"])
        cp = us.post(f"{API}/auth/change-password", json={"current_password": "Initial123", "new_password": "Changed123"})
        assert cp.status_code == 200
        assert us.get(f"{API}/auth/me").json()["must_change_password"] is False
        # suspend -> session revoked, login blocked
        st = admin.patch(f"{API}/admin/users/{uid}/status", json={"status": "SUSPENDED", "reason": "TEST"})
        assert st.status_code == 200 and st.json()["status"] == "SUSPENDED"
        assert us.get(f"{API}/auth/me").status_code in (401, 403)
        bl = login(uname, "Changed123")
        assert bl.status_code == 403 and "suspended" in bl.json()["detail"]
        # reactivate + reset
        admin.patch(f"{API}/admin/users/{uid}/status", json={"status": "ACTIVE"})
        rp = admin.post(f"{API}/admin/users/{uid}/reset-password", json={"new_password": "Reset1234"})
        assert rp.status_code == 200
        lr2 = login(uname, "Reset1234")
        assert lr2.status_code == 200 and lr2.json()["user"]["must_change_password"] is True

    def test_weak_password_rejected(self, admin):
        r = admin.post(f"{API}/admin/users", json={"full_name": "TEST_W", "username": "test_weak" + uuid.uuid4().hex[:4],
                                                    "email": "w@example.com", "mobile": "9876543211", "password": "abcdefgh"})
        assert r.status_code == 400


# ---------------- Pay-in + webhook
class TestPayin:
    def test_config(self, test_user):
        r = test_user["s"].get(f"{API}/payments/config")
        assert r.status_code == 200 and {"payin_min", "payin_max", "payin_step"} <= set(r.json())

    def test_validation(self, test_user):
        s = test_user["s"]
        cfg = s.get(f"{API}/payments/config").json()
        assert create_payin(s, "0").status_code == 400
        assert create_payin(s, "10.555").status_code == 400
        assert create_payin(s, "abc").status_code == 400
        assert create_payin(s, str(float(cfg["payin_max"]) + 1)).status_code == 400
        assert s.post(f"{API}/payments/create", json={"amount": "500"}).status_code == 400  # missing idem key

    def test_create_idempotent_and_webhook_success(self, test_user):
        s = test_user["s"]
        key = idem()
        r = create_payin(s, "500.00", key)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["duplicate"] is False and d["pay_url"].startswith(MOCK) and d["transaction"]["status"] == "INITIATED"
        txn = d["transaction"]
        r2 = create_payin(s, "500.00", key)
        assert r2.json()["duplicate"] is True and r2.json()["transaction"]["id"] == txn["id"]
        # bad signature
        bad = settle(txn["order_id"], "SUCCESS", utr="UTR000000000001", sign_key="WRONG")
        assert bad["http"] == 401, bad
        assert s.get(f"{API}/payments/{txn['id']}").json()["transaction"]["status"] == "INITIATED"
        # amount mismatch
        mm = settle(txn["order_id"], "SUCCESS", utr="UTR000000000002", amount="1.00")
        assert mm["http"] == 200, mm
        t = s.get(f"{API}/payments/{txn['id']}").json()["transaction"]
        assert t["status"] != "SUCCESS"
        # good webhook
        ok = settle(txn["order_id"], "SUCCESS", utr="UTR123456789012")
        assert ok["http"] == 200 and ok["body"] == "success", ok
        t = s.get(f"{API}/payments/{txn['id']}").json()["transaction"]
        assert t["status"] == "SUCCESS" and t["utr"] == "UTR123456789012"
        # replay nonce with FAILED -> ignored
        rp = settle(txn["order_id"], "FAILED", utr="UTR123456789012", nonce=ok["nonce"])
        assert rp["http"] == 200
        assert s.get(f"{API}/payments/{txn['id']}").json()["transaction"]["status"] == "SUCCESS"
        pytest.payin_mm_id = txn["id"]

    def test_amount_mismatch_flag_admin(self, admin):
        t = admin.get(f"{API}/payments/{pytest.payin_mm_id}").json()["transaction"]
        assert t.get("amount_mismatch") is True

    def test_status_check_no_notify(self, test_user):
        s = test_user["s"]
        txn = create_payin(s, "700.00").json()["transaction"]
        settle(txn["order_id"], "SUCCESS", utr="UTR999988887777", notify=False)
        r = s.get(f"{API}/payments/{txn['id']}/status")
        assert r.status_code == 200
        t = r.json()["transaction"]
        assert t["status"] == "SUCCESS" and t["utr"] == "UTR999988887777"
        assert "gateway_response" not in t and "gateway_id" not in t

    def test_settings_limit_affects_payin(self, admin, test_user):
        orig = admin.get(f"{API}/admin/settings").json()
        try:
            r = admin.patch(f"{API}/admin/settings", json={"payin_max": "600"})
            assert r.status_code == 200
            assert test_user["s"].get(f"{API}/payments/config").json()["payin_max"] == "600.00"
            e = create_payin(test_user["s"], "650")
            assert e.status_code == 400 and "600" in e.json()["detail"]
            assert admin.patch(f"{API}/admin/settings", json={"payin_min": "1000"}).status_code == 400
        finally:
            admin.patch(f"{API}/admin/settings", json={"payin_max": orig["payin_max"]})


# ---------------- Gateways
class TestGateways:
    def test_list_and_test(self, admin):
        gws = admin.get(f"{API}/admin/gateways").json()
        assert [g["id"] for g in gws] == ["gateway_1", "gateway_2"]
        assert "credentials_enc" not in gws[0] and gws[0]["api_key_masked"] != "TESTKEY"
        t = admin.post(f"{API}/admin/gateways/gateway_1/test").json()
        assert t["ok"] is True and t["balance"], t

    def test_gateway2_blocked(self, admin):
        assert admin.patch(f"{API}/admin/gateways/gateway_2/status", json={"enabled": True}).status_code == 400
        assert admin.patch(f"{API}/admin/gateways/active", json={"gateway_id": "gateway_2"}).status_code == 400
        assert admin.post(f"{API}/admin/gateways/gateway_2/configure", json={"merchant_no": "x", "api_key": "y", "base_url": "https://x.com"}).status_code == 400

    def test_disable_active_gives_503(self, admin, test_user):
        try:
            r = admin.patch(f"{API}/admin/gateways/gateway_1/status", json={"enabled": False})
            assert r.status_code == 200 and r.json()["enabled"] is False
            p = create_payin(test_user["s"], "500")
            assert p.status_code == 503 and "disabled" in p.json()["detail"]
        finally:
            assert admin.patch(f"{API}/admin/gateways/gateway_1/status", json={"enabled": True}).status_code == 200

    def test_active_switch_audited(self, admin):
        r = admin.patch(f"{API}/admin/gateways/active", json={"gateway_id": "gateway_1"})
        assert r.status_code == 200
        logs = admin.get(f"{API}/admin/audit-logs", params={"action": "gateway.active_changed"}).json()
        assert logs["total"] >= 1


# ---------------- Payouts
def payout_body(**kw):
    b = {"beneficiary_name": "TEST_Ben", "account_no": "12345678" + str(int(time.time() * 1000))[-6:], "ifsc": "HDFC0001234",
         "bank_name": "HDFC", "amount": "150.00", "confirm": True, "password": ADMIN["password"]}
    b.update(kw)
    return b


class TestPayouts:
    def test_validation_and_auth(self, admin):
        h = {"Idempotency-Key": idem()}
        assert admin.post(f"{API}/admin/payouts/create", json=payout_body(password="Wrong123"), headers=h).status_code == 403
        assert admin.post(f"{API}/admin/payouts/create", json=payout_body(confirm=False), headers={"Idempotency-Key": idem()}).status_code == 400
        r = admin.post(f"{API}/admin/payouts/create", json=payout_body(ifsc="ABC123"), headers={"Idempotency-Key": idem()})
        assert r.status_code == 400 and "IFSC" in r.json()["detail"]
        s = admin.get(f"{API}/admin/settings").json()
        r = admin.post(f"{API}/admin/payouts/create", json=payout_body(amount=str(float(s["payout_max"]) + 1)), headers={"Idempotency-Key": idem()})
        assert r.status_code == 400

    def test_create_duplicate_success_reverse(self, admin):
        body = payout_body()
        key = idem()
        r = admin.post(f"{API}/admin/payouts/create", json=body, headers={"Idempotency-Key": key})
        assert r.status_code == 200, r.text
        p = r.json()["payout"]
        assert p["status"] == "INITIATED" and "account_no_enc" not in p and p["account_masked"] != body["account_no"]
        assert admin.post(f"{API}/admin/payouts/create", json=body, headers={"Idempotency-Key": key}).json()["duplicate"] is True
        d = admin.post(f"{API}/admin/payouts/create", json=body, headers={"Idempotency-Key": idem()})
        assert d.status_code == 409
        ok = settle(p["order_id"], "SUCCESS", utr="UTRPO0000000001")
        assert ok["http"] == 200, ok
        assert admin.get(f"{API}/admin/payouts/{p['id']}").json()["payout"]["status"] == "SUCCESS"
        settle(p["order_id"], "FAILED", notify=False)
        st = admin.get(f"{API}/admin/payouts/{p['id']}/status").json()
        assert st["payout"]["status"] == "REVERSED", st


# ---------------- Dashboard, reports, exports
class TestReports:
    def test_dashboard(self, admin):
        r = admin.get(f"{API}/admin/dashboard")
        assert r.status_code == 200 and isinstance(r.json(), dict)
        r2 = admin.get(f"{API}/admin/dashboard", params={"date_from": "2020-01-01T00:00:00Z", "date_to": "2020-01-02T00:00:00Z"})
        assert r2.status_code == 200
        pytest.dash = (r.json(), r2.json())

    def test_reports_and_transactions(self, admin):
        for g in ("gateway", "user"):
            r = admin.get(f"{API}/admin/reports", params={"group": g})
            assert r.status_code == 200, r.text
        t = admin.get(f"{API}/admin/transactions")
        assert t.status_code == 200 and t.json()["total"] >= 1
        assert admin.get(f"{API}/admin/transactions", params={"type": "PAYOUT"}).status_code == 200

    def test_exports(self, admin):
        c = admin.get(f"{API}/admin/export", params={"fmt": "csv", "kind": "all"})
        assert c.status_code == 200 and "text/csv" in c.headers["content-type"] and c.text.startswith("Type,")
        x = admin.get(f"{API}/admin/export", params={"fmt": "xlsx", "kind": "payin"})
        assert x.status_code == 200 and x.content[:2] == b"PK"


# ---------------- MFA (enables then disables)
class TestMFA:
    def test_mfa_flow(self, admin):
        r = admin.post(f"{API}/auth/mfa/setup")
        assert r.status_code == 200, r.text
        secret = r.json()["secret"]
        assert admin.post(f"{API}/auth/mfa/enable", json={"code": "000000"}).status_code == 400
        assert admin.post(f"{API}/auth/mfa/enable", json={"code": pyotp.TOTP(secret).now()}).status_code == 200
        try:
            l1 = login(**ADMIN)
            assert l1.status_code == 200 and l1.json().get("mfa_required") is True and "token" not in l1.json()
            assert login(**ADMIN, mfa_code="123456").status_code == 401
            l3 = login(**ADMIN, mfa_code=pyotp.TOTP(secret).now())
            assert l3.status_code == 200 and l3.json()["token"]
        finally:
            d = admin.post(f"{API}/auth/mfa/disable", json={"password": ADMIN["password"], "code": pyotp.TOTP(secret).now()})
            assert d.status_code == 200, d.text
        assert admin.get(f"{API}/auth/me").json()["mfa_enabled"] is False
