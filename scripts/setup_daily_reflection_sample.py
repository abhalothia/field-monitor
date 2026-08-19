#!/usr/bin/env python3
"""Provision the local two-admin pilot roster and a safe reflection sample.

The real admin phone is accepted only through ``FFL_ADMIN_PHONE_E164`` and is
never printed.  The second admin position remains empty until another approved
person and phone are supplied.  Sample farmer transport uses a reserved 555
number and the sample workflow is paused before this command exits.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import io
import os
from pathlib import Path
import sys
import uuid
import wave


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ffl.communications import persistence
from ffl.communications.interactions import mark_interaction_responded
from ffl.communications.reflections import (
    capture_reflection_candidate,
    publish_daily_reflection_workflow,
    review_reflection,
    schedule_due_daily_reflections,
)
from ffl.config import FFL_DATABASE_PATH
from ffl.persistence import repository
from ffl.persistence.database import open_connection
from ffl.persistence.schema import create_schema
from ffl.portal import invite_phone_identity, normalise_phone_e164
from ffl.seed import seed_pilot
from ffl.services.evidence import retain_evidence


def _stable(kind: str, value: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "field-monitor-sample:" + kind + ":" + value))


def _person(conn, name: str, role: str):
    row = conn.execute("SELECT * FROM people WHERE name = ?", (name,)).fetchone()
    return repository._person(row) if row is not None else repository.create_person(conn, name, role)


def _wave_bytes(seed: int) -> bytes:
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        frame = (seed % 40 + 20).to_bytes(2, "little", signed=True)
        audio.writeframes(frame * 800)
    return output.getvalue()


def _sample_media(conn, *, reflection_id: str, run, endpoint_id: str, allocation_id: str, day: str, admin_id: str) -> None:
    samples = (
        (
            "image/svg+xml",
            (
                "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 640 420'>"
                "<defs><linearGradient id='g' x2='1' y2='1'><stop stop-color='#d9e7ba'/>"
                "<stop offset='1' stop-color='#537b42'/></linearGradient></defs>"
                "<rect width='640' height='420' fill='url(#g)'/><path d='M0 290 Q160 210 320 286 T640 260 V420 H0Z' fill='#315b3d'/>"
                "<path d='M0 330 Q170 260 350 330 T640 305' fill='none' stroke='#e6d28d' stroke-width='18'/>"
                "<text x='28' y='52' font-family='sans-serif' font-size='24' fill='#173b2c'>Sample crop update · " + day + "</text>"
                "<text x='28' y='390' font-family='sans-serif' font-size='17' fill='#fff'>Synthetic pilot evidence</text></svg>"
            ).encode("utf-8"),
        ),
        ("audio/wav", _wave_bytes(int(day[-2:]))),
    )
    for index, (media_type, content) in enumerate(samples):
        event_id = _stable("event", day + ":" + str(index))
        candidate_id = _stable("candidate", day + ":" + str(index))
        attachment_id = _stable("attachment", day + ":" + str(index))
        if conn.execute("SELECT 1 FROM communication_events WHERE id = ?", (event_id,)).fetchone() is None:
            received_at = day + "T14:00:00+00:00"
            conn.execute(
                """INSERT INTO communication_events
                   (id, provider, provider_event_id, provider_message_id, event_type,
                    contact_fingerprint, endpoint_id, envelope_json, status, received_at)
                   VALUES (?, 'loopmessage', ?, ?, 'message.received', ?, ?, '{}', 'processed', ?)""",
                (event_id, event_id, event_id, hashlib.sha256(event_id.encode()).hexdigest(), endpoint_id, received_at),
            )
            conn.execute(
                """INSERT INTO communication_candidates
                   (id, event_id, prompt_id, allocation_id, work_item_id, endpoint_id, kind,
                    status, draft_json, created_at)
                   VALUES (?, ?, NULL, ?, NULL, ?, 'signal', 'review', '{}', ?)""",
                (candidate_id, event_id, allocation_id, endpoint_id, received_at),
            )
            conn.execute(
                """INSERT INTO communication_attachments
                   (id, event_id, source_reference, media_type, status, attempts,
                    last_attempt_at, last_error, created_at)
                   VALUES (?, ?, ?, ?, 'retained', 1, ?, NULL, ?)""",
                (attachment_id, event_id, hashlib.sha256(content).hexdigest(), media_type, received_at, received_at),
            )
            artifact = retain_evidence(
                conn, content, media_type, original_filename="sample-" + day,
                created_by_person_id=admin_id,
            )
            conn.execute(
                "INSERT INTO communication_evidence_links VALUES (?, ?, ?)",
                (attachment_id, artifact.id, received_at),
            )
            conn.commit()
        capture_reflection_candidate(
            conn, interaction_run_id=run.interaction_run_id,
            event_id=event_id, candidate_id=candidate_id,
        )


def main() -> int:
    raw_phone = os.environ.get("FFL_ADMIN_PHONE_E164")
    if not raw_phone:
        print("FFL_ADMIN_PHONE_E164 is required", file=sys.stderr)
        return 2
    admin_phone = normalise_phone_e164(raw_phone)
    # The sample workflow is paused before exit and can never be dispatched,
    # but immutable interaction captures still require a deterministic local
    # token digest. A real deployment must configure its own secret.
    os.environ.setdefault(
        "FFL_COMMUNICATION_CONTEXT_TOKEN_KEY",
        "local-sample-only-context-key-32-bytes-minimum",
    )
    database_path = os.environ.get("FFL_DATABASE_PATH", FFL_DATABASE_PATH)
    conn = open_connection(database_path)
    try:
        create_schema(conn)
        persistence.create_communications_schema(conn)
        seeded = seed_pilot(conn)
        admin = _person(conn, "Daksh Bhatia", "farm_manager")
        farmer = _person(conn, "Sample Farmer", "grower")
        portal_id = _stable("portal", "field-monitor-pilot")
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """INSERT OR IGNORE INTO customer_portals
               (id, slug, display_name, hostname, status, created_at)
               VALUES (?, 'field-monitor-pilot', 'Field Monitor Pilot',
                       'pilot.agroceo.com', 'active', ?)""",
            (portal_id, now),
        )
        admin_membership_id = _stable("membership", "daksh-admin")
        conn.execute(
            """INSERT OR IGNORE INTO portal_memberships
               (id, portal_id, person_id, identity_id, portal_role, membership_status,
                invited_at, activated_at, created_at)
               VALUES (?, ?, ?, NULL, 'admin', 'identity_pending', NULL, NULL, ?)""",
            (admin_membership_id, portal_id, admin.id, now),
        )
        conn.commit()
        identity = conn.execute(
            "SELECT identity_status, phone_e164 FROM portal_identities WHERE person_id = ?",
            (admin.id,),
        ).fetchone()
        if identity is None or identity["identity_status"] != "active":
            invite_phone_identity(
                conn, portal_id=portal_id, person_id=admin.id, phone_e164=admin_phone,
            )
        elif identity["phone_e164"] != admin_phone:
            raise ValueError("the active admin identity belongs to a different phone")

        farmer_identity = _stable("identity", "sample-farmer")
        farmer_membership = _stable("membership", "sample-farmer")
        conn.execute(
            """INSERT OR IGNORE INTO portal_identities
               (id, person_id, phone_e164, auth_subject, identity_status, invited_at,
                verified_at, last_authenticated_at, created_at)
               VALUES (?, ?, '+15550100101', 'sample:farmer', 'active', ?, ?, NULL, ?)""",
            (farmer_identity, farmer.id, now, now, now),
        )
        conn.execute(
            """INSERT OR IGNORE INTO portal_memberships
               (id, portal_id, person_id, identity_id, portal_role, membership_status,
                invited_at, activated_at, created_at)
               VALUES (?, ?, ?, ?, 'farmer', 'active', ?, ?, ?)""",
            (farmer_membership, portal_id, farmer.id, farmer_identity, now, now, now),
        )
        conn.commit()

        allocation = repository.get_crop_allocation(conn, seeded["allocation_id"])
        assert allocation is not None
        farm_row = conn.execute(
            "SELECT * FROM farms WHERE operating_unit_id = ? AND name = 'Sunrise Rice Farm'",
            (allocation.operating_unit_id,),
        ).fetchone()
        farm = repository._farm(farm_row) if farm_row is not None else repository.create_farm(
            conn, allocation.operating_unit_id, "Sunrise Rice Farm", admin.id,
        )
        if conn.execute(
            "SELECT 1 FROM farm_fields WHERE farm_id = ? AND operational_block_id = ? AND status = 'active'",
            (farm.id, allocation.operational_block_id),
        ).fetchone() is None:
            repository.assign_field_to_farm(
                conn, farm.id, allocation.operational_block_id,
                datetime.now(timezone.utc).date().isoformat(), admin.id,
            )
        sample_start = (datetime.now(timezone.utc).date() - timedelta(days=2)).isoformat()
        relationship_row = conn.execute(
            """SELECT 1 FROM person_operating_relationships
               WHERE person_id = ? AND crop_allocation_id = ? AND status = 'active'""",
            (farmer.id, allocation.id),
        ).fetchone()
        if relationship_row is None:
            repository.create_person_operating_relationship(
                conn, farmer.id, "crop_allocation", allocation.id, "grower",
                sample_start, reviewed_by_person_id=admin.id,
            )
        else:
            conn.execute(
                """UPDATE person_operating_relationships SET starts_on = ?
                   WHERE person_id = ? AND crop_allocation_id = ? AND status = 'active'
                     AND starts_on > ?""",
                (sample_start, farmer.id, allocation.id, sample_start),
            )
            conn.commit()
        profile = persistence.create_communication_profile(
            conn, portal_id, farmer.id, "en-US", "America/New_York",
        )
        endpoint = persistence.verify_endpoint(
            conn, profile["id"], "loopmessage", "+15550100101",
            "synthetic local sample", admin.id,
        )
        persistence.set_scoped_consent(
            conn, profile["id"], endpoint["id"], "operational_campaign",
            "crop_allocation", allocation.id, True,
            "synthetic local sample; never a live consent", admin.id,
        )
        template = conn.execute(
            "SELECT * FROM communication_templates WHERE template_key = 'daily-reflection-sample' AND version = 1",
        ).fetchone()
        if template is None:
            template = persistence.create_template(
                conn, "daily-reflection-sample", 1, "en-US", "operational_campaign",
                "Send a crop photo and voice memo answering the three daily crop questions.",
                admin.id, provider_template_id="sample-only-never-send",
                provider_approval_state="approved",
            )
            persistence.publish_template(conn, template["id"], admin.id)
        workflow_row = conn.execute(
            """SELECT version.* FROM communication_workflows workflow
               JOIN communication_workflow_versions version ON version.workflow_id = workflow.id
               WHERE workflow.workflow_key LIKE 'daily-farm-reflection:%'
                 AND json_extract(version.audience_json, '$.portal_id') = ?
               ORDER BY version.version DESC LIMIT 1""",
            (portal_id,),
        ).fetchone()
        if workflow_row is None:
            workflow = publish_daily_reflection_workflow(
                conn, owner_id=admin.id, portal_id=portal_id,
                template_id=template["id"], local_time="09:00",
            )
            workflow_id = workflow.id
        else:
            workflow_id = workflow_row["id"]

        today = datetime.now(timezone.utc).date()
        summaries = (
            ("Tillering; irrigation checked", "on_track", "No help needed today", "Rice canopy is even and water depth looks normal."),
            ("Tillering continuing", "watch", "Check the north edge tomorrow", "Farmer reports a lighter patch on the north edge for follow-up."),
            ("New tillers visible", "on_track", "Confirm fertilizer timing", "New tillers are visible; the next input timing needs confirmation."),
        )
        created_count = 0
        for offset, answers in enumerate(summaries):
            day = today - timedelta(days=2 - offset)
            runs = schedule_due_daily_reflections(
                conn, datetime(day.year, day.month, day.day, 14, 0, tzinfo=timezone.utc),
            )
            run = next((item for item in runs if item.workflow_version_id == workflow_id), None)
            if run is None:
                row = conn.execute(
                    """SELECT run.* FROM communication_workflow_runs run
                       WHERE run.workflow_version_id = ? AND run.profile_id = ?
                         AND run.allocation_id = ? AND run.weekly_window = ?""",
                    (workflow_id, profile["id"], allocation.id, day.isoformat()),
                ).fetchone()
                if row is None:
                    continue
                run = type("Run", (), {
                    "id": row["id"], "interaction_run_id": row["interaction_run_id"],
                })()
            reflection = conn.execute(
                "SELECT id, status FROM communication_farm_reflections WHERE workflow_run_id = ?",
                (run.id,),
            ).fetchone()
            assert reflection is not None
            _sample_media(
                conn, reflection_id=reflection["id"], run=run, endpoint_id=endpoint["id"],
                allocation_id=allocation.id, day=day.isoformat(), admin_id=admin.id,
            )
            if reflection["status"] == "collecting":
                review_reflection(
                    conn, reflection["id"], reviewer_id=admin.id,
                    crop_stage=answers[0], condition=answers[1],
                    support_needed=answers[2], summary=answers[3],
                )
                try:
                    mark_interaction_responded(conn, run.interaction_run_id)
                except ValueError:
                    pass
                created_count += 1
        conn.execute(
            """UPDATE communication_workflow_versions SET status = 'paused'
               WHERE id = ? AND status = 'published'""",
            (workflow_id,),
        )
        conn.commit()
        approved_admins = int(conn.execute(
            """SELECT COUNT(*) AS count FROM portal_memberships
               WHERE portal_id = ? AND portal_role IN ('owner', 'admin')
                 AND membership_status != 'suspended'""",
            (portal_id,),
        ).fetchone()["count"])
        print(
            "Local pilot ready: " + str(approved_admins)
            + " of 2 admin positions approved; " + str(created_count)
            + " reviewed sample reflections; workflow paused."
        )
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
