from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import func, update

from app.constants import STOCK_MOVEMENT_REASON_CONSUMPTION
from app.extensions import db
from app.models.inventory import InventoryItem, StockMovement
from app.models.supplier import StockReservation


class InsufficientStockError(Exception):
    """Raised when block_at_zero is set and a move would drive stock below zero."""

    def __init__(self, item, requested, available):
        self.item = item
        self.requested = requested
        self.available = available
        super().__init__(
            f"Insufficient stock for {item.name}: need {requested}, available {available}"
        )


def available_quantity(item, exclude_order_line_id=None):
    """Physical on-hand minus quantities held by active (unreleased) reservations.

    ``exclude_order_line_id`` ignores that line's own reservation so an edit
    increasing quantity only checks the *additional* units needed.
    """
    query = db.session.query(func.coalesce(func.sum(StockReservation.quantity), 0)).filter(
        StockReservation.inventory_item_id == item.id,
        StockReservation.released_at.is_(None),
    )
    if exclude_order_line_id is not None:
        query = query.filter(StockReservation.order_line_id != exclude_order_line_id)
    reserved = query.scalar()
    return Decimal(str(item.quantity_on_hand)) - Decimal(str(reserved))


def reserve_stock(order_line):
    """Create or update an active reservation for an inventory-sourced line.
    Does not change quantity_on_hand — consumption happens on pickup.
    No-op when the line has no inventory_item_id. Caller commits."""
    if not order_line.inventory_item_id:
        return None
    existing = (
        StockReservation.query.filter_by(order_line_id=order_line.id, released_at=None)
        .first()
    )
    if existing:
        existing.quantity = Decimal(str(order_line.quantity))
        existing.inventory_item_id = order_line.inventory_item_id
        return existing

    garment = order_line.garment
    reservation = StockReservation(
        inventory_item_id=order_line.inventory_item_id,
        order_id=garment.order_id,
        order_line_id=order_line.id,
        quantity=Decimal(str(order_line.quantity)),
    )
    db.session.add(reservation)
    return reservation


def release_reservation(order_line):
    """Mark any active reservation for this order line as released. No-op if none."""
    if order_line is None:
        return None
    reservation = (
        StockReservation.query.filter_by(order_line_id=order_line.id, released_at=None)
        .first()
    )
    if reservation is None:
        return None
    reservation.released_at = datetime.now(timezone.utc)
    return reservation


def release_order_reservations(order):
    """Release every active reservation belonging to an order."""
    now = datetime.now(timezone.utc)
    reservations = StockReservation.query.filter_by(order_id=order.id, released_at=None).all()
    for reservation in reservations:
        reservation.released_at = now
    return reservations


def line_consumption_net(order_line):
    """Net quantity_on_hand change from consumption movements for this line.
    Negative means units have been taken out of stock."""
    if order_line is None or order_line.id is None:
        return Decimal("0.00")
    total = (
        db.session.query(func.coalesce(func.sum(StockMovement.quantity_delta), 0))
        .filter(
            StockMovement.order_line_id == order_line.id,
            StockMovement.reason == STOCK_MOVEMENT_REASON_CONSUMPTION,
        )
        .scalar()
    )
    return Decimal(str(total))


def reconcile_line_consumption(order_line, target_consumed, user, note=None):
    """Move quantity_on_hand so this line's consumption net equals
    ``-target_consumed``. Used for pickup (target=qty) and cancel/delete
    (target=0, which restocks any earlier consumption)."""
    if not order_line.inventory_item_id:
        return None
    item = db.session.get(InventoryItem, order_line.inventory_item_id)
    target_net = -Decimal(str(target_consumed))
    current_net = line_consumption_net(order_line)
    delta = target_net - current_net
    if delta == 0:
        return item
    if delta < 0:
        _check_block_at_zero(item, delta)
    record_movement(
        item,
        delta,
        STOCK_MOVEMENT_REASON_CONSUMPTION,
        user,
        order_line_id=order_line.id,
        note=note,
    )
    return item


def assert_reservable(item, quantity, exclude_order_line_id=None):
    """Raise InsufficientStockError when block_at_zero and available < quantity."""
    needed = Decimal(str(quantity))
    available = available_quantity(item, exclude_order_line_id=exclude_order_line_id)
    if item.block_at_zero and needed > available:
        raise InsufficientStockError(item, needed, available)
    return available


def reserve_order_line(order_line, user=None):
    """Reserve stock for a line after an availability check. No on_hand change."""
    if not order_line.inventory_item_id:
        return None
    item = db.session.get(InventoryItem, order_line.inventory_item_id)
    assert_reservable(item, order_line.quantity, exclude_order_line_id=order_line.id)
    return reserve_stock(order_line)


def clear_order_line_stock(order_line, user):
    """Restock any consumption and release reservation (delete line / cancel)."""
    if not order_line.inventory_item_id:
        return None
    item = reconcile_line_consumption(order_line, Decimal("0"), user, note="Line cleared")
    release_reservation(order_line)
    return item


def consume_order_on_pickup(order, user):
    """Turn reservations into consumption when the client collects the order."""
    touched = []
    for garment in order.garments:
        for line in garment.lines:
            if not line.inventory_item_id:
                continue
            item = reconcile_line_consumption(
                line, line.quantity, user, note="Order picked up"
            )
            release_reservation(line)
            if item is not None:
                touched.append(item)
    return touched


def restock_order_on_cancel(order, user):
    """Release reservations and reverse any consumption (incl. legacy
    consume-at-create rows) so cancelled work does not leave stock depleted."""
    touched = []
    for garment in order.garments:
        for line in garment.lines:
            if not line.inventory_item_id:
                continue
            item = clear_order_line_stock(line, user)
            if item is not None:
                touched.append(item)
    return touched


def record_movement(item, quantity_delta, reason, user, order_line_id=None, note=None):
    """Apply a signed quantity_delta to item.quantity_on_hand and append an
    audit-log StockMovement row (never mutated after write). Does not clamp
    at zero — negative on-hand stock is allowed; callers decide whether to
    warn. Caller is responsible for db.session.commit().

    The update is a single atomic SQL statement
    (quantity_on_hand = quantity_on_hand + :delta) rather than a Python
    read-modify-write, so two concurrent requests touching the same item
    can't silently clobber each other's change on either SQLite or
    Postgres — no explicit row locking needed either way."""
    delta = Decimal(str(quantity_delta))
    db.session.execute(
        update(InventoryItem)
        .where(InventoryItem.id == item.id)
        .values(quantity_on_hand=InventoryItem.quantity_on_hand + delta),
        execution_options={"synchronize_session": False},
    )
    # Bypasses the ORM unit-of-work, so the in-memory instance needs an
    # explicit refresh to see the new value (e.g. for a low-stock check
    # later in the same request).
    db.session.refresh(item)
    movement = StockMovement(
        inventory_item_id=item.id,
        order_line_id=order_line_id,
        quantity_delta=delta,
        reason=reason,
        note=note,
        created_by_id=user.id if user else None,
    )
    db.session.add(movement)
    return movement


def sync_order_line_stock(*, old_item_id, old_quantity, new_item_id, new_quantity, order_line, user):
    """Legacy reconcile helper kept for admin/tests that still speak in
    consume-at-write terms. Prefer reserve_order_line / clear_order_line_stock
    / consume_order_on_pickup for the order lifecycle."""
    touched = []
    if old_item_id == new_item_id:
        if new_item_id is not None and old_quantity != new_quantity:
            item = db.session.get(InventoryItem, new_item_id)
            delta = Decimal(str(old_quantity)) - Decimal(str(new_quantity))
            _check_block_at_zero(item, delta)
            record_movement(item, delta, STOCK_MOVEMENT_REASON_CONSUMPTION, user, order_line_id=order_line.id)
            touched.append(item)
    else:
        if old_item_id is not None:
            old_item = db.session.get(InventoryItem, old_item_id)
            # Restocking never hits the block-at-zero guard.
            record_movement(
                old_item,
                old_quantity,
                STOCK_MOVEMENT_REASON_CONSUMPTION,
                user,
                order_line_id=order_line.id,
                note="Line no longer uses this material",
            )
            touched.append(old_item)
        if new_item_id is not None:
            new_item = db.session.get(InventoryItem, new_item_id)
            delta = -Decimal(str(new_quantity))
            _check_block_at_zero(new_item, delta)
            record_movement(
                new_item, delta, STOCK_MOVEMENT_REASON_CONSUMPTION, user, order_line_id=order_line.id
            )
            touched.append(new_item)
    return touched


def _check_block_at_zero(item, delta):
    """Raise if block_at_zero and applying delta would leave stock negative."""
    if not item.block_at_zero:
        return
    delta = Decimal(str(delta))
    if delta >= 0:
        return
    resulting = Decimal(str(item.quantity_on_hand)) + delta
    if resulting < 0:
        raise InsufficientStockError(item, -delta, item.quantity_on_hand)
