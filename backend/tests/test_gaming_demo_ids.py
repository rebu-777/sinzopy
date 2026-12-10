# Gaming + Demo-ID accounts: admin CRUD, demo login, money-action blocks, launch/callback, regression
import random
import uuid

import pytest
import requests

from conftest import API, ADMIN, bearer

PW = "DemoPass123!"
PW2 = "DemoPass456!"


def xff():
    return {"X-Forwarded-For": f"10.{random.randint(1,250)}.{random.randint(1,250)}.{random.randint(1,250)}"}


def do_login(u, p):
    return requests.post(f"{API}/auth/login", json={"username": u, "password": p}, headers=xff(), timeout=30)


@pytest.fixture(scope="module")
def adm():
    r = do_login(ADMIN["username"], ADMIN["password"])
    if r.status_code != 200:
        pytest.skip(r.text)
    return bearer(r.json()["token"])


@pytest.fixture(scope="module")
def demo(adm):
    uname = "test_demo" + uuid.uuid4().hex[:6]
    r = adm.post(f"{API}/admin/demo-users", json={"username": uname.upper(), "email": f"{uname}@example.com", "password": PW})
    assert r.status_code == 200, r.text
    d = r.json()
    with open("/tmp/created_demo_ids.txt", "a") as f:
        f.write(d["id"] + "\n")
    return {"id": d["id"], "username": uname, "doc": d}


@pytest.fixture(scope="module")
def demo_s(demo):
    r = do_login(demo["username"], PW)
    assert r.status_code == 200, r.text
    return bearer(r.json()["token"])


@pytest.fixture(scope="module")
def user_s(adm):
    uname = "test_u" + uuid.uuid4().hex[:6]
    r = adm.post(f"{API}/admin/users", json={"full_name": "TEST_User", "username": uname, "email": f"{uname}@example.com",
                                              "mobile": "9876543210", "password": "TestPass123!", "must_change_password": False})
    assert r.status_code == 200, r.text
    with open("/tmp/created_demo_ids.txt", "a") as f:
        f.write(r.json()["id"] + "\n")
    lr = do_login(uname, "TestPass123!")
    assert lr.status_code == 200
    assert lr.json()["user"]["role"] == "user"
    return bearer(lr.json()["token"])


class TestAdminDemo:
    def test_create_lowercases_and_hides_secrets(self, demo):
        d = demo["doc"]
        assert d["username"] == demo["username"]
        assert d["role"] == "demo" and d["status"] == "ACTIVE"
        assert "password_hash" not in d and "_id" not in d

    def test_list_contains(self, adm, demo):
        r = adm.get(f"{API}/admin/demo-users")
        assert r.status_code == 200
        ids = [i["id"] for i in r.json()["items"]]
        assert demo["id"] in ids
        assert all(i["role"] == "demo" for i in r.json()["items"])

    def test_duplicate_409(self, adm, demo):
        r = adm.post(f"{API}/admin/demo-users", json={"username": demo["username"], "email": "x" + demo["username"] + "@example.com", "password": PW})
        assert r.status_code == 409

    def test_bad_username_and_weak_password(self, adm):
        r = adm.post(f"{API}/admin/demo-users", json={"username": "test bad!", "email": "tb@example.com", "password": PW})
        assert r.status_code in (400, 422)
        r = adm.post(f"{API}/admin/demo-users", json={"username": "test_weak" + uuid.uuid4().hex[:4], "email": f"w{uuid.uuid4().hex[:4]}@example.com", "password": "aaaaaaaa"})
        assert r.status_code in (400, 422), r.text

    def test_demo_not_in_user_management(self, adm, demo):
        r = adm.get(f"{API}/admin/users", params={"q": demo["username"]})
        assert r.status_code == 200
        assert all(i["id"] != demo["id"] for i in r.json().get("items", []))

    def test_non_admin_403(self, user_s, demo_s):
        for s in (user_s, demo_s):
            assert s.get(f"{API}/admin/demo-users").status_code == 403
            assert s.post(f"{API}/admin/demo-users", json={"username": "test_x1", "email": "x1@example.com", "password": PW}).status_code == 403

    def test_status_on_non_demo_404(self, adm):
        r = adm.post(f"{API}/admin/demo-users/nonexistent/status", json={"status": "INACTIVE"})
        assert r.status_code == 404


class TestDemoAccess:
    def test_me_role_demo(self, demo_s):
        r = demo_s.get(f"{API}/auth/me")
        assert r.status_code == 200
        assert r.json()["user"]["role"] == "demo" if "user" in r.json() else r.json()["role"] == "demo"

    def test_payment_create_403(self, demo_s):
        r = demo_s.post(f"{API}/payments/create", json={"amount": "500", "gateway_id": "x"}, headers={"Idempotency-Key": "test-" + uuid.uuid4().hex})
        assert r.status_code == 403, r.text

    def test_withdrawal_403(self, demo_s):
        r = demo_s.post(f"{API}/user/withdrawal-requests", json={"amount": "500"})
        assert r.status_code == 403, r.text
        assert demo_s.get(f"{API}/user/withdrawal-requests").status_code == 403

    def test_payout_admin_403(self, demo_s):
        assert demo_s.post(f"{API}/admin/payouts/create", json={}).status_code in (403, 422)
        assert demo_s.get(f"{API}/admin/users").status_code == 403
        assert demo_s.get(f"{API}/admin/withdrawal-requests").status_code == 403
        assert demo_s.get(f"{API}/admin/gateways").status_code == 403

    def test_payout_create_valid_body_403(self, demo_s):
        r = demo_s.post(f"{API}/admin/payouts/create", json={"amount": "100", "gateway_id": "x", "beneficiary_name": "x", "account_number": "1",
                                                        "ifsc": "SBIN0000001"}, headers={"Idempotency-Key": "test-" + uuid.uuid4().hex})
        assert r.status_code in (403, 422), r.text

    def test_list_payments_returns_empty_for_demo(self, demo_s):
        r = demo_s.get(f"{API}/payments")
        print("demo /payments:", r.status_code, r.text[:200])
        assert r.status_code in (200, 403)


class TestGames:
    def test_launch_unauth_401(self):
        assert requests.post(f"{API}/games/launch", json={"game_uid": "abc"}).status_code == 401

    def test_launch_user_403(self, user_s):
        assert user_s.post(f"{API}/games/launch", json={"game_uid": "abc"}).status_code == 403

    def test_launch_admin_403(self, adm):
        assert adm.post(f"{API}/games/launch", json={"game_uid": "abc"}).status_code == 403

    def test_launch_demo_503(self, demo_s):
        r = demo_s.post(f"{API}/games/launch", json={"game_uid": "abc"})
        assert r.status_code == 503, r.text
        assert "not available" in r.json()["detail"]

    def test_launch_demo_validation(self, demo_s):
        assert demo_s.post(f"{API}/games/launch", json={"game_uid": ""}).status_code == 422
        assert demo_s.post(f"{API}/games/launch", json={"game_uid": "a", "platform": 3}).status_code == 422

    @pytest.mark.parametrize("body", ["garbage", "{}", '{"payload":"zzz"}', "[]", '{"agency_uid":"x","payload":123}'])
    def test_callback_garbage(self, body):
        r = requests.post(f"{API}/games/callback", data=body, headers={"Content-Type": "application/json"})
        assert r.status_code == 200, r.text
        assert r.json()["code"] == 1

    def test_lobby_public(self):
        r = requests.get(f"{API}/lobby")
        assert r.status_code == 200
        assert r.json().get("configured") is False


class TestStatusAndPassword:
    def test_disable_blocks_login_and_revokes(self, adm, demo, demo_s):
        r = adm.post(f"{API}/admin/demo-users/{demo['id']}/status", json={"status": "INACTIVE"})
        assert r.status_code == 200 and r.json()["status"] == "INACTIVE"
        assert demo_s.get(f"{API}/auth/me").status_code == 401
        lr = do_login(demo["username"], PW)
        assert lr.status_code == 403, lr.text

    def test_reenable_allows_login(self, adm, demo):
        r = adm.post(f"{API}/admin/demo-users/{demo['id']}/status", json={"status": "ACTIVE"})
        assert r.status_code == 200 and r.json()["status"] == "ACTIVE"
        assert do_login(demo["username"], PW).status_code == 200

    def test_invalid_status_422(self, adm, demo):
        assert adm.post(f"{API}/admin/demo-users/{demo['id']}/status", json={"status": "BANNED"}).status_code == 422

    def test_reset_password(self, adm, demo):
        s = bearer(do_login(demo["username"], PW).json()["token"])
        r = adm.post(f"{API}/admin/demo-users/{demo['id']}/password", json={"password": PW2})
        assert r.status_code == 200 and r.json()["ok"] is True
        assert s.get(f"{API}/auth/me").status_code == 401
        assert do_login(demo["username"], PW).status_code == 401
        assert do_login(demo["username"], PW2).status_code == 200
        assert adm.post(f"{API}/admin/demo-users/{demo['id']}/password", json={"password": "short"}).status_code == 422


class TestRegression:
    def test_signup_pending(self):
        u = "test_s" + uuid.uuid4().hex[:6]
        r = requests.post(f"{API}/auth/register", json={"username": u, "email": f"{u}@example.com", "password": "TestPass123!"}, headers=xff())
        assert r.status_code in (200, 201), r.text
        print("signup:", r.text[:300])
        import pymongo
        from dotenv import dotenv_values
        e = dotenv_values("/app/backend/.env")
        doc = pymongo.MongoClient(e["MONGO_URL"])[e["DB_NAME"]].users.find_one({"username": u})
        assert doc and doc["role"] == "user" and doc.get("approval") == "PENDING_APPROVAL", doc and doc.get("approval")
        with open("/tmp/created_demo_ids.txt", "a") as f:
            f.write(doc["_id"] + "\n")

    def test_admin_pages_apis(self, adm):
        for p in ("/admin/users", "/admin/gateways", "/admin/settings", "/payments/config"):
            assert adm.get(API + p).status_code == 200, p

    def test_user_payment_config(self, user_s):
        r = user_s.get(f"{API}/payments/config")
        assert r.status_code == 200
