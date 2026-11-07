# Backup and restore

## What to back up

1. **Postgres database** — all operational data.
2. **Upload volume** — garment photos + logo (`UPLOAD_FOLDER`, Docker volume typically `…_uploads`).

SQLite local-dev files are not a supported backup target for production.

## In-app Postgres dump

Admin → Settings → **Download Postgres backup** (`GET /settings/backup`).

- Runs `pg_dump` inside the app environment and returns `seamdestress-backup.sql.gz`.
- Requires `pg_dump` on the PATH and a Postgres `SQLALCHEMY_DATABASE_URI`.
- Does **not** include the uploads volume.

## Compose volume backup (recommended)

```bash
# From the machine hosting Docker
docker compose exec -T db pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB" | gzip > seam-$(date +%F).sql.gz

# Uploads volume name from `docker volume ls`
docker run --rm -v seam-de-stress_uploads:/data -v "$PWD":/backup alpine \
  tar czf /backup/seam-uploads-$(date +%F).tar.gz -C /data .
```

## Restore (Postgres)

```bash
gunzip -c seam-YYYY-MM-DD.sql.gz | docker compose exec -T db psql -U "$POSTGRES_USER" "$POSTGRES_DB"
```

Prefer restoring into an empty database (or after `drop schema public cascade; create schema public;`) so objects do not collide. Then restart the app so `flask db upgrade` is a no-op on an already-migrated dump.

## Restore (uploads)

```bash
docker run --rm -v seam-de-stress_uploads:/data -v "$PWD":/backup alpine \
  tar xzf /backup/seam-uploads-YYYY-MM-DD.tar.gz -C /data
```

## Test restore checklist

1. Take a dump + uploads tarball from a seeded environment (`flask seed --demo`).
2. Restore into a throwaway compose project.
3. Log in as admin, open a garment photo, download an invoice PDF, confirm order codes match.
4. Record the date of the last successful drill in your ops notes.
