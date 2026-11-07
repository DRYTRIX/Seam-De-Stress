# Multi-shop status

The codebase contains a preparatory `Shop` model and nullable `User.shop_id`
(see migration `e5f6a7b8c9d0_…`). **`SHOP_SLUG` in config is unused.**

## Decision (2026-11-06)

**Single-shop only.** Do not treat the schema as multi-tenant isolation.

- No query filters by `shop_id` on orders, clients, inventory, invoices, etc.
- Operators must not assume two shops can share one database safely.
- A future multi-shop effort requires an explicit scoping plan (every tenant
  table gets `shop_id`, settings-per-shop, login binds shop) and product
  approval before partitioning work starts.

Optional later cleanup: stop seeding unused shop rows / document `shop_id` as
reserved. Removing the columns is unnecessary churn while they stay nullable
and unused.
