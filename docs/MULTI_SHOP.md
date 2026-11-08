# Multi-shop / multi-tenant status

## Self-hosted

**Single-shop only.** The preparatory `Shop` model and nullable `User.shop_id`
remain unused for isolation. Do not put two shops in one self-hosted database.

## SaaS (`DEPLOYMENT_MODE=saas`)

Multi-tenancy is **schema-per-store**, not row-level `shop_id` filters. See
[docs/SAAS.md](SAAS.md). Each paying customer gets one store (one subscription)
in its own Postgres schema (`t_<slug>`). The unused `Shop` model stays as-is.
