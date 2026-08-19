import pytest

from ffl.admin_provisioning import provision_portal_manager


def _portal(conn):
    conn.execute(
        """INSERT INTO customer_portals
           (id, slug, display_name, hostname, status, created_at)
           VALUES ('pilot-portal', 'pilot', 'Pilot', 'pilot.example.test', 'active',
                   '2026-08-11T00:00:00+00:00')""",
    )
    conn.commit()


def test_manager_provisioning_is_idempotent_and_returns_only_masked_phone(ffl_db):
    _portal(ffl_db)

    first = provision_portal_manager(
        ffl_db, portal_slug="pilot", person_name="Approved Owner",
        portal_role="owner", phone_e164="+15550100111",
    )
    replay = provision_portal_manager(
        ffl_db, portal_slug="pilot", person_name="Approved Owner",
        portal_role="owner", phone_e164="+15550100111",
    )

    assert first == replay
    assert first["approval_status"] == "approved"
    assert first["login_status"] == "invited"
    assert first["phone_last4"] == "0111"
    assert "+15550100111" not in repr(first)
    assert ffl_db.execute(
        "SELECT COUNT(*) AS count FROM portal_memberships WHERE portal_id = 'pilot-portal'",
    ).fetchone()["count"] == 1


def test_manager_provisioning_rejects_phone_collision_and_role_rewrite(ffl_db):
    _portal(ffl_db)
    provision_portal_manager(
        ffl_db, portal_slug="pilot", person_name="First Admin",
        portal_role="admin", phone_e164="+15550100112",
    )

    with pytest.raises(ValueError, match="another approved identity"):
        provision_portal_manager(
            ffl_db, portal_slug="pilot", person_name="Second Admin",
            portal_role="admin", phone_e164="+15550100112",
        )
    with pytest.raises(ValueError, match="role differs"):
        provision_portal_manager(
            ffl_db, portal_slug="pilot", person_name="First Admin",
            portal_role="owner", phone_e164="+15550100112",
        )
