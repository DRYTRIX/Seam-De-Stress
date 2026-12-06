"""SaaS plan catalogue. Prices are the final EUR amount the customer pays
(VAT handling depends on BILLING_VAT_MODE)."""

PLANS = ("solo", "team", "studio")
INTERVALS = ("month", "year")

PLAN_USER_LIMITS = {
    "solo": 1,
    "team": 3,
    "studio": 5,
}

# 1 / 3 / 5 GB
PLAN_STORAGE_BYTES = {
    "solo": 1 * 1024 * 1024 * 1024,
    "team": 3 * 1024 * 1024 * 1024,
    "studio": 5 * 1024 * 1024 * 1024,
}

PLAN_PRICES_MONTHLY_EUR = {
    "solo": 5,
    "team": 12,
    "studio": 20,
}

# 10× monthly = 2 months free
PLAN_PRICES_YEARLY_EUR = {
    "solo": 50,
    "team": 120,
    "studio": 200,
}

PLAN_LABELS = {
    "solo": "Solo",
    "team": "Team",
    "studio": "Studio",
}
