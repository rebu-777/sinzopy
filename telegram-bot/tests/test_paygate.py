"""Unit tests: amount parsing, gateway selection, error mapping, messages, client auth."""
from decimal import Decimal

import httpx
import pytest

from paygate import (PayGate, PayGateError, final_message, map_error, order_message, parse_amount,
                     pay_text, pick_gateway, render_order_template, status_message, utr_link, watch_interval)

CFG = {"enabled": True, "active_gateway_id": "g1", "default_gateway_id": "g2",
       "gateways": [{"id": "g1", "name": "One"}, {"id": "g2", "name": "Two"}]}


def test_parse_amount_ok():
    assert parse_amount("₹1,234.50", "10", "5000") == Decimal("1234.50")
    assert parse_amount("500", "10", "5000") == Decimal("500")


def test_parse_amount_bad():
    with pytest.raises(ValueError):
        parse_amount("abc", "10", "5000")
    with pytest.raises(ValueError):
        parse_amount("5", "10", "5000")
    with pytest.raises(ValueError):
        parse_amount("6000", "10", "5000")


def test_pick_gateway():
    assert pick_gateway(CFG, "g2") == "g2"          # explicit pick wins
    assert pick_gateway(CFG, None) == "g1"          # then active
    assert pick_gateway({**CFG, "active_gateway_id": None}, None) == "g2"  # then default
    none = {**CFG, "active_gateway_id": None, "default_gateway_id": None}
    assert pick_gateway(none, "zzz") is None


def test_map_error():
    assert map_error(400, "Amount must be between ₹10 and ₹100") == "Not supported: Amount must be between ₹10 and ₹100"
    assert map_error(503, "x") == "This payment option is currently unavailable."
    assert map_error(403, "Your account is waiting for administrator approval.") == "Your account is waiting for administrator approval."
    assert map_error(502, "We could not start this payment.") == "We could not start this payment."


def test_no_payee_upi_message():
    msg = order_message("PI1", "100.00", {"payee_upi": None}, "https://pay/1")
    assert "https://pay/1" in msg and "Pay to UPI" not in msg
    assert "Direct UPI is not supported" in msg
    msg2 = order_message("PI2", "100.00", {"payee_upi": "x@upi"}, "https://pay/2")
    assert "<code>x@upi</code>" in msg2 and 'href="https://pay/2"' in msg2


def test_pay_text_always_includes_link():
    msg = pay_text("PI3", "50.00", {"payee_upi": "x@upi"}, "https://pay/3")
    assert "Pay to UPI" in msg and "<code>x@upi</code>" in msg and 'href="https://pay/3"' in msg
    no_link = pay_text("PI4", "50.00", {"payee_upi": "x@upi"}, None)
    assert "href=" not in no_link


def test_pay_text_escapes_html():
    msg = pay_text("PI<script>", "10.00", {"payee_upi": "a&b@upi"}, "https://pay/1?x=1&y=2")
    assert "<script>" not in msg and "PI&lt;script&gt;" in msg
    assert "a&amp;b@upi" in msg and "x=1&amp;y=2" in msg


def test_pay_text_shows_vpa_from_upi_intent():
    intent = "upi://pay?am=111.00&cu=INR&pa=6370897285%40mbkns&pn=Ishnar"
    msg = pay_text("PI1", "111.00", {"payee_upi": intent}, None)
    assert "<code>6370897285@mbkns</code>" in msg
    assert "upi://" not in msg


def test_pay_text_falls_back_to_link():
    msg = pay_text("PI2", "10.00", {"payee_upi": None}, "https://pay.example/x")
    assert "https://pay.example/x" in msg
    assert "Direct UPI is not supported" in msg


TEMPLATE = ("✅ <b>Order created</b> · <b>Rs {amount}</b>\n\n🏦 Pay to UPI\n<b><code>{upi}</code></b>\n\n"
            "🆔 <code>{order_id}</code>\n\n🔗 <a href=\"{pay_url}\">Open payment page</a>")


def test_render_order_template_fills_and_escapes():
    msg = render_order_template(TEMPLATE, "100", "a&b@upi", "PI<1>", "https://p/1?x=1&y=2")
    assert "<b>Rs 100</b>" in msg and "<code>a&amp;b@upi</code>" in msg
    assert "<code>PI&lt;1&gt;</code>" in msg and 'href="https://p/1?x=1&amp;y=2"' in msg


def test_render_order_template_drops_missing_lines():
    msg = render_order_template(TEMPLATE, "100", None, "PI1", None)
    assert "Pay to UPI" not in msg and "Open payment page" not in msg
    assert "PI1" in msg and "Rs 100" in msg


def test_order_message_uses_template_when_given():
    msg = order_message("PI1", "100", {"payee_upi": "x@upi"}, "https://p/1", "ID {order_id} Rs {amount}")
    assert msg == "ID PI1 Rs 100"
    plain = order_message("PI1", "100", {"payee_upi": "x@upi"}, "https://p/1")
    assert "<code>x@upi</code>" in plain


STATUS_T = "🔍 {status}\n\n⌛ check /status\n\n{order_id}\n\n{pay_url}"


def test_status_message_template_pending_and_success():
    txn = {"order_id": "PI1", "status": "PENDING", "amount": "100", "pay_url": "https://p/1"}
    msg = status_message(txn, template=STATUS_T)
    assert "Pending · check /status" in msg and "PI1" in msg and "https://p/1" in msg
    done = {**txn, "status": "SUCCESS", "utr": "U1", "pay_url": None}
    msg2 = status_message(done, template=STATUS_T)
    assert "SUCCESS" in msg2 and "https://p/1" not in msg2  # no link: its line is dropped


def test_status_message_template_success_fields():
    t = "☄️ Order ID :\n\n{order_id} : ✔️ {status} 💰\n\nAmount: Rs {amount}\n\nPaid to UPI: {upi}"
    txn = {"order_id": "PI9", "status": "SUCCESS", "amount": "137", "payee_upi": "6392214387@ptyes"}
    msg = status_message(txn, template=t)
    assert "PI9 : ✔️ SUCCESS 💰" in msg and "Rs 137" in msg and "6392214387@ptyes" in msg
    no_upi = status_message({**txn, "payee_upi": None}, template=t)
    assert "Paid to UPI" not in no_upi


def test_status_template_escapes_values():
    msg = status_message({"order_id": "<b>x</b>", "status": "PENDING", "pay_url": "https://p/?a=1&b=2"},
                         template="{order_id}\n\n{pay_url}")
    assert "&lt;b&gt;x&lt;/b&gt;" in msg and "a=1&amp;b=2" in msg


def test_final_message_template():
    t = "☄️ Order ID :\n\n{order_id} : ✔️ {status} 💰\n\nAmount: Rs {amount}\n\nPaid to UPI: {upi}\nUTR: {utr}"
    txn = {"status": "SUCCESS", "amount": "137", "payee_upi": "6392214387@ptyes", "utr": "U1"}
    msg = final_message("PI9", "137", txn, template=t)
    assert "PI9 : ✔️ SUCCESS 💰" in msg and "Rs 137" in msg and "6392214387@ptyes" in msg and "UTR: U1" in msg
    failed = final_message("PI10", "10", {"status": "FAILED"}, None, "https://p/2", t)
    assert "FAILED" in failed and "Paid to UPI" not in failed and "UTR" not in failed


def test_final_message():
    txn = {"status": "SUCCESS", "payee_upi": "x@upi", "utr": "UTR123"}
    msg = final_message("PI1", "250.00", txn)
    assert "SUCCESS" in msg and "250.00" in msg and "x@upi" in msg and "UTR123" in msg
    link_msg = final_message("PI2", "10.00", {"status": "FAILED"}, None, "https://pay/2")
    assert "https://pay/2" in link_msg and "UTR" not in link_msg
    # A failed order keeps the link even when a UPI was shown.
    failed = final_message("PI3", "10.00", {"status": "FAILED", "payee_upi": "x@upi"}, None, "https://pay/3")
    assert "x@upi" in failed and "Payment link: https://pay/3" in failed
    # A successful order does not need the link.
    ok = final_message("PI4", "10.00", {"status": "SUCCESS", "payee_upi": "x@upi"}, None, "https://pay/4")
    assert "https://pay/4" not in ok


def test_status_message_clean_upi_and_link():
    intent = "upi://pay?am=166.00&cu=INR&pa=8081403871%40ptyes&pn=RiWorld&tn=PI1"
    txn = {"order_id": "PI1", "status": "PENDING", "amount": "166.00",
           "payee_upi": intent, "pay_url": "https://pay/1"}
    msg = status_message(txn)
    assert "UPI: <b><code>8081403871@ptyes</code></b>" in msg
    assert "upi://" not in msg and "nonce=" not in msg
    assert "Payment link: https://pay/1" in msg
    # Terminal order: no link.
    done = {**txn, "status": "SUCCESS", "utr": "UTR9"}
    msg2 = status_message(done)
    assert "UTR: UTR9" in msg2 and "Payment link" not in msg2


def test_bare_upi_is_wrapped_so_telegram_does_not_linkify_it():
    # A bare "name@bank" is auto-detected as an email and shown as a blue mailto
    # link; inside <code> Telegram keeps it as plain text.
    t = "Paid to UPI: {upi}"
    msg = render_order_template(t, "1", "7995577250@mbk", "PI1", None)
    assert msg == "Paid to UPI: <b><code>7995577250@mbk</code></b>"
    # A template that already wraps the VPA is left alone (no double wrapping).
    wrapped = render_order_template("UPI {upi}", "1", "a@upi", "PI1", None)  # sanity: bare
    assert wrapped == "UPI <b><code>a@upi</code></b>"
    kept = render_order_template("<b><code>{upi}</code></b>", "1", "a@upi", "PI1", None)
    assert kept == "<b><code>a@upi</code></b>"
    pre = render_order_template("<pre>{upi}</pre>", "1", "a@upi", "PI1", None)
    assert pre == "<pre>a@upi</pre>"


def test_builtin_fallbacks_wrap_upi():
    assert "Paid to UPI: <b><code>x@upi</code></b>" in final_message("PI1", "1", {"status": "SUCCESS", "payee_upi": "x@upi"})
    assert "UPI: <b><code>x@upi</code></b>" in status_message({"order_id": "PI1", "status": "PENDING", "payee_upi": "x@upi"})


def test_utr_link():
    links = {"PI1": "https://pay/1"}
    assert utr_link(links, "utr:PI1") == "https://pay/1"
    assert utr_link(links, "utr:PI2") is None       # expired cache
    assert utr_link(links, "gw:PI1") is None        # other menu
    assert utr_link(links, None) is None


def test_watch_interval():
    assert watch_interval(1) == 5
    assert watch_interval(5) == 12
    assert watch_interval(20) == 48


@pytest.mark.asyncio
async def test_login_bearer_and_error_mapping():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"user": {}, "csrf_token": "c", "token": "t"})
        if request.url.path == "/api/payments/create":
            return httpx.Response(400, json={"detail": "Amount must be between ₹10 and ₹100"})
        return httpx.Response(404)

    pg = PayGate("http://test", "k", "bot", "pw", transport=httpx.MockTransport(handler))
    with pytest.raises(PayGateError) as ei:
        await pg.create_payment("5", "g1", "idem-12345678")
    assert ei.value.message == "Not supported: Amount must be between ₹10 and ₹100"
    create = [c for c in calls if c.url.path == "/api/payments/create"][0]
    assert create.headers["authorization"] == "Bearer t"
    assert create.headers["idempotency-key"] == "idem-12345678"
    await pg.close()


@pytest.mark.asyncio
async def test_login_production_csrf_header():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"user": {}, "csrf_token": "csrf-1", "token": None})
        return httpx.Response(200, json={"ok": True})

    pg = PayGate("https://test", "k", "bot", "pw", transport=httpx.MockTransport(handler))
    await pg.create_payment("100", "g1", "idem-12345678")
    post = [c for c in calls if c.method == "POST" and c.url.path == "/api/payments/create"][0]
    assert post.headers["x-csrf-token"] == "csrf-1"
    assert "authorization" not in post.headers
    await pg.close()
