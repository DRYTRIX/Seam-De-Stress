from app.extensions import db
from app.models.user import User


def test_users_requires_login(client):
    resp = client.get("/users/", follow_redirects=False)
    assert resp.status_code == 302


def test_staff_cannot_access_users(client, staff_user, login):
    login(staff_user)
    resp = client.get("/users/")
    assert resp.status_code == 403


def test_admin_can_create_user(client, admin_user, login):
    login(admin_user)
    resp = client.post(
        "/users/new",
        data={
            "username": "newstaff",
            "full_name": "New Staffer",
            "email": "newstaff@example.com",
            "role": "staff",
            "preferred_language": "en",
            "password": "supersecret123",
            "confirm_password": "supersecret123",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    user = User.query.filter_by(username="newstaff").first()
    assert user is not None
    assert user.check_password("supersecret123")
    assert user.role == "staff"


def test_create_user_rejects_duplicate_username(client, admin_user, login):
    login(admin_user)
    resp = client.post(
        "/users/new",
        data={
            "username": "admin",
            "full_name": "Duplicate",
            "email": "",
            "role": "staff",
            "preferred_language": "en",
            "password": "supersecret123",
            "confirm_password": "supersecret123",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert User.query.filter_by(username="admin").count() == 1


def test_admin_can_edit_user(client, admin_user, staff_user, login):
    login(admin_user)
    resp = client.post(
        f"/users/{staff_user.id}/edit",
        data={
            "full_name": "Updated Name",
            "email": "staff@example.com",
            "role": "admin",
            "preferred_language": "fr",
            "is_active_flag": "y",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    updated = db.session.get(User, staff_user.id)
    assert updated.full_name == "Updated Name"
    assert updated.role == "admin"


def test_admin_can_set_password(client, admin_user, staff_user, login):
    login(admin_user)
    resp = client.post(
        f"/users/{staff_user.id}/reset-password",
        data={"password": "brandnewpass1", "confirm_password": "brandnewpass1"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    updated = db.session.get(User, staff_user.id)
    assert updated.check_password("brandnewpass1")


def test_admin_can_toggle_active(client, admin_user, staff_user, login):
    login(admin_user)
    assert staff_user.is_active_flag is True
    resp = client.post(f"/users/{staff_user.id}/toggle-active", follow_redirects=True)
    assert resp.status_code == 200
    assert db.session.get(User, staff_user.id).is_active_flag is False


def test_admin_cannot_edit_self_from_users_screen(client, admin_user, login):
    login(admin_user)
    resp = client.post(
        f"/users/{admin_user.id}/edit",
        data={
            "full_name": "Should Not Apply",
            "email": "admin@example.com",
            "role": "staff",
            "preferred_language": "en",
            "is_active_flag": "",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert resp.request.path == "/auth/account"
    assert db.session.get(User, admin_user.id).role == "admin"


def test_admin_cannot_deactivate_self(client, admin_user, login):
    login(admin_user)
    resp = client.post(f"/users/{admin_user.id}/toggle-active", follow_redirects=True)
    assert resp.status_code == 200
    assert db.session.get(User, admin_user.id).is_active_flag is True
