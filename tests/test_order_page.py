import re
from html import unescape
from pathlib import Path

import pytest

from app.extensions import db
from app.models.order import Garment, Order, OrderLine


@pytest.fixture
def ready_order(demo_client):
    order = Order(client_id=demo_client.id, status="ready")
    garment = Garment(garment_type="trousers")
    garment.lines.append(OrderLine(description="Hem", quantity=1, unit_price=10, vat_rate=21))
    order.garments.append(garment)
    db.session.add(order)
    db.session.commit()
    return order


@pytest.mark.parametrize("status", ["received", "in_progress", "ready", "picked_up", "cancelled"])
def test_order_and_tracking_pages_render_for_every_status(
    client, admin_user, login, ready_order, status
):
    ready_order.status = status
    db.session.commit()
    portal = client.get(f"/portal/{ready_order.portal_token}")
    assert portal.status_code == 200
    login(admin_user)
    page = client.get(f"/orders/{ready_order.id}")
    assert page.status_code == 200
    for html in (portal.get_data(as_text=True), page.get_data(as_text=True)):
        assert ('class="progress-thread"' in html) == (status != "cancelled")


def test_payment_form_is_prefilled_with_the_balance(client, admin_user, login, ready_order):
    """An empty amount is rejected with a 400, so the form must never send one."""
    login(admin_user)
    html = client.get(f"/orders/{ready_order.id}").get_data(as_text=True)
    tags = re.findall(r'<input[^>]*name="payment_amount"[^>]*>', html)
    assert tags
    assert all('value="12.10"' in tag and "required" in tag for tag in tags)


def test_adding_a_line_updates_the_payment_panel(client, admin_user, login, ready_order):
    ready_order.status = "received"
    db.session.commit()
    login(admin_user)
    resp = client.post(
        f"/orders/{ready_order.id}/garments/{ready_order.garments[0].id}/lines",
        data={"description": "Waist", "quantity": 1, "unit_price": "10.00", "vat_rate": "21"},
        headers={"HX-Request": "true"},
    )
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert html.count('id="order-totals"') == 1
    assert html.count('id="order-payment"') == 1
    assert 'value="24.20"' in html


def test_confirm_dialogs_are_valid_html_attributes(client, admin_user, login, ready_order):
    login(admin_user)
    html = client.get(f"/orders/{ready_order.id}").get_data(as_text=True)
    handlers = [unescape(h) for h in re.findall(r'onsubmit="([^"]*)"', html)]
    assert handlers
    assert all(re.fullmatch(r'return confirm\(".+"\);', h) for h in handlers), handlers


def test_no_template_puts_bare_json_in_a_double_quoted_handler():
    """tojson emits double quotes, which end the attribute early: the browser
    then drops the handler and submits without asking."""
    broken = [
        str(path)
        for path in Path("app/templates").rglob("*.html")
        if re.search(r'on(?:submit|click)="[^"]*tojson\s*\}\}', path.read_text())
    ]
    assert broken == []
