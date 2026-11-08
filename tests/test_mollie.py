from unittest.mock import MagicMock, patch

from app.extensions import db
from app.models.order import Garment, Order, OrderLine
from app.models.payment import OnlinePayment


def _order_with_balance(demo_client, catalog_item):
    order = Order(client_id=demo_client.id, status="ready", portal_token="tok-mollie-1")
    db.session.add(order)
    db.session.flush()
    garment = Garment(order_id=order.id, garment_type="trousers")
    db.session.add(garment)
    db.session.flush()
    db.session.add(
        OrderLine(
            garment_id=garment.id,
            catalog_item_id=catalog_item.id,
            description=catalog_item.name,
            quantity=1,
            unit_price=catalog_item.default_price,
            vat_rate=catalog_item.default_vat_rate,
        )
    )
    db.session.commit()
    return order


def test_portal_pay_hidden_when_balance_zero(client, demo_client, catalog_item, app):
    order = _order_with_balance(demo_client, catalog_item)
    order.amount_paid = order.total
    order.sync_payment_status()
    db.session.commit()
    app.config["MOLLIE_API_KEY"] = "test_xxx"
    resp = client.get(f"/portal/{order.portal_token}")
    assert resp.status_code == 200
    assert b"Pay now" not in resp.data


def test_mollie_webhook_idempotent(client, demo_client, catalog_item, app):
    order = _order_with_balance(demo_client, catalog_item)
    amount = order.balance_due
    db.session.add(
        OnlinePayment(
            order_id=order.id,
            provider="mollie",
            provider_payment_id="tr_test1",
            amount=amount,
            status="open",
        )
    )
    db.session.commit()
    app.config["MOLLIE_API_KEY"] = "test_xxx"

    remote = MagicMock()
    remote.status = "paid"
    remote.amount = {"value": f"{amount:.2f}", "currency": "EUR"}

    with patch("app.services.mollie.fetch_payment", return_value=remote):
        assert client.post("/payments/mollie/webhook", data={"id": "tr_test1"}).status_code == 200
        assert client.post("/payments/mollie/webhook", data={"id": "tr_test1"}).status_code == 200

    db.session.refresh(order)
    assert order.amount_paid == amount
    assert OnlinePayment.query.filter_by(provider_payment_id="tr_test1").one().status == "paid"
