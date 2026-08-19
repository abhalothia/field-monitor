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
