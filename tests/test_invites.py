"""Staff invites by email: create, accept via link, expiry, resend."""

import re
from datetime import timedelta

import pytest

import app.services.invites as invites_service
from app.extensions import db
from app.models.mixins import utcnow
from app.models.user import User, UserInvite
from app.services.notifications import NotificationError


@pytest.fixture()
def outbox(monkeypatch):
    sent = []

    class FakeChannel:
        def send(self, to, subject, body, **kwargs):
            sent.append({"to": to, "subject": subject, "body": body})

    monkeypatch.setattr(invites_service, "get_email_channel", FakeChannel)
    return sent


def _invite_link(body):
    return re.search(r"https?://[^/\s]+(/auth/invite/\S+)", body).group(1)


def _logout(client):
    client.post("/auth/logout")


def test_invite_emails_link_and_accept_creates_staff(client, admin_user, login, outbox):
    login(admin_user)
    resp = client.post("/users/invites", data={"email": "New.Hire@Example.com"}, follow_redirects=True)
    assert b"Invite emailed to new.hire@example.com" in resp.data
    assert outbox[0]["to"] == "new.hire@example.com"
    link = _invite_link(outbox[0]["body"])
    invite = UserInvite.query.filter_by(email="new.hire@example.com").one()
    assert invite.token_hash and link.rsplit("/", 1)[1] != invite.token_hash  # only the hash is stored

    _logout(client)
    page = client.get(link)
    assert page.status_code == 200
    assert b'value="new.hire"' in page.data  # suggested from the email

    resp = client.post(
        link,
        data={
            "full_name": "New Hire",
            "username": "newhire",
            "password": "longpassword1",
            "confirm_password": "longpassword1",
        },
    )
    assert resp.status_code in (302, 303)
    user = User.query.filter_by(username="newhire").one()
    assert user.role == "staff"
    assert user.email == "new.hire@example.com"
    assert user.check_password("longpassword1")
    assert UserInvite.query.filter_by(email="new.hire@example.com").one().accepted_user_id == user.id

    # The link is single-use.
    _logout(client)
    again = client.get(link, follow_redirects=True)
    assert b"invalid or has expired" in again.data


def test_failed_email_shows_shareable_link(client, admin_user, login, monkeypatch):
    class BrokenChannel:
        def send(self, **kwargs):
            raise NotificationError("SMTP not configured")

    monkeypatch.setattr(invites_service, "get_email_channel", BrokenChannel)
    login(admin_user)
    resp = client.post("/users/invites", data={"email": "x@example.com"}, follow_redirects=True)
    assert b"could not be sent" in resp.data
    assert b"/auth/invite/" in resp.data


def test_expired_invite_link_rejected(client, admin_user, login, outbox):
    login(admin_user)
    client.post("/users/invites", data={"email": "late@example.com"})
    link = _invite_link(outbox[0]["body"])
    invite = UserInvite.query.filter_by(email="late@example.com").one()
    invite.expires_at = utcnow() - timedelta(minutes=1)
    db.session.commit()

    _logout(client)
    resp = client.get(link, follow_redirects=True)
    assert b"invalid or has expired" in resp.data


def test_resend_invalidates_previous_link(client, admin_user, login, outbox):
    login(admin_user)
    client.post("/users/invites", data={"email": "again@example.com"})
    invite = UserInvite.query.filter_by(email="again@example.com").one()
    client.post(f"/users/invites/{invite.id}/resend")
    assert len(outbox) == 2
    old_link, new_link = _invite_link(outbox[0]["body"]), _invite_link(outbox[1]["body"])

    _logout(client)
    assert b"invalid or has expired" in client.get(old_link, follow_redirects=True).data
    assert client.get(new_link).status_code == 200


def test_invites_available_without_google(client, admin_user, login):
    login(admin_user)
    html = client.get("/users/").get_data(as_text=True)
    assert "Invite a colleague" in html
