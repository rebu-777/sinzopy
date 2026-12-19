"""The order-message template: admin validation and rendering with escaped values."""
import pytest
from fastapi import HTTPException

from bot import DEFAULT_ORDER_TEMPLATE, render_order_template, validate_template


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


def test_pending_template_default_is_valid_and_drops_missing():
    from bot import DEFAULT_PENDING_TEMPLATE, STATUS_PLACEHOLDERS, render_status_template
    assert validate_template(DEFAULT_PENDING_TEMPLATE, STATUS_PLACEHOLDERS,
                             required=("order_id",)) == DEFAULT_PENDING_TEMPLATE
    txn = {"order_id": "PI7", "status": "PENDING", "amount": "99", "payee_upi": None, "pay_url": None}
    msg = render_status_template(DEFAULT_PENDING_TEMPLATE, txn, None, "Pending")
    assert "PI7" in msg and "Rs : <b>99</b>" in msg and "Paid to UPI" not in msg


def test_render_escapes_and_drops_missing():
    t = "UPI {upi}\nID {order_id} Rs {amount}\n<a href=\"{pay_url}\">pay</a>"
    msg = render_order_template(t, "10&20", "a<@upi", "PI1", None)
    assert "UPI" not in msg and "pay</a>" not in msg
    assert "Rs 10&amp;20" in msg and "PI1" in msg
    full = render_order_template(t, "10", "a@upi", "PI1", "https://p/?a=1&b=2")
    assert "a@upi" in full and 'href="https://p/?a=1&amp;b=2"' in full
