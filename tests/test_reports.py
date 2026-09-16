

def test_reports_hub_admin_only(client, staff_user, admin_user, login):
    login(staff_user)
    assert client.get("/reports/").status_code == 403
    # logout then admin — login while authenticated is a no-op
    client.post("/auth/logout")
    login(admin_user)
    resp = client.get("/reports/")
    assert resp.status_code == 200
    assert b"Turnaround" in resp.data or b"turnaround" in resp.data.lower()


def test_unpaid_aging_page(client, admin_user, login):
    login(admin_user)
    resp = client.get("/reports/unpaid-aging")
    assert resp.status_code == 200


def test_catalog_usage_page(client, admin_user, login):
    login(admin_user)
    resp = client.get("/reports/catalog-usage")
    assert resp.status_code == 200
