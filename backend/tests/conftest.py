import os
import uuid

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE_URL:
    for line in open("/app/frontend/.env"):
        if line.startswith("REACT_APP_BACKEND_URL="):
            BASE_URL = line.split("=", 1)[1].strip().rstrip("/")
API = BASE_URL + "/api"
MOCK = "http://127.0.0.1:8765"
from dotenv import dotenv_values
_ENV = dotenv_values("/app/backend/.env")
ADMIN = {"username": os.environ.get("ADMIN_USERNAME") or _ENV.get("ADMIN_USERNAME"), "password": os.environ.get("ADMIN_PASSWORD") or _ENV.get("ADMIN_PASSWORD")}


def login(username, password, mfa_code=None):
    body = {"username": username, "password": password}
    if mfa_code:
        body["mfa_code"] = mfa_code
    return requests.post(f"{API}/auth/login", json=body, timeout=30)


def bearer(token):
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {token}"})
    return s


def idem():
    return "test-" + uuid.uuid4().hex


@pytest.fixture(scope="session")
def admin():
    r = login(**ADMIN)
    if r.status_code != 200:
        pytest.skip(f"admin login failed {r.status_code} {r.text}")
    return bearer(r.json()["token"])


@pytest.fixture(scope="session")
def created_users(admin):
    ids = []
    yield ids
    # no delete endpoint exists: deactivate TEST users we created
    for uid in ids:
        admin.patch(f"{API}/admin/users/{uid}/status", json={"status": "INACTIVE", "reason": "TEST cleanup"})


@pytest.fixture(scope="session")
def test_user(admin, created_users):
    uname = "test_u" + uuid.uuid4().hex[:6]
    pw = "TestPass123!"
    r = admin.post(f"{API}/admin/users", json={"full_name": "TEST_User", "username": uname, "email": f"{uname}@example.com",
                                                "mobile": "9876543210", "password": pw, "must_change_password": False})
    assert r.status_code == 200, r.text
    created_users.append(r.json()["id"])
    lr = login(uname, pw)
    assert lr.status_code == 200, lr.text
    return {"id": r.json()["id"], "username": uname, "password": pw, "s": bearer(lr.json()["token"])}
