import re
from pathlib import Path


def test_web_manifest_is_public_and_well_formed(client, app):
    resp = client.get("/manifest.webmanifest")
    assert resp.status_code == 200
    assert "application/manifest+json" in resp.content_type
    data = resp.get_json()
    assert data["display"] == "standalone"
    assert data["start_url"] == "/"
    assert data["theme_color"] == "#4a1f45"
    assert data["name"] == app.config["APP_NAME"]
    assert any(icon["sizes"] == "192x192" for icon in data["icons"])
    assert any(icon["sizes"] == "512x512" for icon in data["icons"])


def test_service_worker_script_is_served_with_root_scope(client):
    resp = client.get("/sw.js")
    assert resp.status_code == 200
    assert "javascript" in resp.content_type
    assert resp.headers.get("Service-Worker-Allowed") == "/"
    body = resp.get_data(as_text=True)
    assert "sds-shell-v3" in body
    assert "/static/css/app.css" in body


def test_service_worker_precache_files_exist():
    # cache.addAll() rejects on a single 404, which would block the whole update.
    paths = re.findall(r'"(/static/[^"]+)"', Path("app/static/sw.js").read_text())
    assert paths
    missing = [path for path in paths if not Path("app" + path).is_file()]
    assert missing == []


def test_staff_shell_includes_pwa_meta(client, staff_user, login):
    login(staff_user)
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert 'rel="manifest"' in html
    assert "/manifest.webmanifest" in html
    assert 'name="theme-color"' in html
    assert 'name="apple-mobile-web-app-capable"' in html
    assert "apple-touch-icon" in html
    assert "pwa-install.js" in html
    assert 'data-pwa-install' in html
    assert "/sw.js" in html or "serviceWorker" in Path("app/static/js/app.js").read_text()


def test_pwa_icon_assets_exist():
    root = Path("app/static/images/pwa")
    assert (root / "icon-192.png").is_file()
    assert (root / "icon-512.png").is_file()
    assert (root / "icon-maskable-512.png").is_file()
    assert (root / "apple-touch-icon.png").is_file()


def test_scan_page_offers_live_camera(client, staff_user, login):
    login(staff_user)
    resp = client.get("/scan")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert 'id="scan-start"' in html
    assert "getUserMedia" in html
    assert 'id="scan-file"' in html


def test_planning_page_includes_touch_move_controls(client, staff_user, login, demo_client, app):
    from datetime import date

    from app.extensions import db
    from app.models.order import Order

    login(staff_user)
    order = Order(
        client_id=demo_client.id,
        promised_date=date.today(),
        scheduled_date=date.today(),
        status="received",
    )
    db.session.add(order)
    db.session.commit()

    resp = client.get("/planning/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert 'data-role="planning-move"' in html
    assert f'data-order-id="{order.id}"' in html
    assert "planning.js" in html
