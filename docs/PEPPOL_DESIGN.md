# Belgian e-invoicing (Peppol) — design only

**Status:** design approved for later implementation; **not implemented**.

## Context

Seam(De)Stress already issues WeasyPrint PDF invoices for a single Belgian shop.
B2B clients may eventually need structured electronic invoices (Peppol / UBL-BIS 3.0).
Consumer (B2C) alterations remain PDF/HTML.

## Proposed phases

### Phase A — UBL-BIS 3.0 XML export (no network)

1. Add `Client.is_business` (bool) and `Client.vat_number` (nullable string).
2. On invoice detail (admin): **Download UBL** button when client is business and invoice is not draft/void.
3. Generate UBL-BIS Billing 3.0 XML from the **invoice snapshot lines** (never live order lines), shop `Settings` seller fields, and client buyer fields.
4. Keep existing PDF as the human-readable copy; UBL is an additive artifact stored optionally under `UPLOAD_FOLDER/invoices/<number>.xml` or streamed on download only.
5. Validate with a fixture against the Peppol BIS Billing schema subset we emit.

**Out of scope for A:** access-point credentials, credit-note UBL variants beyond what we already model, multi-currency.

### Phase B — Access-point delivery

1. Settings: Peppol participant ID, access-point API URL, API key (env-backed secrets preferred).
2. Reuse the **webhook outbox** pattern (`WebhookDelivery`-style) for Peppol send attempts with backoff.
3. Status on invoice: `peppol_status` = unset / queued / sent / failed.
4. Manual “Send via Peppol” admin action; never auto-send on create.

## Non-goals

- Replacing the internal invoice numbering or PDF workflow.
- Becoming a multi-tenant Peppol service bureau.

## Decision needed before coding

Confirm Phase A only vs A+B timeline, and whether every business client must have a VAT number before UBL download is offered.
