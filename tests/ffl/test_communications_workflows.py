"""Versioned, allocation-specific farmer workflow safety checks."""

from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

import pytest

from ffl.communications.persistence import (
    create_communication_profile,
    create_communications_schema,
    create_template,
    publish_template,
    set_scoped_consent,
    verify_endpoint,
)
from ffl.communications.campaigns import (
    complete_workflow_response,
    process_due_workflow_steps,
    schedule_due_weekly_workflows,
)
from ffl.communications.fake import FakeLoopMessageProvider
from ffl.communications import outbox as outbox_module
from ffl.communications.outbox import dispatch_due_workflows
from ffl.communications.workflows import (
    create_workflow_draft,
    create_workflow_runs,
    eligible_workflow_targets,
    publish_weekly_farmer_workflow,
    publish_workflow_version,
)
from ffl.persistence import repository
from ffl.persistence.database import translate_sqlite_sql
from ffl.services import agent_execution, operating_groups


ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "db" / "postgres" / "0021_agro_communications_control_plane.sql"
FOLLOWUP_MIGRATION = ROOT / "db" / "postgres" / "0032_agro_communication_workflow_followups.sql"


@pytest.fixture
def workflow_context(ffl_db, crop_allocation):
    create_communications_schema(ffl_db)
    now = "2026-08-07T12:00:00+00:00"
    admin = repository.create_person(ffl_db, "Workflow Admin", "manager")
    farmer = repository.create_person(ffl_db, "Workflow Farmer", "grower")
    ffl_db.execute(
        "INSERT INTO customer_portals VALUES (?, ?, ?, ?, 'active', ?)",
        ("workflow-portal", "workflow-portal", "Workflow Portal", "workflow.example.test", now),
    )
    for person, identity_id, role in (
        (admin, "workflow-admin-identity", "admin"),
        (farmer, "workflow-farmer-identity", "farmer"),
    ):
        ffl_db.execute(
            """INSERT INTO portal_identities
               (id, person_id, phone_e164, auth_subject, identity_status, invited_at,
                verified_at, last_authenticated_at, created_at)
               VALUES (?, ?, ?, ?, 'active', ?, ?, NULL, ?)""",
            (identity_id, person.id, "+91960000000" + str(1 if role == "admin" else 2),
             "workflow-" + role, now, now, now),
        )
        ffl_db.execute(
            """INSERT INTO portal_memberships
               (id, portal_id, person_id, identity_id, portal_role, membership_status,
                invited_at, activated_at, created_at)
               VALUES (?, 'workflow-portal', ?, ?, ?, 'active', ?, ?, ?)""",
            ("workflow-" + role + "-membership", person.id, identity_id, role, now, now, now),
        )
    second_block = repository.create_operational_block(
        ffl_db, crop_allocation.operating_unit_id, "Workflow Second Block", 2.0,
    )
    second = repository.create_crop_allocation(
        ffl_db, crop_allocation.operating_unit_id, second_block.id, crop_allocation.season_id,
        "Rice", None, 2.0,
    )
    for allocation in (crop_allocation, second):
        repository.create_person_operating_relationship(
            ffl_db, farmer.id, "crop_allocation", allocation.id, "grower", "2026-06-01",
            provenance="reviewed workflow farmer coverage",
        )
    ffl_db.commit()
    profile = create_communication_profile(
        ffl_db, "workflow-portal", farmer.id, "hi-IN", "Asia/Kolkata",
    )
    endpoint = verify_endpoint(
        ffl_db, profile["id"], "loopmessage", "+919876540101", "reviewed roster", admin.id,
    )
    for allocation in (crop_allocation, second):
        set_scoped_consent(
            ffl_db, profile["id"], endpoint["id"], "weekly_farmer_checkin",
            "crop_allocation", allocation.id, True, "signed workflow consent", admin.id,
        )
    template = create_template(
        ffl_db, "weekly-farmer", 1, "hi-IN", "weekly_farmer_checkin", "Weekly check-in",
        admin.id, provider_template_id="weekly-farmer-v1", provider_approval_state="approved",
    )
    publish_template(ffl_db, template["id"], admin.id)
    return type("WorkflowContext", (), {
        "conn": ffl_db, "admin": admin, "farmer": farmer, "profile": profile,
        "endpoint": endpoint, "first": crop_allocation, "second": second, "template": template,
    })()


def _draft(context, **overrides):
    data = {
        "workflow_key": "weekly-farmer-checkin",
        "owner_id": context.admin.id,
        "purpose": "weekly_farmer_checkin",
        "trigger": {"kind": "weekly_farmer_checkin"},
        "audience": {
            "portal_id": "workflow-portal", "portal_role": "farmer", "active_allocation": True,
        },
        "template_id": context.template["id"],
        "expected_intents": ("confirm", "report_deviation", "request_callback", "help"),
        "response_deadline_hours": 72,
        "quiet_hours": ("22:00", "06:00"),
        "frequency_cap": 7,
        "escalation_owner_id": context.admin.id,
    }
    data.update(overrides)
    return create_workflow_draft(context.conn, **data)


def _group_weekly_agent(monkeypatch, group_keys):
    original = agent_execution.get_agent_definition
    weekly = replace(
        original("weekly-farm-reflection"), enabled=True,
        group_keys=tuple(group_keys),
    )
    monkeypatch.setattr(
        agent_execution, "get_agent_definition",
        lambda key: weekly if key == weekly.key else original(key),
    )
    return weekly


def _make_group_membership_noncurrent(context, membership, authority_state):
    if authority_state == "future":
        context.conn.execute(
            "UPDATE operating_group_memberships SET starts_on = ? WHERE id = ?",
            ("2026-08-11", membership.id),
        )
        context.conn.commit()
        return
    operating_groups.end_member(
        context.conn, membership.id, context.admin.id,
        ends_on="2026-08-10", now="2026-08-10T04:00:00+00:00",
    )


def test_weekly_farmer_workflow_creates_one_run_per_eligible_allocation(workflow_context):
    version = publish_weekly_farmer_workflow(
        workflow_context.conn, owner_id=workflow_context.admin.id,
    )

    runs = create_workflow_runs(
        workflow_context.conn, version.id, due_at="2026-08-10T04:00:00+00:00",
        now="2026-08-10T04:00:00+00:00",
    )

    assert [(run.profile_id, run.allocation_id) for run in runs] == sorted([
        (workflow_context.profile["id"], workflow_context.first.id),
        (workflow_context.profile["id"], workflow_context.second.id),
    ])
    assert all(run.context_token for run in runs)
    steps = workflow_context.conn.execute(
        "SELECT kind, due_at, status FROM communication_workflow_run_steps ORDER BY workflow_run_id, sequence_number",
    ).fetchall()
    assert len(steps) == 6
    assert [step["kind"] for step in steps].count("reminder") == 4
    assert [step["kind"] for step in steps].count("escalation") == 2
    assert {step["status"] for step in steps} == {"pending"}
    assert create_workflow_runs(
        workflow_context.conn, version.id, due_at="2026-08-10T04:00:00+00:00",
        now="2026-08-10T04:00:00+00:00",
    ) == ()


def test_group_agent_deduplicates_people_freezes_reasons_and_links_existing_workflow(
    workflow_context, monkeypatch,
):
    weekly = _group_weekly_agent(monkeypatch, ("meerut", "pilot-farmers"))
    memberships = []
    for key, group_type, district in (
        ("meerut", "district", "up:meerut"),
        ("pilot-farmers", "farmer_cohort", None),
    ):
        group = operating_groups.create_group(
            workflow_context.conn, portal_id="workflow-portal", group_key=key,
            name=key.replace("-", " ").title(), group_type=group_type,
            district_context_key=district,
            created_by_person_id=workflow_context.admin.id,
            now="2026-08-10T04:00:00+00:00",
        )
        memberships.append(operating_groups.add_member(
            workflow_context.conn, group.id, workflow_context.farmer.id,
            "farmer", "manual", workflow_context.admin.id,
            starts_on="2026-08-10", now="2026-08-10T04:00:00+00:00",
        ))
    version = publish_weekly_farmer_workflow(
        workflow_context.conn, owner_id=workflow_context.admin.id,
    )

    first = agent_execution.execute_weekly_reflection_agent(
        workflow_context.conn, portal_id="workflow-portal",
        workflow_version_id=version.id,
        scheduled_for="2026-08-10T04:00:00+00:00",
        now="2026-08-10T04:00:00+00:00",
    )
    replay = agent_execution.execute_weekly_reflection_agent(
        workflow_context.conn, portal_id="workflow-portal",
        workflow_version_id=version.id,
        scheduled_for="2026-08-10T04:00:00+00:00",
        now="2026-08-10T04:00:00+00:00",
    )

    assert first.status == "handed_off"
    assert first.run is not None and replay.run is not None
    assert first.run.id == replay.run.id
    assert len(first.recipients) == 1
    assert first.recipients[0].person_id == workflow_context.farmer.id
    assert first.recipients[0].group_reasons == ("meerut", "pilot-farmers")
    assert len(first.workflow_run_ids) == len(replay.workflow_run_ids) == 2
    assert len(first.created_workflow_runs) == 2
    assert replay.created_workflow_runs == ()
    assert workflow_context.conn.execute(
        "SELECT COUNT(*) AS total FROM operating_agent_runs",
    ).fetchone()["total"] == 1
    assert workflow_context.conn.execute(
        "SELECT COUNT(*) AS total FROM operating_agent_run_recipients",
    ).fetchone()["total"] == 1
    assert all(
        agent_execution.agent_workflow_send_allowed(workflow_context.conn, run_id)
        for run_id in first.workflow_run_ids
    )
    monkeypatch.setattr(
        agent_execution, "get_agent_definition",
        lambda _key: replace(weekly, enabled=False),
    )
    assert not any(
        agent_execution.agent_workflow_send_allowed(workflow_context.conn, run_id)
        for run_id in first.workflow_run_ids
    )
    monkeypatch.setattr(
        agent_execution, "get_agent_definition", lambda _key: weekly,
    )

    operating_groups.end_member(
        workflow_context.conn, memberships[0].id, workflow_context.admin.id,
        ends_on="2026-08-10", now="2026-08-10T05:00:00+00:00",
    )
    assert all(
        agent_execution.agent_workflow_send_allowed(workflow_context.conn, run_id)
        for run_id in first.workflow_run_ids
    )
    operating_groups.end_member(
        workflow_context.conn, memberships[1].id, workflow_context.admin.id,
        ends_on="2026-08-10", now="2026-08-10T05:00:00+00:00",
    )
    assert not any(
        agent_execution.agent_workflow_send_allowed(workflow_context.conn, run_id)
        for run_id in first.workflow_run_ids
    )
    provider = FakeLoopMessageProvider()
    dispatches = dispatch_due_workflows(
        workflow_context.conn, provider, "2026-08-10T05:00:00+00:00",
    )
    assert len(dispatches) == 2
    assert {item.status for item in dispatches} == {"suppressed"}
    assert {item.reason for item in dispatches} == {"group_membership_inactive"}
    assert provider.sent == []


def test_disabled_weekly_agent_creates_no_run_or_workflow(workflow_context):
    version = publish_weekly_farmer_workflow(
        workflow_context.conn, owner_id=workflow_context.admin.id,
    )

    result = agent_execution.execute_weekly_reflection_agent(
        workflow_context.conn, portal_id="workflow-portal",
        workflow_version_id=version.id,
        scheduled_for="2026-08-10T04:00:00+00:00",
        now="2026-08-10T04:00:00+00:00",
    )

    assert result == agent_execution.AgentExecution("disabled", None, (), (), ())
    assert workflow_context.conn.execute(
        "SELECT COUNT(*) AS total FROM operating_agent_runs",
    ).fetchone()["total"] == 0
    assert workflow_context.conn.execute(
        "SELECT COUNT(*) AS total FROM communication_workflow_runs",
    ).fetchone()["total"] == 0
    assert schedule_due_weekly_workflows(
        workflow_context.conn, "2026-08-10T04:00:00+00:00",
    ) == ()


def test_group_revocation_between_plan_and_handoff_suppresses_person(
    workflow_context, monkeypatch,
):
    _group_weekly_agent(monkeypatch, ("pilot-farmers",))
    group = operating_groups.create_group(
        workflow_context.conn, portal_id="workflow-portal", group_key="pilot-farmers",
        name="Pilot farmers", group_type="farmer_cohort",
        created_by_person_id=workflow_context.admin.id,
        now="2026-08-10T04:00:00+00:00",
    )
    membership = operating_groups.add_member(
        workflow_context.conn, group.id, workflow_context.farmer.id,
        "farmer", "manual", workflow_context.admin.id,
        starts_on="2026-08-10", now="2026-08-10T04:00:00+00:00",
    )
    version = publish_weekly_farmer_workflow(
        workflow_context.conn, owner_id=workflow_context.admin.id,
    )
    planned = agent_execution.plan_agent_run(
        workflow_context.conn, agent_key="weekly-farm-reflection",
        portal_id="workflow-portal", scheduled_for="2026-08-10T00:00:00+00:00",
        now="2026-08-10T04:00:00+00:00",
    )
    operating_groups.end_member(
        workflow_context.conn, membership.id, workflow_context.admin.id,
        ends_on="2026-08-10", now="2026-08-10T05:00:00+00:00",
    )

    result = agent_execution.execute_weekly_reflection_agent(
        workflow_context.conn, portal_id="workflow-portal",
        workflow_version_id=version.id,
        scheduled_for="2026-08-10T04:00:00+00:00",
        now="2026-08-10T05:00:00+00:00",
    )

    assert result.run is not None and result.run.id == planned.id
    assert result.status == "suppressed"
    assert result.recipients[0].suppression_reason == "group_membership_inactive"
    assert result.workflow_run_ids == ()


@pytest.mark.parametrize("authority_state", ("future", "ended"))
def test_noncurrent_membership_is_rechecked_before_group_workflow_dispatch(
    workflow_context, monkeypatch, authority_state,
):
    _group_weekly_agent(monkeypatch, ("pilot-farmers",))
    group = operating_groups.create_group(
        workflow_context.conn, portal_id="workflow-portal", group_key="pilot-farmers",
        name="Pilot farmers", group_type="farmer_cohort",
        created_by_person_id=workflow_context.admin.id,
        now="2026-08-10T04:00:00+00:00",
    )
    membership = operating_groups.add_member(
        workflow_context.conn, group.id, workflow_context.farmer.id,
        "farmer", "manual", workflow_context.admin.id,
        starts_on="2026-08-10", now="2026-08-10T04:00:00+00:00",
    )
    version = publish_weekly_farmer_workflow(
        workflow_context.conn, owner_id=workflow_context.admin.id,
    )
    execution = agent_execution.execute_weekly_reflection_agent(
        workflow_context.conn, portal_id="workflow-portal", workflow_version_id=version.id,
        scheduled_for="2026-08-10T04:00:00+00:00", now="2026-08-10T04:00:00+00:00",
    )
    _make_group_membership_noncurrent(workflow_context, membership, authority_state)
    checked_at = []
    original = outbox_module.agent_workflow_send_allowed

    def record_gate(conn, workflow_run_id, *, now=None):
        checked_at.append(now)
        return original(conn, workflow_run_id, now=now)

    monkeypatch.setattr(outbox_module, "agent_workflow_send_allowed", record_gate)
    provider = FakeLoopMessageProvider()
    dispatches = dispatch_due_workflows(
        workflow_context.conn, provider, "2026-08-10T04:00:00+00:00",
        clock=lambda: datetime(2026, 8, 10, 4, tzinfo=timezone.utc),
    )

    assert {item.status for item in dispatches} == {"suppressed"}
    assert len(checked_at) == len(execution.workflow_run_ids)
    assert all(item == datetime(2026, 8, 10, 4, tzinfo=timezone.utc) for item in checked_at)
    assert provider.sent == []


@pytest.mark.parametrize("authority_state", ("future", "ended"))
def test_noncurrent_membership_is_rechecked_immediately_before_final_send_reservation(
    workflow_context, monkeypatch, authority_state,
):
    _group_weekly_agent(monkeypatch, ("pilot-farmers",))
    group = operating_groups.create_group(
        workflow_context.conn, portal_id="workflow-portal", group_key="pilot-farmers",
        name="Pilot farmers", group_type="farmer_cohort",
        created_by_person_id=workflow_context.admin.id,
        now="2026-08-10T04:00:00+00:00",
    )
    membership = operating_groups.add_member(
        workflow_context.conn, group.id, workflow_context.farmer.id,
        "farmer", "manual", workflow_context.admin.id,
        starts_on="2026-08-10", now="2026-08-10T04:00:00+00:00",
    )
    version = publish_weekly_farmer_workflow(
        workflow_context.conn, owner_id=workflow_context.admin.id,
    )
    execution = agent_execution.execute_weekly_reflection_agent(
        workflow_context.conn, portal_id="workflow-portal", workflow_version_id=version.id,
        scheduled_for="2026-08-10T04:00:00+00:00", now="2026-08-10T04:00:00+00:00",
    )
    checked_at = []
    original = outbox_module.agent_workflow_send_allowed

    def gate_then_make_membership_future(conn, workflow_run_id, *, now=None):
        allowed = original(conn, workflow_run_id, now=now)
        checked_at.append(now)
        if len(checked_at) == 1:
            _make_group_membership_noncurrent(workflow_context, membership, authority_state)
        return allowed

    monkeypatch.setattr(
        outbox_module, "agent_workflow_send_allowed", gate_then_make_membership_future,
    )
    provider = FakeLoopMessageProvider()
    dispatches = dispatch_due_workflows(
        workflow_context.conn, provider, "2026-08-10T04:00:00+00:00",
        clock=lambda: datetime(2026, 8, 10, 4, tzinfo=timezone.utc),
    )

    assert {item.status for item in dispatches} == {"suppressed"}
    # The first linked workflow reaches both gates; once that second gate
    # suppresses it, the other workflow is rejected at its own first gate.
    assert len(checked_at) == len(execution.workflow_run_ids) + 1
    assert all(item == datetime(2026, 8, 10, 4, tzinfo=timezone.utc) for item in checked_at)
    assert provider.sent == []


def test_weekly_scheduler_is_safe_on_every_worker_tick(workflow_context, monkeypatch):
    _group_weekly_agent(monkeypatch, ("pilot-farmers",))
    group = operating_groups.create_group(
        workflow_context.conn, portal_id="workflow-portal", group_key="pilot-farmers",
        name="Pilot farmers", group_type="farmer_cohort",
        created_by_person_id=workflow_context.admin.id,
        now="2026-08-10T04:00:00+00:00",
    )
    operating_groups.add_member(
        workflow_context.conn, group.id, workflow_context.farmer.id,
        "farmer", "manual", workflow_context.admin.id,
        starts_on="2026-08-10", now="2026-08-10T04:00:00+00:00",
    )
    publish_weekly_farmer_workflow(
        workflow_context.conn, owner_id=workflow_context.admin.id,
    )
    due = "2026-08-10T04:00:00+00:00"

    first = schedule_due_weekly_workflows(workflow_context.conn, due)
    second = schedule_due_weekly_workflows(workflow_context.conn, due)

    assert len(first) == 2
    assert second == ()
    assert workflow_context.conn.execute(
        "SELECT COUNT(*) AS count FROM communication_workflow_runs",
    ).fetchone()["count"] == 2
    assert workflow_context.conn.execute(
        "SELECT COUNT(*) AS count FROM operating_agent_runs",
    ).fetchone()["count"] == 1


def test_group_agent_retries_same_week_after_quiet_hours(workflow_context, monkeypatch):
    _group_weekly_agent(monkeypatch, ("pilot-farmers",))
    group = operating_groups.create_group(
        workflow_context.conn, portal_id="workflow-portal", group_key="pilot-farmers",
        name="Pilot farmers", group_type="farmer_cohort",
        created_by_person_id=workflow_context.admin.id,
        now="2026-08-10T00:00:00+00:00",
    )
    operating_groups.add_member(
        workflow_context.conn, group.id, workflow_context.farmer.id,
        "farmer", "manual", workflow_context.admin.id,
        starts_on="2026-08-10", now="2026-08-10T00:00:00+00:00",
    )
    publish_weekly_farmer_workflow(
        workflow_context.conn, owner_id=workflow_context.admin.id,
    )

    quiet_tick = schedule_due_weekly_workflows(
        workflow_context.conn, "2026-08-10T00:00:00+00:00",
    )
    allowed_tick = schedule_due_weekly_workflows(
        workflow_context.conn, "2026-08-10T04:00:00+00:00",
    )

    assert quiet_tick == ()
    assert len(allowed_tick) == 2
    run = workflow_context.conn.execute(
        "SELECT scheduled_for, status FROM operating_agent_runs",
    ).fetchone()
    assert run["scheduled_for"] == "2026-08-10T00:00:00+00:00"
    assert run["status"] == "handed_off"
    assert workflow_context.conn.execute(
        "SELECT COUNT(*) AS count FROM operating_agent_runs",
    ).fetchone()["count"] == 1


def test_due_reminders_use_the_same_exactly_once_outbox(workflow_context):
    version = publish_weekly_farmer_workflow(
        workflow_context.conn, owner_id=workflow_context.admin.id,
    )
    runs = create_workflow_runs(
        workflow_context.conn, version.id,
        due_at="2026-08-10T04:00:00+00:00", now="2026-08-10T04:00:00+00:00",
    )
    provider = FakeLoopMessageProvider()
    initial = dispatch_due_workflows(
        workflow_context.conn, provider, "2026-08-10T04:00:00+00:00",
        clock=lambda: datetime(2026, 8, 10, 4, tzinfo=timezone.utc),
    )

    reminders = process_due_workflow_steps(
        workflow_context.conn, provider, "2026-08-11T04:00:00+00:00",
        clock=lambda: datetime(2026, 8, 11, 4, tzinfo=timezone.utc),
    )
    duplicate = process_due_workflow_steps(
        workflow_context.conn, provider, "2026-08-11T04:00:00+00:00",
        clock=lambda: datetime(2026, 8, 11, 4, tzinfo=timezone.utc),
    )

    assert len(runs) == len(initial) == 2
    assert len(reminders) == 2
    assert {step.status for step in reminders} == {"dispatched"}
    assert duplicate == ()
    assert len(provider.sent) == 4
    assert workflow_context.conn.execute(
        "SELECT COUNT(*) AS count FROM communication_outbox WHERE status = 'dispatched'",
    ).fetchone()["count"] == 4


def test_correlated_response_cancels_unsent_reminders_and_escalation(workflow_context):
    version = publish_weekly_farmer_workflow(
        workflow_context.conn, owner_id=workflow_context.admin.id,
    )
    create_workflow_runs(
        workflow_context.conn, version.id,
        due_at="2026-08-10T04:00:00+00:00", now="2026-08-10T04:00:00+00:00",
    )
    provider = FakeLoopMessageProvider()
    dispatch_due_workflows(
        workflow_context.conn, provider, "2026-08-10T04:00:00+00:00",
        clock=lambda: datetime(2026, 8, 10, 4, tzinfo=timezone.utc),
    )
    process_due_workflow_steps(
        workflow_context.conn, provider, "2026-08-11T04:00:00+00:00",
        clock=lambda: datetime(2026, 8, 11, 4, tzinfo=timezone.utc),
    )
    reminder = workflow_context.conn.execute(
        """SELECT interaction_run_id FROM communication_workflow_run_steps
           WHERE kind = 'reminder' AND status = 'dispatched'
           ORDER BY workflow_run_id, sequence_number LIMIT 1""",
    ).fetchone()

    assert complete_workflow_response(workflow_context.conn, reminder["interaction_run_id"])
    workflow_run = workflow_context.conn.execute(
        """SELECT workflow_run_id FROM communication_workflow_run_steps
           WHERE interaction_run_id = ?""",
        (reminder["interaction_run_id"],),
    ).fetchone()
    statuses = workflow_context.conn.execute(
        """SELECT kind, status FROM communication_workflow_run_steps
           WHERE workflow_run_id = ? ORDER BY sequence_number""",
        (workflow_run["workflow_run_id"],),
    ).fetchall()

    assert [tuple(row) for row in statuses] == [
        ("reminder", "dispatched"),
        ("reminder", "cancelled"),
        ("escalation", "cancelled"),
    ]
    assert workflow_context.conn.execute(
        "SELECT status FROM communication_interaction_runs WHERE id = ?",
        (reminder["interaction_run_id"],),
    ).fetchone()["status"] == "responded"


def test_unanswered_run_opens_internal_escalation_at_deadline(workflow_context):
    version = publish_weekly_farmer_workflow(
        workflow_context.conn, owner_id=workflow_context.admin.id,
    )
    create_workflow_runs(
        workflow_context.conn, version.id,
        due_at="2026-08-10T04:00:00+00:00", now="2026-08-10T04:00:00+00:00",
    )
    provider = FakeLoopMessageProvider()
    dispatch_due_workflows(
        workflow_context.conn, provider, "2026-08-10T04:00:00+00:00",
        clock=lambda: datetime(2026, 8, 10, 4, tzinfo=timezone.utc),
    )

    results = process_due_workflow_steps(
        workflow_context.conn, provider, "2026-08-13T04:00:00+00:00",
        clock=lambda: datetime(2026, 8, 13, 4, tzinfo=timezone.utc),
    )

    assert sum(step.kind == "escalation" and step.status == "open" for step in results) == 2
    assert workflow_context.conn.execute(
        "SELECT COUNT(*) AS count FROM communication_workflow_run_steps WHERE status = 'open'",
    ).fetchone()["count"] == 2
    assert len(provider.sent) == 2


def test_workflow_skips_revoked_or_out_of_quiet_hours_targets(workflow_context):
    version = publish_workflow_version(workflow_context.conn, _draft(workflow_context).id)
    workflow_context.conn.execute(
        "UPDATE communication_scoped_consents SET status = 'revoked', revoked_at = ? WHERE profile_id = ? AND scope_id = ?",
        ("2026-08-09T12:00:00+00:00", workflow_context.profile["id"], workflow_context.first.id),
    )

    quiet_targets = eligible_workflow_targets(
        workflow_context.conn, version.id, due_at="2026-08-10T18:00:00+00:00",
    )
    allowed_targets = eligible_workflow_targets(
        workflow_context.conn, version.id, due_at="2026-08-10T04:00:00+00:00",
    )

    assert quiet_targets == ()
    assert [(target.profile_id, target.allocation_id) for target in allowed_targets] == [
        (workflow_context.profile["id"], workflow_context.second.id),
    ]


def test_workflow_rejects_generic_audience_keys_and_keeps_published_capture_immutable(workflow_context):
    with pytest.raises(ValueError, match="unknown workflow audience keys"):
        _draft(workflow_context, audience={"portal_id": "workflow-portal", "sql": "SELECT *"})

    version = publish_workflow_version(workflow_context.conn, _draft(workflow_context).id)
    with pytest.raises(Exception, match="immutable"):
        workflow_context.conn.execute(
            "UPDATE communication_workflow_versions SET template_id = ? WHERE id = ?",
            ("replacement-template", version.id),
        )
    workflow_context.conn.rollback()
    with pytest.raises(Exception, match="lifecycle"):
        workflow_context.conn.execute(
            "UPDATE communication_workflow_versions SET published_at = ? WHERE id = ?",
            ("2026-08-11T00:00:00+00:00", version.id),
        )
    workflow_context.conn.rollback()


def test_workflow_frequency_cap_is_rechecked_as_weekly_runs_are_created(workflow_context):
    version = publish_workflow_version(
        workflow_context.conn, _draft(workflow_context, frequency_cap=1).id,
    )

    runs = create_workflow_runs(
        workflow_context.conn, version.id, due_at="2026-08-10T04:00:00+00:00",
    )

    assert len(runs) == 1


def test_workflow_run_conflict_rolls_back_its_interaction_and_retry_creates_one(workflow_context):
    version = publish_workflow_version(
        workflow_context.conn, _draft(workflow_context, frequency_cap=1).id,
    )
    before = workflow_context.conn.execute(
        "SELECT COUNT(*) AS count FROM communication_interaction_runs",
    ).fetchone()["count"]
    workflow_context.conn.execute(
        """CREATE TRIGGER workflow_run_conflict_for_test
           BEFORE INSERT ON communication_workflow_runs
           BEGIN
               SELECT RAISE(ABORT, 'UNIQUE constraint failed: communication_workflow_runs.profile_id');
           END""",
    )
    workflow_context.conn.commit()

    with pytest.raises(sqlite3.IntegrityError, match="communication_workflow_runs.profile_id"):
        create_workflow_runs(
            workflow_context.conn, version.id, due_at="2026-08-10T04:00:00+00:00",
            now="2026-08-10T04:00:00+00:00",
        )
    assert workflow_context.conn.execute(
        "SELECT COUNT(*) AS count FROM communication_interaction_runs",
    ).fetchone()["count"] == before
    assert workflow_context.conn.execute(
        "SELECT COUNT(*) AS count FROM communication_workflow_runs",
    ).fetchone()["count"] == 0

    workflow_context.conn.execute("DROP TRIGGER workflow_run_conflict_for_test")
    workflow_context.conn.commit()
    runs = create_workflow_runs(
        workflow_context.conn, version.id, due_at="2026-08-10T04:00:00+00:00",
        now="2026-08-10T04:00:00+00:00",
    )

    assert len(runs) == 1
    assert workflow_context.conn.execute(
        "SELECT COUNT(*) AS count FROM communication_workflow_runs",
    ).fetchone()["count"] == 1


def test_interaction_creation_integrity_error_is_not_treated_as_a_workflow_race(workflow_context):
    version = publish_workflow_version(
        workflow_context.conn, _draft(workflow_context, frequency_cap=1).id,
    )
    workflow_context.conn.execute(
        """CREATE TRIGGER interaction_creation_failure_for_test
           BEFORE INSERT ON communication_interaction_runs
           BEGIN
               SELECT RAISE(ABORT, 'forced interaction capture failure');
           END""",
    )
    workflow_context.conn.commit()

    with pytest.raises(sqlite3.IntegrityError, match="forced interaction capture failure"):
        create_workflow_runs(
            workflow_context.conn, version.id, due_at="2026-08-10T04:00:00+00:00",
            now="2026-08-10T04:00:00+00:00",
        )

    assert workflow_context.conn.execute(
        "SELECT COUNT(*) AS count FROM communication_interaction_runs",
    ).fetchone()["count"] == 0
    assert workflow_context.conn.execute(
        "SELECT COUNT(*) AS count FROM communication_workflow_runs",
    ).fetchone()["count"] == 0


def test_workflow_run_uses_supplied_now_for_interaction_and_workflow_timestamps(workflow_context):
    version = publish_workflow_version(
        workflow_context.conn, _draft(workflow_context, frequency_cap=1).id,
    )
    now = "2026-08-11T05:30:00+00:00"
    runs = create_workflow_runs(
        workflow_context.conn, version.id, due_at="2026-08-10T04:00:00+00:00", now=now,
    )
    workflow_run = workflow_context.conn.execute(
        "SELECT * FROM communication_workflow_runs WHERE id = ?", (runs[0].id,),
    ).fetchone()
    interaction = workflow_context.conn.execute(
        "SELECT * FROM communication_interaction_runs WHERE id = ?", (runs[0].interaction_run_id,),
    ).fetchone()

    assert workflow_run["created_at"] == now
    assert interaction["created_at"] == now
    assert interaction["expires_at"] == "2026-08-14T05:30:00+00:00"


def test_postgres_workflow_relations_are_private_and_translate(workflow_context):
    sql = MIGRATION.read_text(encoding="utf-8")
    for table in ("agro_communication_workflows", "agro_communication_workflow_versions", "agro_communication_workflow_runs"):
        assert "CREATE TABLE IF NOT EXISTS " + table in sql
        assert "REVOKE ALL ON TABLE " + table + " FROM PUBLIC" in sql
    assert "(profile_id, allocation_id, workflow_version_id, weekly_window)" in sql
    assert translate_sqlite_sql(
        "SELECT * FROM communication_workflow_versions WHERE id = ?"
    ) == "SELECT * FROM agro_communication_workflow_versions WHERE id = %s"
    followups = FOLLOWUP_MIGRATION.read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS agro_communication_workflow_run_steps" in followups
    assert "REVOKE ALL ON TABLE agro_communication_workflow_run_steps FROM PUBLIC" in followups
    assert translate_sqlite_sql(
        "SELECT * FROM communication_workflow_run_steps WHERE id = ?"
    ) == "SELECT * FROM agro_communication_workflow_run_steps WHERE id = %s"
