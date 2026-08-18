from pathlib import Path
import re

import pytest

from ffl.communications.database_preflight import (
    COMMUNICATIONS_WORKER_ROLE,
    INSERT_TABLES,
    MIGRATION_HEAD,
    READ_TABLES,
    UPDATE_TABLES,
    WRITE_TABLES,
    DatabasePreflightError,
    validate_preflight_evidence,
)


def _valid_evidence():
    exact_privileges = {
        (table, privilege)
        for table in READ_TABLES
        for privilege in (
            {"SELECT"}
            | ({"INSERT"} if table in INSERT_TABLES else set())
            | ({"UPDATE"} if table in UPDATE_TABLES else set())
        )
    }
    return {
        "schema_exists": True,
        "migration_head": MIGRATION_HEAD,
        "role_exists": True,
        "role_attributes_safe": True,
        "login_uses_role": True,
        "login_memberships_exact": True,
        "schema_usage": True,
        "schema_create": False,
        "role_owns_private_objects": False,
        "exact_role_privileges": exact_privileges,
        "effective_required_privileges": True,
        "effective_forbidden_privileges": False,
    }


def test_communications_worker_database_contract_accepts_only_exact_content_free_evidence():
    assert validate_preflight_evidence(_valid_evidence()) is True

    for key, invalid in (
        ("schema_exists", False),
        ("migration_head", "0043-agro-communication-candidate-record-link"),
        ("role_exists", False),
        ("role_attributes_safe", False),
        ("login_uses_role", False),
        ("login_memberships_exact", False),
        ("schema_usage", False),
        ("schema_create", True),
        ("role_owns_private_objects", True),
        ("effective_required_privileges", False),
        ("effective_forbidden_privileges", True),
    ):
        evidence = _valid_evidence()
        evidence[key] = invalid
        with pytest.raises(DatabasePreflightError):
            validate_preflight_evidence(evidence)

    excessive = _valid_evidence()
    excessive["exact_role_privileges"].add((next(iter(READ_TABLES)), "DELETE"))
    with pytest.raises(DatabasePreflightError):
        validate_preflight_evidence(excessive)


def test_forward_role_migration_is_no_login_exact_and_grants_no_destructive_or_public_access():
    migration_path = Path("db/postgres/0044_agro_communications_worker_role.sql")
    sql = migration_path.read_text(encoding="utf-8")
    normalized = " ".join(sql.split())

    assert COMMUNICATIONS_WORKER_ROLE == "agro_communications_worker"
    assert MIGRATION_HEAD == "0044-agro-communications-worker-role"
    assert "FROM pg_catalog.pg_roles" in normalized
    for unsafe_attribute in (
        "rolsuper", "rolcreaterole", "rolcreatedb", "rolcanlogin",
        "rolreplication", "rolbypassrls",
    ):
        assert unsafe_attribute in sql
    assert "REVOKE ALL ON ALL TABLES IN SCHEMA agro FROM agro_communications_worker" in normalized
    assert "REVOKE ALL ON ALL SEQUENCES IN SCHEMA agro FROM agro_communications_worker" in normalized
    assert "REVOKE ALL ON ALL FUNCTIONS IN SCHEMA agro FROM agro_communications_worker" in normalized
    assert "GRANT USAGE ON SCHEMA agro TO agro_communications_worker" in normalized
    assert "REVOKE CREATE ON SCHEMA agro FROM agro_communications_worker" in normalized
    assert MIGRATION_HEAD in sql
    assert "CREATE ROLE" not in sql
    assert "ALTER ROLE" not in sql
    assert re.search(r"GRANT\s+(?:ALL|DELETE|TRUNCATE|REFERENCES|TRIGGER|CREATE|EXECUTE)", sql, re.IGNORECASE) is None
    assert re.search(r"GRANT[^;]+\b(?:PUBLIC|anon|authenticated)\b", sql, re.IGNORECASE) is None
    for table in READ_TABLES:
        assert "agro_" + table in sql
    for table in WRITE_TABLES:
        assert "agro_" + table in sql


def test_worker_role_has_no_sequence_or_function_requirement():
    assert all(not table.endswith("_seq") for table in READ_TABLES)
    assert WRITE_TABLES == INSERT_TABLES | UPDATE_TABLES
    assert WRITE_TABLES < READ_TABLES


def test_runbook_preflight_loads_root_owned_env_then_drops_os_privileges_and_opens_database():
    runbook = Path("docs/ffl/LOOPMESSAGE-RUNBOOK.md").read_text(encoding="utf-8")
    command = runbook[runbook.index("sudo sh -ceu '") : runbook.index("\n'\n```", runbook.index("sudo sh -ceu '"))]

    assert command.index(". /etc/ffl/communications-worker.env") < command.index("runuser --user ffl-communications")
    assert "--preserve-environment" in command
    assert "/srv/ffl/app/.venv/bin/python -m ffl.communications.database_preflight" in command
    assert "python -c" not in command
    assert "agro_communications_worker" in runbook
    assert "0044_agro_communications_worker_role.sql" in runbook
    assert "prints no DSN, schema, catalog data, or application data" in runbook
