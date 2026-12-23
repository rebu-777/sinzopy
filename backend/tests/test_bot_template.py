"""The order-message template: admin validation and rendering with escaped values."""
import pytest
from fastapi import HTTPException

from bot import (DEFAULT_ORDER_TEMPLATE, render_order_template, render_status_template, STATUS_PLACEHOLDERS,
                 validate_template)


def test_default_template_is_valid():
    assert validate_template(DEFAULT_ORDER_TEMPLATE) == DEFAULT_ORDER_TEMPLATE


def test_unknown_placeholder_rejected():
    with pytest.raises(HTTPException) as exc:
        validate_template("Order {order_id} Rs {ammount}")
    assert exc.value.status_code == 400 and "{ammount}" in exc.value.detail


def test_required_placeholders():
    with pytest.raises(HTTPException):
        validate_template("Order {order_id} created")


def test_unsupported_and_unbalanced_tags():
    with pytest.raises(HTTPException):
        validate_template("{order_id} {amount} <script>x</script>")
    with pytest.raises(HTTPException):
        validate_template("<b>{order_id} {amount}")
    with pytest.raises(HTTPException):
        validate_template("<b>{order_id}</i> {amount}")


def test_expired_template_default_is_valid_and_drops_missing():
    from bot import DEFAULT_EXPIRED_TEMPLATE
    assert validate_template(DEFAULT_EXPIRED_TEMPLATE, STATUS_PLACEHOLDERS,
                             required=("order_id",)) == DEFAULT_EXPIRED_TEMPLATE
    txn = {"order_id": "PI7", "status": "PENDING", "amount": "99", "payee_upi": None, "pay_url": None}
    msg = render_status_template(DEFAULT_EXPIRED_TEMPLATE, txn, None, "Pending")
    assert "PI7" in msg and "Amount: Rs 99" in msg and "Paid to UPI" not in msg


def test_render_escapes_and_drops_missing():
    t = "UPI {upi}\nID {order_id} Rs {amount}\n<a href=\"{pay_url}\">pay</a>"
    # No UPI: the label line and the link line are dropped together.
    msg = render_order_template(t, "10&20", None, "PI1", None)
    assert "UPI" not in msg and "pay</a>" not in msg
    assert "Rs 10&amp;20" in msg and "PI1" in msg
    # Values are escaped, and a bare VPA is wrapped so it is not auto-linked.
    full = render_order_template(t, "10", "a<@upi", "PI1", "https://p/?a=1&b=2")
    assert "<b><code>a&lt;@upi</code></b>" in full and 'href="https://p/?a=1&amp;b=2"' in full


def test_bare_upi_wrapped_and_preset_tags_kept():
    # Telegram auto-links "name@bank" as an email; <code> stops that. A template
    # that already wraps {upi} (the order default) must not be wrapped twice.
    assert render_order_template("UPI {upi}", "1", "a@upi", "PI1", None) == "UPI <b><code>a@upi</code></b>"
    assert render_order_template("<b><code>{upi}</code></b>", "1", "a@upi", "PI1", None) == "<b><code>a@upi</code></b>"
    assert render_order_template("<pre>{upi}</pre>", "1", "a@upi", "PI1", None) == "<pre>a@upi</pre>"


def test_status_render_cleans_upi_intent():
    txn = {"order_id": "PI1", "status": "PENDING", "amount": "10",
           "payee_upi": "upi://pay?pa=8081403871%40ptyes&pn=X"}
    msg = render_status_template("UPI: {upi}", txn)
    assert msg == "UPI: <b><code>8081403871@ptyes</code></b>"
