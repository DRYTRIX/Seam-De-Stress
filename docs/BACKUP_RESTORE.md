# Backup and restore

## What to back up

1. **Postgres database** — all operational data, including garment photos and the
   shop logo (stored as `stored_files` rows since Milestone 11).

SQLite local-dev files are not a supported backup target for production. A
separate uploads volume is **no longer required** for new deployments; existing
installations that still have files under `UPLOAD_FOLDER` are migrated into the
database by migration `j0e1f2a3b4c5` on upgrade.

## In-app Postgres dump

Admin → Settings → **Download Postgres backup** (`GET /settings/backup`).

- Runs `pg_dump` inside the app environment and returns `seamdestress-backup.sql.gz`.
- Requires `pg_dump` on the PATH and a Postgres `SQLALCHEMY_DATABASE_URI`.
- Includes photos and the logo (they live in the database).

## Tenant data export (JSON + files)

Admin → Settings → **Export shop data**, or `flask export-data`. Produces a zip
of JSON tables plus binary files — useful for leaving SaaS or migrating to
self-hosted.

## Compose volume backup (recommended)

```bash
# From the machine hosting Docker
docker compose exec -T db pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB" | gzip > seam-$(date +%F).sql.gz
```

## Restore (Postgres)

```bash
gunzip -c seam-YYYY-MM-DD.sql.gz | docker compose exec -T db psql -U "$POSTGRES_USER" "$POSTGRES_DB"
```

Prefer restoring into an empty database (or after `drop schema public cascade; create schema public;`) so objects do not collide. Then restart the app so `flask db upgrade` is a no-op on an already-migrated dump.

## Test restore checklist

1. Take a dump from a seeded environment (`flask seed --demo`).
2. Restore into a throwaway compose project.
3. Log in as admin, open a garment photo, download an invoice PDF, confirm order codes match.
4. Record the date of the last successful drill in your ops notes.
