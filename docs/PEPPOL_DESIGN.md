# Belgian e-invoicing (Peppol)

**Status:** Phase A **implemented** (UBL-BIS 3.0 XML download). Phase B
(access-point delivery) remains deferred.

## Context

Seam(De)Stress issues WeasyPrint PDF invoices for a single Belgian shop.
B2B clients can also download a structured UBL-BIS Billing 3.0 XML file.
Consumer (B2C) alterations remain PDF/HTML.

## Phase A — UBL-BIS 3.0 XML export (shipped)

1. `Client.is_business`, `Client.vat_number`, and `Client.peppol_id` on the
   client form / view / API.
2. Invoice detail (admin): **Download UBL** when the client is a business,
   has a VAT number, and the invoice is not a draft
   (`GET /invoices/<id>/ubl.xml`).
3. `app/services/ubl.py:build_invoice_xml` builds XML from **invoice
   snapshot lines** only, plus Settings seller fields and client buyer
   fields. Type code 380 (invoice) or 381 (credit note).
4. PDF remains the human-readable copy; UBL is streamed on download.
5. Tests assert element presence and that TaxExclusiveAmount / TaxAmount
   reconcile with the invoice model (mixed 6%/21%).

**Still out of scope for A:** access-point credentials, full Peppol
schematron validation, multi-currency.

## Phase B — Access-point delivery (not implemented)

1. Settings: Peppol participant ID, access-point API URL, API key
   (env-backed secrets preferred).
2. Reuse the webhook outbox (`WebhookDelivery`) for Peppol send attempts
   with backoff.
3. Status on invoice: `peppol_status` = unset / queued / sent / failed.
4. Manual “Send via Peppol” admin action; never auto-send on create.

## Non-goals

- Replacing the internal invoice numbering or PDF workflow.
- Becoming a multi-tenant Peppol service bureau.
- Multi-shop tenancy (see [MULTI_SHOP.md](MULTI_SHOP.md)).
