"""Verify user_label rename: Ypay / Apay on /api/payments/config, admin gateways unchanged."""
import os
import requests
import pytest
from pathlib import Path

def _load_url():
    url = os.environ.get("REACT_APP_BACKEND_URL")
    if url:
        return url.rstrip("/")
    env = Path("/app/frontend/.env").read_text()
    for line in env.splitlines():
        if line.startswith("REACT_APP_BACKEND_URL="):
            return line.split("=", 1)[1].strip().rstrip("/")
    raise RuntimeError("REACT_APP_BACKEND_URL not set")

BASE_URL = _load_url()
ADMIN_USER = "admin"
ADMIN_PASS = "Skye@12345"


@pytest.fixture(scope="module")
def admin_session():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/login", json={"username": ADMIN_USER, "password": ADMIN_PASS})
    assert r.status_code == 200, r.text
    data = r.json()
    s.headers.update({"X-CSRF-Token": data["csrf_token"]})
    return s


@pytest.fixture(scope="module")
def test_user(admin_session):
    import secrets
    uname = f"TEST_label_{secrets.token_hex(3)}"
    r = admin_session.post(f"{BASE_URL}/api/admin/users", json={
        "username": uname, "password": "Pass@12345A", "full_name": "TEST Label",
        "email": f"{uname}@example.com", "mobile": "9999999999", "role": "user"
    })
    assert r.status_code in (200, 201), r.text
    uid = r.json().get("id") or r.json().get("_id") or r.json().get("user", {}).get("id")
    yield {"username": uname, "password": "Pass@12345A", "id": uid}
    if uid:
        admin_session.delete(f"{BASE_URL}/api/admin/users/{uid}")


def test_admin_gateways_keep_real_names(admin_session):
    r = admin_session.get(f"{BASE_URL}/api/admin/gateways")
    assert r.status_code == 200
    gws = r.json()
    items = gws if isinstance(gws, list) else gws.get("items") or gws.get("gateways")
    names = {g.get("id") or g.get("_id"): g["name"] for g in items}
    assert names.get("gateway_1") == "YLpay"
    assert names.get("gateway_2") == "AstroPay (GPay)"
    assert names.get("gateway_3") == "SilkPay"


def test_user_payments_config_shows_user_labels(admin_session, test_user):
    # Temporarily enable gateway_1
    r = admin_session.patch(f"{BASE_URL}/api/admin/gateways/gateway_1/status", json={"enabled": True})
    assert r.status_code in (200, 204), r.text
    try:
        us = requests.Session()
        rl = us.post(f"{BASE_URL}/api/auth/login",
                     json={"username": test_user["username"], "password": test_user["password"]})
        assert rl.status_code == 200, rl.text
        us.headers.update({"X-CSRF-Token": rl.json()["csrf_token"]})
        r = us.get(f"{BASE_URL}/api/payments/config")
        assert r.status_code == 200
        gws = r.json()["gateways"]
        by_id = {g["id"]: g["name"] for g in gws}
        assert by_id.get("gateway_1") == "Ypay", by_id
        assert by_id.get("gateway_2") == "Apay", by_id
        assert by_id.get("gateway_3") == "SilkPay", by_id
        for n in by_id.values():
            assert n != "YLpay" and n != "AstroPay (GPay)"
    finally:
        r = admin_session.patch(f"{BASE_URL}/api/admin/gateways/gateway_1/status", json={"enabled": False})
        assert r.status_code in (200, 204), r.text
