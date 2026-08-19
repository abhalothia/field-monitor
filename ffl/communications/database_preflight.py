"""Content-free PostgreSQL privilege preflight for the private worker.

The command reports only ready/failed.  It never renders a DSN, role, schema,
table name, row value, or catalog exception.
"""

from __future__ import annotations

import sys
from typing import Any, Mapping

from ffl.persistence.database import database_target, open_connection


COMMUNICATIONS_WORKER_ROLE = "agro_communications_worker"
MIGRATION_HEAD = "0044-agro-communications-worker-role"
PRIVATE_SCHEMA = "agro"

INSERT_TABLES = frozenset({
    "communication_admin_queries",
    "communication_attachments",
    "communication_candidates",
    "communication_consent_events",
    "communication_consents",
    "communication_deliveries",
    "communication_events",
    "communication_evidence_links",
    "communication_farm_reflection_events",
    "communication_farm_reflections",
    "communication_inbound_outcomes",
    "communication_inbound_reviews",
    "communication_interaction_dispatches",
    "communication_interaction_runs",
    "communication_interpretation_confirmations",
    "communication_interpretations",
    "communication_outbox",
    "communication_provider_health",
    "communication_quarantines",
    "communication_receipts",
    "communication_reconciliations",
    "communication_scoped_consent_events",
    "communication_scoped_consents",
    "evidence_artifacts",
})

UPDATE_TABLES = frozenset({
    "communication_admin_queries",
    "communication_attachments",
    "communication_consents",
    "communication_events",
    "communication_farm_reflections",
    "communication_interaction_dispatches",
    "communication_interaction_runs",
    "communication_interpretation_confirmations",
    "communication_interpretations",
    "communication_outbox",
    "communication_prompts",
    "communication_provider_health",
    "communication_receipts",
    "communication_scoped_consents",
    "communication_workflow_run_steps",
})

WRITE_TABLES = INSERT_TABLES | UPDATE_TABLES

READ_TABLES = frozenset({
    # Mutable and append-only worker state.
    *WRITE_TABLES,
    # Communications authority and immutable workflow capture.
    "communication_endpoint_scopes",
    "communication_endpoint_verifications",
    "communication_endpoints",
    "communication_profiles",
    "communication_schema_migrations",
    "communication_templates",
    "communication_workflow_runs",
    "communication_workflow_versions",
    "communication_workflows",
    # Canonical identity, scope, farm, and evidence context.
    "block_parcels",
    "crop_allocations",
    "customer_portals",
    "entity_operating_snapshots",
    "farm_fields",
    "farm_grower_relationships",
    "farms",
    "field_signals",
    "land_parcels",
    "operating_agent_run_recipients",
    "operating_agent_runs",
    "operating_agent_workflow_links",
    "operating_group_memberships",
    "operating_groups",
    "operating_unit_locations",
    "operating_units",
    "operational_blocks",
    "people",
    "person_operating_relationships",
    "place_catalog",
    "place_operating_summaries",
    "portal_memberships",
    "seasons",
    "signal_templates",
    "source_registry",
    "source_runs",
    "task_type_taxonomy",
    "trackolap_records",
    "trackwick_crop_inputs",
    "trackwick_location_observations",
    "trackwick_media_references",
    "trackwick_parties",
    "trackwick_registration_plots",
    "trackwick_registrations",
    "trackwick_task_allocation_links",
    "trackwick_tasks",
    "trackwick_visit_findings",
    "trackwick_visits",
    "trackwick_worker_days",
    "work_items",
})


class DatabasePreflightError(RuntimeError):
    """The worker database target does not satisfy its private contract."""


def _expected_privileges() -> frozenset[tuple[str, str]]:
    privileges = {(table, "SELECT") for table in READ_TABLES}
    privileges.update((table, "INSERT") for table in INSERT_TABLES)
    privileges.update((table, "UPDATE") for table in UPDATE_TABLES)
    return frozenset(privileges)


def validate_preflight_evidence(evidence: Mapping[str, Any]) -> bool:
    """Validate boolean/catalog evidence without including it in an error."""
    expected = _expected_privileges()
    required = (
        evidence.get("schema_exists") is True
        and evidence.get("migration_head") == MIGRATION_HEAD
        and evidence.get("role_exists") is True
        and evidence.get("role_attributes_safe") is True
        and evidence.get("login_uses_role") is True
        and evidence.get("login_memberships_exact") is True
        and evidence.get("schema_usage") is True
        and evidence.get("schema_create") is False
        and evidence.get("role_owns_private_objects") is False
        and evidence.get("exact_role_privileges") == expected
        and evidence.get("effective_required_privileges") is True
        and evidence.get("effective_forbidden_privileges") is False
    )
    if not required:
        raise DatabasePreflightError("communications database preflight failed")
    return True


def collect_preflight_evidence(conn) -> dict[str, Any]:
    """Collect catalog facts only; no application rows or values are returned."""
    schema = conn.execute(
        """SELECT EXISTS (
                   SELECT 1 FROM pg_catalog.pg_namespace WHERE nspname = ?
               ) AS schema_exists,
               has_schema_privilege(?, ?, 'USAGE')
                 AND has_schema_privilege(current_user, ?, 'USAGE') AS schema_usage,
               has_schema_privilege(current_user, ?, 'CREATE') AS schema_create""",
        (
            PRIVATE_SCHEMA, COMMUNICATIONS_WORKER_ROLE, PRIVATE_SCHEMA,
            PRIVATE_SCHEMA, PRIVATE_SCHEMA,
        ),
    ).fetchone()
    role = conn.execute(
        """SELECT COUNT(*) FILTER (WHERE role_definition.rolname = ?) = 1 AS role_exists,
                  COALESCE(bool_and(
                      NOT role_definition.rolsuper
                      AND NOT role_definition.rolcreaterole
                      AND NOT role_definition.rolcreatedb
                      AND NOT role_definition.rolreplication
                      AND NOT role_definition.rolbypassrls
                      AND role_definition.rolinherit
                      AND (role_definition.rolname <> ? OR NOT role_definition.rolcanlogin)
                      AND (
                          role_definition.rolname <> ? OR NOT EXISTS (
                              SELECT 1 FROM pg_catalog.pg_auth_members inherited
                              WHERE inherited.member = role_definition.oid
                          )
                      )
                  ), FALSE) AS role_attributes_safe
           FROM pg_catalog.pg_roles role_definition
           WHERE role_definition.rolname IN (?, current_user)""",
        (
            COMMUNICATIONS_WORKER_ROLE,
            COMMUNICATIONS_WORKER_ROLE,
            COMMUNICATIONS_WORKER_ROLE,
            COMMUNICATIONS_WORKER_ROLE,
        ),
    ).fetchone()
    membership = conn.execute(
        """SELECT pg_has_role(current_user, ?, 'USAGE') AS login_uses_role,
                  (
                      SELECT count(*) = 1
                         AND COALESCE(bool_and(granted.rolname = ?), FALSE)
                      FROM pg_catalog.pg_auth_members direct_membership
                      JOIN pg_catalog.pg_roles login
                        ON login.oid = direct_membership.member
                      JOIN pg_catalog.pg_roles granted
                        ON granted.oid = direct_membership.roleid
                      WHERE login.rolname = current_user
                  ) AS login_memberships_exact""",
        (COMMUNICATIONS_WORKER_ROLE, COMMUNICATIONS_WORKER_ROLE),
    ).fetchone()
    head = conn.execute(
        "SELECT max(version) AS migration_head FROM communication_schema_migrations",
    ).fetchone()
    owner = conn.execute(
        """SELECT (
                   EXISTS (
                       SELECT 1 FROM pg_catalog.pg_namespace namespace
                       JOIN pg_catalog.pg_roles owner ON owner.oid = namespace.nspowner
                       WHERE namespace.nspname = ? AND owner.rolname IN (?, current_user)
                   ) OR EXISTS (
                       SELECT 1 FROM pg_catalog.pg_class object
                       JOIN pg_catalog.pg_namespace namespace ON namespace.oid = object.relnamespace
                       JOIN pg_catalog.pg_roles owner ON owner.oid = object.relowner
                       WHERE namespace.nspname = ? AND owner.rolname IN (?, current_user)
                   ) OR EXISTS (
                       SELECT 1 FROM pg_catalog.pg_proc object
                       JOIN pg_catalog.pg_namespace namespace ON namespace.oid = object.pronamespace
                       JOIN pg_catalog.pg_roles owner ON owner.oid = object.proowner
                       WHERE namespace.nspname = ? AND owner.rolname IN (?, current_user)
                   )
               ) AS owns_private_objects""",
        (
            PRIVATE_SCHEMA, COMMUNICATIONS_WORKER_ROLE,
            PRIVATE_SCHEMA, COMMUNICATIONS_WORKER_ROLE,
            PRIVATE_SCHEMA, COMMUNICATIONS_WORKER_ROLE,
        ),
    ).fetchone()
    granted_rows = conn.execute(
        """SELECT table_name, privilege_type
           FROM information_schema.table_privileges
           WHERE table_schema = ? AND grantee = ?""",
        (PRIVATE_SCHEMA, COMMUNICATIONS_WORKER_ROLE),
    ).fetchall()
    def contract_name(raw_name: str) -> str:
        if raw_name.startswith("agro_"):
            return raw_name[len("agro_"):]
        return "__unexpected_relation__:" + raw_name

    exact_role_privileges = {
        (contract_name(str(row["table_name"])), str(row["privilege_type"]))
        for row in granted_rows
    }

    actual_relations = {
        contract_name(str(row["table_name"])): str(row["table_name"])
        for row in conn.execute(
            """SELECT table_name FROM information_schema.tables
               WHERE table_schema = ?""",
            (PRIVATE_SCHEMA,),
        ).fetchall()
    }
    required_ok = actual_relations.keys() >= READ_TABLES
    forbidden = False
    for table, raw_relation in actual_relations.items():
        relation = PRIVATE_SCHEMA + "." + raw_relation
        for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER"):
            allowed = bool(conn.execute(
                "SELECT has_table_privilege(current_user, ?, ?) AS allowed",
                (relation, privilege),
            ).fetchone()["allowed"])
            expected = (
                privilege == "SELECT" and table in READ_TABLES
                or privilege == "INSERT" and table in INSERT_TABLES
                or privilege == "UPDATE" and table in UPDATE_TABLES
            )
            if expected and not allowed:
                required_ok = False
            if not expected and allowed:
                forbidden = True
    extra = conn.execute(
        """SELECT (
                   EXISTS (
                       SELECT 1 FROM pg_catalog.pg_class sequence
                       JOIN pg_catalog.pg_namespace namespace ON namespace.oid = sequence.relnamespace
                       WHERE namespace.nspname = ? AND sequence.relkind = 'S'
                         AND has_sequence_privilege(current_user, sequence.oid, 'USAGE,SELECT,UPDATE')
                   ) OR EXISTS (
                       SELECT 1 FROM pg_catalog.pg_proc function
                       JOIN pg_catalog.pg_namespace namespace ON namespace.oid = function.pronamespace
                       WHERE namespace.nspname = ?
                         AND has_function_privilege(current_user, function.oid, 'EXECUTE')
                   )
               ) AS forbidden""",
        (PRIVATE_SCHEMA, PRIVATE_SCHEMA),
    ).fetchone()
    forbidden = forbidden or bool(extra["forbidden"])
    return {
        "schema_exists": bool(schema["schema_exists"]),
        "migration_head": head["migration_head"],
        "role_exists": bool(role["role_exists"]),
        "role_attributes_safe": bool(role["role_attributes_safe"]),
        "login_uses_role": bool(membership["login_uses_role"]),
        "login_memberships_exact": bool(membership["login_memberships_exact"]),
        "schema_usage": bool(schema["schema_usage"]),
        "schema_create": bool(schema["schema_create"]),
        "role_owns_private_objects": bool(owner["owns_private_objects"]),
        "exact_role_privileges": exact_role_privileges,
        "effective_required_privileges": required_ok,
        "effective_forbidden_privileges": forbidden,
    }


def run_preflight() -> bool:
    target = database_target()
    if target.dialect != "postgres":
        raise DatabasePreflightError("communications database preflight failed")
    conn = open_connection(target)
    try:
        return validate_preflight_evidence(collect_preflight_evidence(conn))
    finally:
        conn.close()


def main() -> int:
    try:
        run_preflight()
    except Exception:
        print("communications database preflight: failed", file=sys.stderr)
        return 1
    print("communications database preflight: ready")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
