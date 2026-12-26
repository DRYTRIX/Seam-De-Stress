"""Anonymous install census client tests."""

import uuid
from unittest.mock import patch

import pytest

from app.config import analytics_defaults
from app.extensions import db
from app.models.settings import Settings
from app.services import census as census_svc


@pytest.fixture(autouse=True)
def _clear_telemetry_env(monkeypatch):
    monkeypatch.delenv("ENABLE_TELEMETRY", raising=False)
    monkeypatch.delenv("CENSUS_DEBUG_LOGGING", raising=False)
    monkeypatch.setattr(
        analytics_defaults,
        "CENSUS_URL_DEFAULT",
        "https://analytics.timetracker.drytrix.com",
    )


def test_bucket_helpers():
    assert census_svc._bucket_user_count(0) == "0"
    assert census_svc._bucket_user_count(1) == "1"
    assert census_svc._bucket_user_count(4) == "2-5"
    assert census_svc._bucket_user_count(20) == "6-20"
    assert census_svc._bucket_user_count(101) == "101+"
    assert census_svc._bucket_client_count(0) == "0"
    assert census_svc._bucket_client_count(10) == "1-10"
    assert census_svc._bucket_client_count(50) == "11-50"
    assert census_svc._bucket_client_count(201) == "201+"


def test_sanitize_drops_unknown_keys_and_features():
    raw = {
        "schema_version": 3,
        "app": "wrong",
        "install_id": "abc",
        "event": "heartbeat",
        "app_version": "1.0.0",
        "install_method": "compose",
        "platform": "Linux",
        "architecture": "x86_64",
        "release_channel": "default",
        "locale": "en_US",
        "evil": "nope",
        "dims": {
            "user_count_bucket": "1",
            "client_count_bucket": "1-10",
            "db_backend": "sqlite",
            "deploy_target": "compose",
            "runtime": "3.12",
            "features": ["invoices", "not-a-feature", "portal", "invoices"],
            "secret": "drop-me",
        },
    }
    clean = census_svc._sanitize_census_payload(raw)
    assert clean is not None
    assert "evil" not in clean
    assert clean["app"] == "seamdestress"
    assert clean["dims"]["features"] == ["invoices", "portal"]
    assert "secret" not in clean["dims"]


def test_sanitize_rejects_unknown_event():
    assert census_svc._sanitize_census_payload({"event": "nope"}) is None


def test_disabled_by_default(app):
    settings = Settings.get_solo()
    assert settings.telemetry_enabled is False
    assert census_svc.is_census_enabled() is False
    assert census_svc.send_heartbeat() is False


def test_enable_telemetry_env_override(app, monkeypatch):
    monkeypatch.setenv("ENABLE_TELEMETRY", "true")
    assert census_svc.is_census_enabled() is True


def test_saas_skips_census(app, monkeypatch):
    monkeypatch.setitem(app.config, "DEPLOYMENT_MODE", "saas")
    settings = Settings.get_solo()
    settings.telemetry_enabled = True
    db.session.commit()
    assert census_svc.is_census_enabled() is False
    assert census_svc.run_scheduled_census()["skipped"] is True


def test_no_url_skips_post(app, monkeypatch):
    monkeypatch.setattr(analytics_defaults, "CENSUS_URL_DEFAULT", "%%CENSUS_URL_PLACEHOLDER%%")
    settings = Settings.get_solo()
    settings.telemetry_enabled = True
    db.session.commit()
    assert census_svc._census_ping_url() is None
    assert census_svc.send_heartbeat() is False


def test_build_payload_and_post(app, admin_user):
    settings = Settings.get_solo()
    settings.telemetry_enabled = True
    db.session.commit()

    with patch.object(census_svc, "_post_census_payload", return_value=True) as post:
        ok = census_svc.send_first_seen()
        assert ok is True
        post.assert_called_once()
        payload = post.call_args[0][0]
        assert payload["event"] == "first_seen"
        assert payload["app"] == "seamdestress"
        assert payload["schema_version"] == 3
        assert str(uuid.UUID(payload["install_id"])) == payload["install_id"]
        assert payload["locale"] == app.config["BABEL_DEFAULT_LOCALE"]
        assert "user_count_bucket" in payload["dims"]
        assert "client_count_bucket" in payload["dims"]
        assert payload["dims"]["db_backend"] in ("sqlite", "postgres", "other", "unknown")


def test_first_seen_idempotent(app):
    settings = Settings.get_solo()
    settings.telemetry_enabled = True
    db.session.commit()

    with patch.object(census_svc, "_post_census_payload", return_value=True) as post:
        # Simulate successful first_seen marking
        with patch.object(census_svc, "_mark_first_seen_sent") as mark:

            def _post(payload):
                if payload.get("event") == "first_seen":
                    settings.census_first_seen_sent_at = settings.created_at or settings.updated_at
                    from datetime import datetime, timezone

                    settings.census_first_seen_sent_at = datetime.now(timezone.utc)
                    db.session.commit()
                return True

            post.side_effect = _post
            assert census_svc.send_first_seen() is True
            assert census_svc.send_first_seen() is False
            assert post.call_count == 1
            mark.assert_not_called()  # side_effect already marked


def test_upgraded_when_version_changes(app, monkeypatch):
    settings = Settings.get_solo()
    settings.telemetry_enabled = True
    settings.census_last_reported_version = "1.0.0"
    db.session.commit()
    monkeypatch.setenv("APP_VERSION", "1.1.0")

    with patch.object(census_svc, "_post_census_payload", return_value=True) as post:
        assert census_svc.send_upgraded_if_needed() is True
        payload = post.call_args[0][0]
        assert payload["event"] == "upgraded"
        assert payload["previous_version"] == "1.0.0"


def test_scheduled_census(app):
    settings = Settings.get_solo()
    settings.telemetry_enabled = True
    db.session.commit()

    with patch.object(census_svc, "_post_census_payload", return_value=True) as post:

        def _post(payload):
            if payload.get("event") == "first_seen":
                from datetime import datetime, timezone

                settings.census_first_seen_sent_at = datetime.now(timezone.utc)
                settings.census_last_reported_version = payload.get("app_version")
                db.session.commit()
            return True

        post.side_effect = _post
        first = census_svc.run_scheduled_census()
        assert first["first_seen"] is True
        assert first["skipped"] is False

        second = census_svc.run_scheduled_census()
        assert second["first_seen"] is False
        assert second["heartbeat"] is True


def test_cli_send_census(runner, app):
    settings = Settings.get_solo()
    settings.telemetry_enabled = True
    db.session.commit()
    with patch.object(census_svc, "_post_census_payload", return_value=True):
        result = runner.invoke(args=["send-census"])
    assert result.exit_code == 0
    assert "Census:" in result.output


def test_settings_toggle_opt_in_and_out(client, admin_user, login):
    login(admin_user)
    settings = Settings.get_solo()
    assert settings.telemetry_enabled is False

    # Pull form defaults then enable telemetry
    get_resp = client.get("/settings/")
    assert get_resp.status_code == 200
    assert b"Share anonymous usage statistics" in get_resp.data

    with (
        patch.object(census_svc, "send_on_opt_in", return_value=True) as opt_in,
        patch.object(census_svc, "send_goodbye", return_value=True) as goodbye,
    ):
        data = {
            "daily_capacity_minutes": settings.daily_capacity_minutes,
            "default_low_stock_threshold": str(settings.default_low_stock_threshold),
            "invoice_number_format": settings.invoice_number_format,
            "default_currency": settings.default_currency or "EUR",
            "auto_notify_channel": settings.auto_notify_channel or "email",
            "portal_show_prices": "y",
            "telemetry_enabled": "y",
        }
        resp = client.post("/settings/", data=data, follow_redirects=True)
        assert resp.status_code == 200
        opt_in.assert_called_once()
        goodbye.assert_not_called()

        db.session.refresh(settings)
        assert settings.telemetry_enabled is True

        data.pop("telemetry_enabled")
        resp = client.post("/settings/", data=data, follow_redirects=True)
        assert resp.status_code == 200
        goodbye.assert_called_once()
        db.session.refresh(settings)
        assert settings.telemetry_enabled is False


def test_has_census_configured_placeholder():
    original = analytics_defaults.CENSUS_URL_DEFAULT
    try:
        analytics_defaults.CENSUS_URL_DEFAULT = "%%CENSUS_URL_PLACEHOLDER%%"
        assert analytics_defaults.has_census_configured() is False
        analytics_defaults.CENSUS_URL_DEFAULT = "https://analytics.timetracker.drytrix.com"
        assert analytics_defaults.has_census_configured() is True
    finally:
        analytics_defaults.CENSUS_URL_DEFAULT = original


def test_legacy_token_id_becomes_the_uuid_the_receiver_uses(app):
    """The receiver maps 1.3.0's token ids with this formula; both must agree."""
    token = "Ab3_-" + "x" * 38
    settings = Settings.get_solo()
    settings.census_install_id = token
    db.session.commit()
    expected = str(uuid.uuid5(uuid.NAMESPACE_URL, f"census:seamdestress:{token}"))
    assert census_svc.ensure_install_id() == expected
    assert census_svc.ensure_install_id() == expected
    assert Settings.get_solo().census_install_id == expected
