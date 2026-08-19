from ffl.communications import rbac
from ffl.communications.persistence import create_communications_schema
from ffl.persistence.database import open_connection
from ffl.persistence.schema import create_schema


def test_phone_variants_cover_e164_and_local():
    v = rbac._phone_variants("+919354568742")
    assert "9354568742" in v            # bare local for matching stored 10-digit
    assert "+919354568742" in v
    v2 = rbac._phone_variants("9354568742")
    assert "919354568742" in v2 and "+919354568742" in v2


def test_unknown_phone_resolves_to_none(tmp_path):
    conn = open_connection(str(tmp_path / "rbac.db"))
    create_schema(conn)
    create_communications_schema(conn)
    p = rbac.resolve_principal(conn, "+14155550123")
    assert p.role == "none" and p.can_write is False and p.scope == "none"
    assert rbac.farmer_party_ids_in_scope(conn, p) == []
    conn.close()


def test_scope_helper_semantics():
    allp = rbac.Principal(role="admin", phone="+1", can_write=True, scope="all")
    selfp = rbac.Principal(role="farmer", phone="+1", party_id="p1", can_write=True, scope="self")
    # 'all' scope returns None (meaning unrestricted) without touching the DB
    assert rbac.farmer_party_ids_in_scope(None, allp) is None
    # 'self' scope returns exactly the principal's own party without a DB call
    assert rbac.farmer_party_ids_in_scope(None, selfp) == ["p1"]


def test_field_officer_provisioning_and_resolution(tmp_path):
    conn = open_connection(str(tmp_path / "rbac.db"))
    create_schema(conn)
    create_communications_schema(conn)
    rbac.provision_field_officer(conn, phone="+15085550111", display_name="Test Officer")
    p = rbac.resolve_principal(conn, "+15085550111")
    assert p.role == "field_worker" and p.can_write is True and p.scope == "assigned"
    conn.close()


def test_update_request_capture_and_review(tmp_path):
    from ffl.communications import business_tools

    conn = open_connection(str(tmp_path / "rbac.db"))
    create_schema(conn)
    create_communications_schema(conn)
    assert business_tools.pending_updates(conn, {}) == "No pending update requests."
    saved = business_tools.request_record_update(
        conn, requester_phone="+91999", requester_role="farmer",
        subject="mobile changed to 9998887776", target_hint="SOHANLAL",
    )
    assert saved == "mobile changed to 9998887776"
    listed = business_tools.pending_updates(conn, {})
    assert "SOHANLAL" in listed and "9998887776" in listed
    conn.close()
