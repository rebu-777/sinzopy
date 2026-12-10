# Self-signup, admin approval workflow, withdrawal requests, game lobby API, admin access regression
import random
import uuid

import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

from conftest import API, ADMIN, idem

_ENV = dotenv_values("/app/backend/.env")
MDB = MongoClient(_ENV["MONGO_URL"])[_ENV["DB_NAME"]]
PW = "Passw0rdX1"
CREATED_USERS: list = []
CREATED_WRS: list = []


def _ip():
    return f"10.{random.randint(1, 250)}.{random.randint(1, 250)}.{random.randint(1, 250)}"


def register(username, email, password=PW, **extra):
    return requests.post(f"{API}/auth/register", json={"username": username, "email": email, "password": password, **extra},
                         headers={"X-Forwarded-For": _ip()}, timeout=30)


def login(username, password=PW):
    return requests.post(f"{API}/auth/login", json={"username": username, "password": password},
                         headers={"X-Forwarded-For": _ip()}, timeout=30)


def sess(token):
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {token}"})
    return s


def new_self_user():
    u = "test_su" + uuid.uuid4().hex[:6]
    r = register(u, f"{u}@example.com")
    assert r.status_code == 200, r.text
    doc = MDB.users.find_one({"username": u})
    CREATED_USERS.append(doc["_id"])
    return u, doc["_id"]


@pytest.fixture(scope="module")
def adm():
    r = login(ADMIN["username"], ADMIN["password"])
    assert r.status_code == 200, r.text
    return sess(r.json()["token"])


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    had_game = MDB.system_settings.find_one({"_id": "game_api"})
    yield
    if CREATED_WRS:
        MDB.withdrawal_requests.delete_many({"_id": {"$in": CREATED_WRS}})
    if CREATED_USERS:
        MDB.withdrawal_requests.delete_many({"user_id": {"$in": CREATED_USERS}})
        MDB.sessions.delete_many({"user_id": {"$in": CREATED_USERS}})
        MDB.users.delete_many({"_id": {"$in": CREATED_USERS}})
    if had_game is None:
        MDB.system_settings.delete_one({"_id": "game_api"})


@pytest.fixture(scope="module")
def approved_user(adm):
    u, uid = new_self_user()
    r = adm.post(f"{API}/admin/users/{uid}/approve", json={})
    assert r.status_code == 200, r.text
    lr = login(u)
    assert lr.status_code == 200
    return {"u": u, "id": uid, "s": sess(lr.json()["token"])}


# ---------------- Register
class TestRegister:
    def test_bad_username(self):
        r = register("Bad User!", "bu@example.com")
        assert r.status_code in (400, 422)

    def test_bad_email(self):
        r = register("test_bademail", "not-an-email")
        assert r.status_code == 422

    def test_weak_password(self):
        r = register("test_weakpw", "weak@example.com", "password")
        assert r.status_code == 400
        assert "letters and numbers" in r.json()["detail"]

    def test_success_and_role_ignored_and_duplicate(self):
        u = "test_su" + uuid.uuid4().hex[:6]
        r = register(u, f"{u}@example.com", role="admin", approval="APPROVED")
        assert r.status_code == 200, r.text
        assert "approval" in r.json()["message"].lower()
        doc = MDB.users.find_one({"username": u})
        CREATED_USERS.append(doc["_id"])
        assert doc["role"] == "user" and doc["approval"] == "PENDING_APPROVAL" and doc["signup_source"] == "self"
        assert register(u, "other_" + u + "@example.com").status_code == 409
        assert register("x" + u, f"{u}@example.com").status_code == 409
        assert register(u.upper(), "z" + u + "@example.com").status_code == 409


# ---------------- Pending user restrictions + approval transitions
class TestPendingAndApproval:
    def test_pending_flow(self, adm):
        u, uid = new_self_user()
        lr = login(u)
        assert lr.status_code == 200, lr.text
        s = sess(lr.json()["token"])
        me = s.get(f"{API}/auth/me").json()
        assert me["approval"] == "PENDING_APPROVAL" and me["signup_source"] == "self"
        r = s.post(f"{API}/payments/create", json={"amount": "500.00"}, headers={"Idempotency-Key": idem()})
        assert r.status_code == 403 and "approval" in r.json()["detail"].lower(), r.text
        r = s.post(f"{API}/user/withdrawal-requests", json={"amount": "500", "beneficiary_name": "Test Name", "account_no": "1234567890",
                                                            "ifsc": "HDFC0001234", "bank_name": "HDFC"})
        assert r.status_code == 403
        assert s.get(f"{API}/admin/users").status_code == 403
        # approve
        r = adm.post(f"{API}/admin/users/{uid}/approve", json={"reason": "TEST ok"})
        assert r.status_code == 200 and r.json()["approval"] == "APPROVED"
        assert adm.post(f"{API}/admin/users/{uid}/approve", json={}).status_code == 409
        assert adm.post(f"{API}/admin/users/{uid}/reject", json={}).status_code == 409
        assert adm.post(f"{API}/admin/users/{uid}/reactivate", json={}).status_code == 409
        h = adm.get(f"{API}/admin/users/{uid}/history").json()
        assert h["approval"] == "APPROVED" and h["history"][0]["action"] == "approve" and h["history"][0]["reason"] == "TEST ok"
        assert MDB.admin_audit_logs.find_one({"action": "user.approve", "target_id": uid})
        assert s.get(f"{API}/auth/me").json()["approval"] == "APPROVED"
        # suspend revokes session
        r = adm.post(f"{API}/admin/users/{uid}/suspend", json={"reason": "TEST"})
        assert r.status_code == 200 and r.json()["approval"] == "SUSPENDED"
        assert s.get(f"{API}/auth/me").status_code in (401, 403)
        lr2 = login(u)
        assert lr2.status_code == 403 and "suspended" in lr2.json()["detail"].lower()
        assert adm.post(f"{API}/admin/users/{uid}/reactivate", json={}).status_code == 200
        assert login(u).status_code == 200

    def test_reject_path(self, adm):
        u, uid = new_self_user()
        lr = login(u)
        s = sess(lr.json()["token"])
        r = adm.post(f"{API}/admin/users/{uid}/reject", json={"reason": "TEST no"})
        assert r.status_code == 200 and r.json()["approval"] == "REJECTED"
        assert s.get(f"{API}/auth/me").status_code in (401, 403)
        lr = login(u)
        assert lr.status_code == 403 and "not approved" in lr.json()["detail"].lower()
        assert adm.post(f"{API}/admin/users/{uid}/approve", json={}).status_code == 409

    def test_counts_and_filter(self, adm):
        c = adm.get(f"{API}/admin/user-counts").json()
        for k in ("total", "approved", "pending", "rejected", "suspended"):
            assert isinstance(c[k], int)
        assert c["total"] == c["approved"] + c["pending"] + c["rejected"] + c["suspended"]
        items = adm.get(f"{API}/admin/users", params={"approval": "PENDING_APPROVAL", "page_size": 200}).json()["items"]
        assert all(i["approval"] == "PENDING_APPROVAL" for i in items)
        items = adm.get(f"{API}/admin/users", params={"approval": "APPROVED", "page_size": 200}).json()["items"]
        assert all(i["approval"] == "APPROVED" for i in items)


# ---------------- Admin-created users keep old behaviour
class TestAdminCreatedUser:
    def test_admin_created(self, adm):
        u = "test_ac" + uuid.uuid4().hex[:6]
        r = adm.post(f"{API}/admin/users", json={"full_name": "TEST_AC", "username": u, "email": f"{u}@example.com",
                                                 "mobile": "9876543210", "password": PW, "must_change_password": False})
        assert r.status_code == 200, r.text
        uid = r.json()["id"]
        CREATED_USERS.append(uid)
        assert r.json()["approval"] == "APPROVED" and r.json()["signup_source"] == "admin"
        assert "approval" not in MDB.users.find_one({"_id": uid})
        assert adm.post(f"{API}/admin/users/{uid}/approve", json={}).status_code == 400
        assert adm.post(f"{API}/admin/users/{uid}/suspend", json={}).status_code == 400
        s = sess(login(u).json()["token"])
        me = s.get(f"{API}/auth/me").json()
        assert me["approval"] == "APPROVED" and me["signup_source"] == "admin"
        g = s.get(f"{API}/user/withdrawal-requests")
        assert g.status_code == 200 and g.json()["items"] == []
        p = s.post(f"{API}/user/withdrawal-requests", json={"amount": "500", "beneficiary_name": "Test Name", "account_no": "1234567890",
                                                            "ifsc": "HDFC0001234", "bank_name": "HDFC"})
        assert p.status_code == 403
        assert s.get(f"{API}/payments/config").status_code == 200
        assert s.get(f"{API}/admin/withdrawal-requests").status_code == 403
        assert s.get(f"{API}/admin/game-api").status_code == 403


# ---------------- Withdrawal requests
WR = {"beneficiary_name": "TEST Bene", "account_no": "123456789012", "ifsc": "HDFC0001234", "bank_name": "HDFC Bank"}


class TestWithdrawals:
    def test_validations(self, adm):
        u, uid = new_self_user()
        adm.post(f"{API}/admin/users/{uid}/approve", json={})
        s = sess(login(u).json()["token"])
        st = MDB.system_settings.find_one({"_id": "global"})
        mn, mx = st["payout_min"].to_decimal(), st["payout_max"].to_decimal()
        assert s.post(f"{API}/user/withdrawal-requests", json={**WR, "amount": str(mn - 1)}).status_code == 400
        assert s.post(f"{API}/user/withdrawal-requests", json={**WR, "amount": str(mx + 1)}).status_code == 400
        assert s.post(f"{API}/user/withdrawal-requests", json={**WR, "amount": str(mn), "ifsc": "HDFC1234567"}).status_code == 400
        assert s.post(f"{API}/user/withdrawal-requests", json={**WR, "amount": str(mn), "account_no": "12ab5678"}).status_code == 400

    def test_create_list_limit_and_admin_flow(self, approved_user, adm):
        s = approved_user["s"]
        st = MDB.system_settings.find_one({"_id": "global"})
        amt = str(st["payout_min"].to_decimal())
        ids = []
        for i in range(3):
            r = s.post(f"{API}/user/withdrawal-requests", json={**WR, "amount": amt, "account_no": f"12345678901{i}"})
            assert r.status_code == 200, r.text
            d = r.json()
            CREATED_WRS.append(d["id"])
            ids.append(d["id"])
            assert d["status"] == "REQUESTED"
            assert "1234567890" not in d["beneficiary"]["account_masked"]
            assert "account_no_enc" not in str(d)
        r = s.post(f"{API}/user/withdrawal-requests", json={**WR, "amount": amt})
        assert r.status_code == 409
        lst = s.get(f"{API}/user/withdrawal-requests").json()
        assert lst["total"] == 3 and {x["id"] for x in lst["items"]} == set(ids)
        # admin list
        al = adm.get(f"{API}/admin/withdrawal-requests", params={"q": approved_user["u"]}).json()
        assert al["total"] == 3
        # payout for un-approved request -> 409
        body = {"amount": amt, "withdrawal_request_id": ids[0], "confirm": True, "password": ADMIN["password"]}
        r = adm.post(f"{API}/admin/payouts/create", json=body, headers={"Idempotency-Key": idem()})
        assert r.status_code == 409, r.text
        # approve / reject
        r = adm.post(f"{API}/admin/withdrawal-requests/{ids[0]}/approve", json={})
        assert r.status_code == 200 and r.json()["status"] == "APPROVED"
        r = adm.post(f"{API}/admin/withdrawal-requests/{ids[1]}/reject", json={"reason": "TEST bad bank"})
        assert r.status_code == 200 and r.json()["status"] == "REJECTED" and r.json()["reject_reason"] == "TEST bad bank"
        assert adm.post(f"{API}/admin/withdrawal-requests/{ids[0]}/reject", json={}).status_code == 409
        assert adm.post(f"{API}/admin/withdrawal-requests/{ids[1]}/approve", json={}).status_code == 409
        assert adm.post(f"{API}/admin/withdrawal-requests/{ids[0]}/reopen").status_code == 409
        # amount mismatch -> 400 (no gateway call made)
        body = {"amount": str(st["payout_min"].to_decimal() + 1), "withdrawal_request_id": ids[0], "confirm": True, "password": ADMIN["password"]}
        r = adm.post(f"{API}/admin/payouts/create", json=body, headers={"Idempotency-Key": idem()})
        assert r.status_code == 400 and "equal" in r.json()["detail"], r.text
        assert MDB.withdrawal_requests.find_one({"_id": ids[0]})["payout_id"] is None
        # user sees statuses
        m = {x["id"]: x for x in s.get(f"{API}/user/withdrawal-requests").json()["items"]}
        assert m[ids[0]]["status"] == "APPROVED" and m[ids[1]]["status"] == "REJECTED" and m[ids[1]]["reject_reason"] == "TEST bad bank"
        # admin status filter
        rej = adm.get(f"{API}/admin/withdrawal-requests", params={"status": "REJECTED", "q": approved_user["u"]}).json()
        assert rej["total"] == 1
        # beneficiary reveal
        b = adm.get(f"{API}/admin/withdrawal-requests/{ids[0]}/beneficiary").json()
        assert b["account_no"] == "123456789010"
        # rejected one frees slot -> new request allowed
        r = s.post(f"{API}/user/withdrawal-requests", json={**WR, "amount": amt})
        assert r.status_code == 200
        CREATED_WRS.append(r.json()["id"])


# ---------------- Game lobby API
class TestGameApi:
    def test_lobby_public_unconfigured(self):
        r = requests.get(f"{API}/lobby", timeout=30)
        assert r.status_code == 200
        assert "configured" in r.json()

    def test_admin_game_api(self, adm):
        r = adm.put(f"{API}/admin/game-api", json={"server_url": "http://example.invalid"})
        assert r.status_code == 400
        r = adm.put(f"{API}/admin/game-api", json={"server_url": "https://example.invalid", "agency_uid": "TESTAGENCY123456",
                                                   "aes_key": "TESTAESKEY0123456789"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["configured"] is True and "TESTAGENCY123456" not in str(d) and "TESTAESKEY" not in str(d) and d["aes_key_set"]
        g = adm.get(f"{API}/admin/game-api").json()
        assert "TESTAGENCY123456" not in str(g) and "TESTAESKEY" not in str(g)
        t = adm.post(f"{API}/admin/game-api/test", timeout=60)
        assert t.status_code == 200 and t.json()["ok"] is False
        lb = requests.get(f"{API}/lobby", timeout=60)
        assert lb.status_code == 200 and lb.json()["configured"] is True
        assert "TESTAGENCY" not in lb.text and "example.invalid" not in lb.text
        r = adm.put(f"{API}/admin/game-api", json={"server_url": ""})
        assert r.status_code == 200 and r.json()["configured"] is False
        assert requests.get(f"{API}/lobby", timeout=30).json()["configured"] is False


# ---------------- Regression
class TestRegression:
    def test_admin_endpoints(self, adm):
        assert adm.get(f"{API}/auth/me").json()["role"] == "admin"
        assert adm.get(f"{API}/admin/users").status_code == 200
        for p in ("/admin/payins", "/admin/dashboard", "/admin/withdrawal-requests"):
            r = adm.get(f"{API}{p}")
            print(p, r.status_code)
            assert r.status_code in (200, 404)

    def test_unauth(self):
        assert requests.get(f"{API}/admin/users").status_code == 401
        assert requests.get(f"{API}/user/withdrawal-requests").status_code == 401
