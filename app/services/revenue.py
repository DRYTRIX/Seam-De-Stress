from datetime import date
from decimal import Decimal

from app.models.invoice import Invoice


def monthly_revenue(months=6):
    """Last ``months`` months (oldest first, including the current one):
    [{"year", "month", "invoiced", "paid", "avg_invoice_value"}]. Credit notes
    subtract from invoiced totals."""
    today = date.today()
    periods = []
    year, month = today.year, today.month
    for _ in range(months):
        periods.append((year, month))
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    periods.reverse()

    invoices = Invoice.query.all()
    results = []
    for year, month in periods:
        in_period = [inv for inv in invoices if inv.issue_date.year == year and inv.issue_date.month == month]
        invoiced = Decimal("0.00")
        paid = Decimal("0.00")
        regular_count = 0
        regular_total = Decimal("0.00")
        for inv in in_period:
            if getattr(inv, "invoice_type", "invoice") == "credit_note":
                invoiced -= abs(inv.total)
            else:
                invoiced += inv.total
                regular_count += 1
                regular_total += inv.total
                if inv.status == "paid":
                    paid += inv.total
        avg = (regular_total / regular_count).quantize(Decimal("0.01")) if regular_count else Decimal("0.00")
        results.append(
            {
                "year": year,
                "month": month,
                "invoiced": invoiced,
                "paid": paid,
                "avg_invoice_value": avg,
            }
        )
    return results
