"""Export the current shop's data as a zip of JSON tables + binary files."""

import json
import tempfile
import zipfile
from datetime import date, datetime
from decimal import Decimal

from app.models.appointment import Appointment
from app.models.catalog import ServiceCatalogItem
from app.models.client import Client
from app.models.closed_date import ClosedDate
from app.models.inventory import InventoryItem, StockMovement
from app.models.invoice import Invoice, InvoiceLine
from app.models.invoice_sequence import InvoiceSequence
from app.models.order import (
    Garment,
    GarmentPhoto,
    NotificationLog,
    Order,
    OrderLine,
    OrderStatusLog,
)
from app.models.payment import OnlinePayment
from app.models.platform import ApiKey, Webhook, WebhookDelivery
from app.models.portal_message import PortalMessage
from app.models.settings import Settings
from app.models.shop import Shop
from app.models.stored_file import StoredFile
from app.models.supplier import PurchaseOrder, PurchaseOrderLine, StockReservation, Supplier
from app.models.user import User

# (zip path, model, columns to skip — e.g. password hashes stay out of exports)
_TABLES = [
    (
        "users.json",
        User,
        {"password_hash", "reset_token", "totp_secret", "email_otp_hash"},
    ),
    ("clients.json", Client, set()),
    ("catalog.json", ServiceCatalogItem, set()),
    ("inventory_items.json", InventoryItem, set()),
    ("stock_movements.json", StockMovement, set()),
    ("orders.json", Order, {"portal_token"}),
    ("garments.json", Garment, set()),
    ("order_lines.json", OrderLine, set()),
    ("garment_photos.json", GarmentPhoto, set()),
    ("order_status_logs.json", OrderStatusLog, set()),
    ("notification_logs.json", NotificationLog, set()),
    ("portal_messages.json", PortalMessage, set()),
    ("appointments.json", Appointment, set()),
    ("closed_dates.json", ClosedDate, set()),
    ("invoices.json", Invoice, set()),
    ("invoice_lines.json", InvoiceLine, set()),
    ("invoice_sequences.json", InvoiceSequence, set()),
    ("settings.json", Settings, set()),
    ("shops.json", Shop, set()),
    ("api_keys.json", ApiKey, {"key_hash"}),
    ("webhooks.json", Webhook, {"secret"}),
    ("webhook_deliveries.json", WebhookDelivery, set()),
    ("suppliers.json", Supplier, set()),
    ("purchase_orders.json", PurchaseOrder, set()),
    ("purchase_order_lines.json", PurchaseOrderLine, set()),
    ("stock_reservations.json", StockReservation, set()),
    ("online_payments.json", OnlinePayment, set()),
    ("stored_files_meta.json", StoredFile, {"data", "storage_key"}),
]


def _json_default(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, bytes):
        return None
    raise TypeError(f"Object of type {type(value)!r} is not JSON serializable")


def _row_to_dict(obj, skip):
    data = {}
    for column in obj.__table__.columns:
        if column.name in skip:
            continue
        data[column.name] = getattr(obj, column.name)
    return data


EXPORT_FILENAME = "seamdestress-export.zip"


def write_export_zip(fileobj):
    """Write a full shop data export as a zip into ``fileobj``."""
    with zipfile.ZipFile(fileobj, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path, model, skip in _TABLES:
            order_col = model.id if hasattr(model, "id") else model.year
            rows = [_row_to_dict(row, skip) for row in model.query.order_by(order_col).all()]
            zf.writestr(path, json.dumps(rows, default=_json_default, indent=2))

        # A shop can hold gigabytes of photos: stream rows and write one file
        # at a time instead of loading every blob into memory.
        for stored in StoredFile.query.order_by(StoredFile.id).yield_per(20):
            name = stored.original_name or f"file-{stored.id}.bin"
            # Keep files namespaced by id so duplicates don't collide.
            zf.writestr(f"files/{stored.id}_{name}", stored.read_bytes())


def export_zip_tempfile():
    """Return (open temp file positioned at 0, filename); caller streams + closes."""
    tmp = tempfile.TemporaryFile()
    write_export_zip(tmp)
    tmp.seek(0)
    return tmp, EXPORT_FILENAME
