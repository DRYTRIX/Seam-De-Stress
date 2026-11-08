"""UBL-BIS Billing 3.0 XML export for Belgian Peppol Phase A (file download only)."""

from decimal import Decimal
from xml.etree import ElementTree as ET
from xml.etree.ElementTree import Element, SubElement, tostring

UBL_NS = "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
CAC_NS = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
CBC_NS = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
CUSTOMIZATION_ID = "urn:cen.eu:en16931:2017#compliant#urn:fdc:peppol.eu:2017:poacc:billing:3.0"
PROFILE_ID = "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0"

NSMAP = {"": UBL_NS, "cac": CAC_NS, "cbc": CBC_NS}


def _q(ns, tag):
    return f"{{{ns}}}{tag}"


def _cbc(parent, tag, text=None, **attrs):
    el = SubElement(parent, _q(CBC_NS, tag), attrs)
    if text is not None:
        el.text = str(text)
    return el


def _cac(parent, tag):
    return SubElement(parent, _q(CAC_NS, tag))


def _money(el_parent, tag, amount, currency="EUR"):
    return _cbc(el_parent, tag, f"{Decimal(amount):.2f}", currencyID=currency)


def build_invoice_xml(invoice, settings) -> bytes:
    """Build a minimal UBL-BIS 3.0 Invoice (or CreditNote-shaped Invoice with
    type code 381) from snapshot lines. Caller must ensure the client is a
    business with a VAT number and the invoice is not a draft."""
    client = invoice.client
    currency = settings.default_currency or "EUR"
    is_credit = invoice.is_credit_note
    root_tag = "CreditNote" if is_credit else "Invoice"
    # Credit notes still use the Invoice customization profile with type 381
    # for Phase A; root stays Invoice for a single builder path.
    root_tag = "Invoice"
    type_code = "381" if is_credit else "380"

    for prefix, uri in NSMAP.items():
        if prefix:
            ET.register_namespace(prefix, uri)

    root = Element(_q(UBL_NS, root_tag))
    _cbc(root, "CustomizationID", CUSTOMIZATION_ID)
    _cbc(root, "ProfileID", PROFILE_ID)
    _cbc(root, "ID", invoice.invoice_number)
    _cbc(root, "IssueDate", invoice.issue_date.isoformat())
    if invoice.due_date:
        _cbc(root, "DueDate", invoice.due_date.isoformat())
    _cbc(root, "InvoiceTypeCode", type_code)
    _cbc(root, "DocumentCurrencyCode", currency)

    # Seller
    supplier = _cac(root, "AccountingSupplierParty")
    party = _cac(supplier, "Party")
    if settings.company_vat_number:
        tax = _cac(party, "PartyTaxScheme")
        _cbc(tax, "CompanyID", settings.company_vat_number)
        scheme = _cac(tax, "TaxScheme")
        _cbc(scheme, "ID", "VAT")
    legal = _cac(party, "PartyLegalEntity")
    _cbc(legal, "RegistrationName", settings.company_name or "Shop")
    if settings.company_address:
        addr = _cac(party, "PostalAddress")
        _cbc(addr, "StreetName", settings.company_address.split("\n")[0])
        country = _cac(addr, "Country")
        _cbc(country, "IdentificationCode", "BE")

    # Buyer
    customer = _cac(root, "AccountingCustomerParty")
    cparty = _cac(customer, "Party")
    if client.vat_number:
        tax = _cac(cparty, "PartyTaxScheme")
        _cbc(tax, "CompanyID", client.vat_number)
        scheme = _cac(tax, "TaxScheme")
        _cbc(scheme, "ID", "VAT")
    clegal = _cac(cparty, "PartyLegalEntity")
    _cbc(clegal, "RegistrationName", client.name)
    if client.address:
        addr = _cac(cparty, "PostalAddress")
        _cbc(addr, "StreetName", client.address.split("\n")[0])
        country = _cac(addr, "Country")
        _cbc(country, "IdentificationCode", "BE")
    if client.peppol_id:
        endpoint = _cbc(cparty, "EndpointID", client.peppol_id)
        endpoint.set("schemeID", "0208")

    if settings.company_iban:
        payment = _cac(root, "PaymentMeans")
        _cbc(payment, "PaymentMeansCode", "30")
        account = _cac(payment, "PayeeFinancialAccount")
        _cbc(account, "ID", settings.company_iban)

    tax_total = _cac(root, "TaxTotal")
    _money(tax_total, "TaxAmount", invoice.vat_total, currency)
    for rate, bucket in invoice.vat_breakdown.items():
        sub = _cac(tax_total, "TaxSubtotal")
        _money(sub, "TaxableAmount", bucket["subtotal"], currency)
        _money(sub, "TaxAmount", bucket["vat_amount"], currency)
        cat = _cac(sub, "TaxCategory")
        _cbc(cat, "ID", "S")
        _cbc(cat, "Percent", f"{Decimal(rate):.2f}")
        scheme = _cac(cat, "TaxScheme")
        _cbc(scheme, "ID", "VAT")

    monetary = _cac(root, "LegalMonetaryTotal")
    _money(monetary, "LineExtensionAmount", invoice.subtotal, currency)
    _money(monetary, "TaxExclusiveAmount", invoice.subtotal, currency)
    _money(monetary, "TaxInclusiveAmount", invoice.total, currency)
    _money(monetary, "PayableAmount", invoice.balance_due if not is_credit else invoice.total, currency)

    for index, line in enumerate(invoice.lines, start=1):
        inv_line = _cac(root, "InvoiceLine")
        _cbc(inv_line, "ID", str(index))
        _cbc(inv_line, "InvoicedQuantity", f"{Decimal(line.quantity):.2f}", unitCode="C62")
        _money(inv_line, "LineExtensionAmount", line.line_total, currency)
        item = _cac(inv_line, "Item")
        _cbc(item, "Name", line.description)
        tax_cat = _cac(item, "ClassifiedTaxCategory")
        _cbc(tax_cat, "ID", "S")
        _cbc(tax_cat, "Percent", f"{Decimal(line.vat_rate):.2f}")
        scheme = _cac(tax_cat, "TaxScheme")
        _cbc(scheme, "ID", "VAT")
        price = _cac(inv_line, "Price")
        _money(price, "PriceAmount", line.unit_price, currency)

    return tostring(root, encoding="utf-8", xml_declaration=True)


def can_export_ubl(invoice):
    client = invoice.client
    return (
        invoice.status != "draft"
        and bool(client.is_business)
        and bool(client.vat_number)
    )
