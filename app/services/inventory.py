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


def available_quantity(item):
    """Physical on-hand minus quantities held by active (unreleased) reservations."""
    reserved = (
        db.session.query(func.coalesce(func.sum(StockReservation.quantity), 0))
        .filter(
            StockReservation.inventory_item_id == item.id,
            StockReservation.released_at.is_(None),
        )
        .scalar()
    )
    return Decimal(str(item.quantity_on_hand)) - Decimal(str(reserved))


def reserve_stock(order_line):
    """Create an active reservation for an inventory-sourced order line.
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
    """Release every active reservation belonging to an order (cancel / picked_up)."""
    now = datetime.now(timezone.utc)
    reservations = StockReservation.query.filter_by(order_id=order.id, released_at=None).all()
    for reservation in reservations:
        reservation.released_at = now
    return reservations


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
    """Reconciles quantity_on_hand + StockMovement rows when an order line's
    inventory_item_id/quantity changes. Covers all three call sites:
      - create_line: old_item_id=None, old_quantity=0
      - edit_line:    both old_* and new_* populated from before/after the edit
      - delete_line:  new_item_id=None, new_quantity=0
    Returns the InventoryItem rows touched, so the caller can flash a warning
    for any that end up negative.

    When an item has block_at_zero=True and a consumption would drive
    quantity_on_hand below zero, raises InsufficientStockError before any
    movement is written."""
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
