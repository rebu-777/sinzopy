"""Tests for multi-gateway pay-in config + create validation (iteration 2).

Covers:
- GET /api/payments/config returns gateways list without credentials
- POST /api/payments/create 503s on unknown/disabled/payin-off gateway_id (safe: never reaches a real GW)
- Admin toggling gateway1 enabled flag updates /api/payments/config response
- HTML <title>Sinzopy</title>, no emergent branding, no posthog
"""
import os
import re
import uuid

import pytest
import requests

from conftest import API, BASE_URL, ADMIN, login, bearer  # type: ignore


# ---- frontend HTML branding ----------------------------------------------------
class TestFrontendHTML:
    def test_title_and_no_emergent(self):
        # Source template check (user-authored)
        src = open("/app/frontend/public/index.html").read().lower()
        assert "<title>sinzopy</title>" in src
        assert 'content="sinzopy secure payments"' in src
        assert "emergent" not in src, "emergent branding in public/index.html"
        assert "posthog" not in src
        assert "emergent-main.js" not in src
        assert "fullstack app" not in src
        assert "product of emergent" not in src

        # Served HTML: no actual loaded emergent-main.js / posthog init / prod branding.
        # The preview env injects an error-overlay script that mentions emergent in
        # comments; that is platform-side, not part of the app.
        r = requests.get(BASE_URL + "/", timeout=30)
        assert r.status_code == 200
        html = r.text
        assert "<title>Sinzopy</title>" in html
        low = html.lower()
        assert 'src="/emergent-main.js"' not in low
        assert "posthog.init" not in low
        assert "fullstack app" not in low
        assert "product of emergent" not in low
        assert 'property="og:title" content="emergent' not in low


# ---- admin csrf helper ---------------------------------------------------------
@pytest.fixture(scope="module")
def admin_csrf():
    r = login(**ADMIN)
    assert r.status_code == 200, r.text
    tok = r.json()["token"]
    csrf = r.json().get("csrf_token")
    s = bearer(tok)  # bearer skips CSRF per docs, but set header anyway
    if csrf:
        s.headers["X-CSRF-Token"] = csrf
    return s


@pytest.fixture(scope="module")
def gateway_ids(admin_csrf):
    r = admin_csrf.get(f"{API}/admin/gateways")
    assert r.status_code == 200, r.text
    data = r.json()
    # Data may be list or dict
    items = data if isinstance(data, list) else data.get("items") or data.get("gateways") or []
    assert items, f"no gateways returned: {data}"
    return items


class TestPaymentsConfig:
    def test_config_shape(self, test_user):
        r = test_user["s"].get(f"{API}/payments/config")
        assert r.status_code == 200, r.text
        d = r.json()
        assert "gateways" in d and isinstance(d["gateways"], list)
        for g in d["gateways"]:
            assert set(g.keys()) == {"id", "name"}, f"extra fields in gateway: {g}"
            # no credentials leaked
            for bad in ("merchant_id", "secret", "api_key", "credentials"):
                assert bad not in g

    def test_config_reflects_admin_state(self, admin_csrf, test_user, gateway_ids):
        r = test_user["s"].get(f"{API}/payments/config")
        assert r.status_code == 200
        gw_ids_in_config = [g["id"] for g in r.json()["gateways"]]
        # Each listed gateway must be enabled+payin_enabled+integrated per admin view
        for gid in gw_ids_in_config:
            gw = next((x for x in gateway_ids if x.get("_id") == gid or x.get("id") == gid), None)
            if gw is None:
                continue
            assert gw.get("enabled") is True
            assert gw.get("payin_enabled") is True
            assert gw.get("integrated") is True


class TestCreatePaymentValidation:
    """POST /payments/create — these all 503 before reaching any real gateway."""

    def _create(self, s, gw_id):
        return s.post(
            f"{API}/payments/create",
            json={"amount": "100.00", "gateway_id": gw_id},
            headers={"Idempotency-Key": "test-" + uuid.uuid4().hex},
            timeout=30,
        )

    def test_unknown_gateway_id_returns_503(self, test_user):
        r = self._create(test_user["s"], "gateway_does_not_exist")
        assert r.status_code == 503, r.text
        assert "currently unavailable" in r.text.lower()

    def test_disabled_gateway_returns_503(self, test_user, gateway_ids, admin_csrf):
        # gateway_1 is disabled per briefing; verify via admin
        g1 = next((x for x in gateway_ids if (x.get("_id") == "gateway_1" or x.get("id") == "gateway_1")), None)
        if not g1 or g1.get("enabled") is True:
            pytest.skip("gateway_1 not present or currently enabled; skipping disabled-path test")
        r = self._create(test_user["s"], "gateway_1")
        assert r.status_code == 503, r.text

    def test_payin_switched_off_returns_503(self, admin_csrf, test_user, gateway_ids):
        # Find an enabled gateway and temporarily switch payin_enabled off
        candidate = next(
            (x for x in gateway_ids if x.get("enabled") and x.get("payin_enabled") and x.get("integrated")),
            None,
        )
        if not candidate:
            pytest.skip("no enabled+payin gateway to toggle")
        gid = candidate.get("_id") or candidate.get("id")
        # Toggle payin off
        off = admin_csrf.patch(f"{API}/admin/gateways/{gid}/payin", json={"payin_enabled": False})
        if off.status_code == 404:
            # Endpoint path may differ; try alternative
            off = admin_csrf.patch(f"{API}/admin/gateways/{gid}", json={"payin_enabled": False})
        try:
            if off.status_code == 200:
                r = self._create(test_user["s"], gid)
                assert r.status_code == 503, r.text
                # Config should no longer list it
                c = test_user["s"].get(f"{API}/payments/config").json()
                assert gid not in [g["id"] for g in c["gateways"]]
            else:
                pytest.skip(f"could not toggle payin off ({off.status_code}): {off.text[:120]}")
        finally:
            # Restore
            if off.status_code == 200:
                r1 = admin_csrf.patch(f"{API}/admin/gateways/{gid}/payin", json={"payin_enabled": True})
                if r1.status_code == 404:
                    admin_csrf.patch(f"{API}/admin/gateways/{gid}", json={"payin_enabled": True})


class TestAdminToggleGatewayEnabled:
    """Toggle gateway_1 via PATCH /admin/gateways/<id>/status, ensure restore."""

    def test_toggle_and_restore(self, admin_csrf, test_user, gateway_ids):
        g1 = next((x for x in gateway_ids if (x.get("_id") == "gateway_1" or x.get("id") == "gateway_1")), None)
        g2 = next((x for x in gateway_ids if (x.get("_id") == "gateway_2" or x.get("id") == "gateway_2")), None)
        if not g1 or not g2:
            pytest.skip("gateway_1/gateway_2 not present")
        orig_g1 = bool(g1.get("enabled"))
        orig_g2 = bool(g2.get("enabled"))

        try:
            # Enable gateway_1 -> expect two gateways in config
            r = admin_csrf.patch(f"{API}/admin/gateways/gateway_1/status", json={"enabled": True})
            assert r.status_code == 200, r.text
            cfg = test_user["s"].get(f"{API}/payments/config").json()
            ids = [g["id"] for g in cfg["gateways"]]
            assert "gateway_1" in ids

            # Disable gateway_2 and gateway_1 -> expect zero
            r2 = admin_csrf.patch(f"{API}/admin/gateways/gateway_2/status", json={"enabled": False})
            assert r2.status_code == 200, r2.text
            r3 = admin_csrf.patch(f"{API}/admin/gateways/gateway_1/status", json={"enabled": False})
            assert r3.status_code == 200
            cfg = test_user["s"].get(f"{API}/payments/config").json()
            assert cfg["gateways"] == []
        finally:
            # Restore original state exactly
            admin_csrf.patch(f"{API}/admin/gateways/gateway_1/status", json={"enabled": orig_g1})
            admin_csrf.patch(f"{API}/admin/gateways/gateway_2/status", json={"enabled": orig_g2})
            # Verify restoration
            r = admin_csrf.get(f"{API}/admin/gateways")
            items = r.json() if isinstance(r.json(), list) else r.json().get("items") or []
            g1n = next((x for x in items if (x.get("_id") == "gateway_1" or x.get("id") == "gateway_1")), None)
            g2n = next((x for x in items if (x.get("_id") == "gateway_2" or x.get("id") == "gateway_2")), None)
            assert bool(g1n.get("enabled")) == orig_g1
            assert bool(g2n.get("enabled")) == orig_g2
