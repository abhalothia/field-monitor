import json
import hashlib
import sqlite3
import uuid
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


COMMUNICATION_PURPOSES = frozenset({
    "work_prompt",
    "weekly_farmer_checkin",
    "field_evidence_request",
    "local_weather_observation",
    "problem_report",
    "callback_coordination",
    "safety_escalation",
    "operational_campaign",
})
COMMUNICATION_CHANNELS = frozenset({"whatsapp"})
COMMUNICATION_SCOPES = frozenset({
    "operating_unit", "land_parcel", "operational_block", "crop_allocation",
})
_SCOPE_RELATIONS = {
    "operating_unit": ("operating_units", "operating_unit_id"),
    "land_parcel": ("land_parcels", "land_parcel_id"),
    "operational_block": ("operational_blocks", "operational_block_id"),
    "crop_allocation": ("crop_allocations", "crop_allocation_id"),
}


def _identity() -> Tuple[str, str]:
    return str(uuid.uuid4()), datetime.now(timezone.utc).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _future_timestamp(value: Any) -> bool:
    """Accept only a timezone-aware expiry that is still in the future."""
    if not isinstance(value, str):
        return False
    try:
        instant = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    except ValueError:
        return False
    return instant.tzinfo is not None and instant.utcoffset() is not None and instant > datetime.now(timezone.utc)


def create_communications_schema(conn: sqlite3.Connection) -> None:
    _migrate_legacy_events(conn)
    _migrate_admin_query_reply_columns(conn)
    # An early local-preview trigger incorrectly made ``published_at`` part of
    # the immutable capture, which blocked the separately guarded
    # draft->published transition. Rebuild only that trigger; production
    # PostgreSQL already uses the reviewed lifecycle function.
    conn.execute("DROP TRIGGER IF EXISTS communication_workflow_versions_capture_immutable")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS communication_endpoints (
            id TEXT PRIMARY KEY,
            person_id TEXT NOT NULL REFERENCES people(id),
            provider TEXT NOT NULL,
            address TEXT NOT NULL,
            locale TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('active', 'disabled')),
            created_at TEXT NOT NULL,
            UNIQUE(provider, address)
        );
        CREATE TABLE IF NOT EXISTS communication_profiles (
            id TEXT PRIMARY KEY,
            portal_id TEXT NOT NULL REFERENCES customer_portals(id),
            person_id TEXT NOT NULL REFERENCES people(id),
            status TEXT NOT NULL CHECK (status IN ('active', 'revoked', 'disabled')),
            locale TEXT NOT NULL,
            time_zone TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE (portal_id, person_id)
        );
        CREATE TABLE IF NOT EXISTS communication_endpoint_verifications (
            id TEXT PRIMARY KEY,
            profile_id TEXT NOT NULL REFERENCES communication_profiles(id),
            endpoint_id TEXT NOT NULL REFERENCES communication_endpoints(id),
            verification_method TEXT NOT NULL,
            verified_by_person_id TEXT NOT NULL REFERENCES people(id),
            verified_at TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('active', 'revoked', 'disabled')),
            revoked_at TEXT,
            CHECK ((status = 'active' AND revoked_at IS NULL) OR status IN ('revoked', 'disabled'))
        );
        CREATE TABLE IF NOT EXISTS communication_endpoint_scopes (
            id TEXT PRIMARY KEY,
            profile_id TEXT NOT NULL REFERENCES communication_profiles(id),
            relationship_id TEXT NOT NULL REFERENCES person_operating_relationships(id),
            scope_type TEXT NOT NULL CHECK (scope_type IN (
                'operating_unit', 'land_parcel', 'operational_block', 'crop_allocation'
            )),
            scope_id TEXT NOT NULL,
            starts_on TEXT NOT NULL,
            ends_on TEXT,
            status TEXT NOT NULL CHECK (status IN ('active', 'revoked', 'disabled')),
            CHECK ((status = 'active' AND ends_on IS NULL) OR status IN ('revoked', 'disabled')),
            UNIQUE (profile_id, relationship_id, scope_type, scope_id)
        );
        CREATE TABLE IF NOT EXISTS communication_scoped_consents (
            id TEXT PRIMARY KEY,
            profile_id TEXT NOT NULL REFERENCES communication_profiles(id),
            endpoint_id TEXT NOT NULL REFERENCES communication_endpoints(id),
            purpose TEXT NOT NULL CHECK (purpose IN (
                'work_prompt', 'weekly_farmer_checkin', 'field_evidence_request',
                'local_weather_observation', 'problem_report', 'callback_coordination',
                'safety_escalation', 'operational_campaign'
            )),
            scope_type TEXT NOT NULL CHECK (scope_type IN (
                'operating_unit', 'land_parcel', 'operational_block', 'crop_allocation'
            )),
            scope_id TEXT NOT NULL,
            channel TEXT NOT NULL CHECK (channel IN ('whatsapp')),
            status TEXT NOT NULL CHECK (status IN ('active', 'revoked', 'disabled')),
            evidence TEXT NOT NULL,
            granted_at TEXT NOT NULL,
            revoked_at TEXT,
            CHECK ((status = 'active' AND revoked_at IS NULL)
                OR (status = 'revoked' AND revoked_at IS NOT NULL)
                OR status = 'disabled'),
            UNIQUE (endpoint_id, purpose, scope_type, scope_id, channel)
        );
        CREATE TABLE IF NOT EXISTS communication_scoped_consent_events (
            id TEXT PRIMARY KEY,
            consent_id TEXT NOT NULL REFERENCES communication_scoped_consents(id),
            profile_id TEXT NOT NULL REFERENCES communication_profiles(id),
            endpoint_id TEXT NOT NULL REFERENCES communication_endpoints(id),
            purpose TEXT NOT NULL CHECK (purpose IN (
                'work_prompt', 'weekly_farmer_checkin', 'field_evidence_request',
                'local_weather_observation', 'problem_report', 'callback_coordination',
                'safety_escalation', 'operational_campaign'
            )),
            scope_type TEXT NOT NULL CHECK (scope_type IN (
                'operating_unit', 'land_parcel', 'operational_block', 'crop_allocation'
            )),
            scope_id TEXT NOT NULL,
            channel TEXT NOT NULL CHECK (channel IN ('whatsapp')),
            status TEXT NOT NULL CHECK (status IN ('active', 'revoked')),
            evidence TEXT NOT NULL,
            actor_person_id TEXT NOT NULL REFERENCES people(id),
            created_at TEXT NOT NULL
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_communication_endpoint_verifications_active
            ON communication_endpoint_verifications(endpoint_id, profile_id)
            WHERE status = 'active';
        CREATE INDEX IF NOT EXISTS idx_communication_profiles_person
            ON communication_profiles(person_id);
        CREATE INDEX IF NOT EXISTS idx_communication_endpoint_verifications_profile
            ON communication_endpoint_verifications(profile_id);
        CREATE INDEX IF NOT EXISTS idx_communication_endpoint_verifications_endpoint
            ON communication_endpoint_verifications(endpoint_id);
        CREATE INDEX IF NOT EXISTS idx_communication_endpoint_verifications_verifier
            ON communication_endpoint_verifications(verified_by_person_id);
        CREATE INDEX IF NOT EXISTS idx_communication_endpoint_scopes_profile
            ON communication_endpoint_scopes(profile_id);
        CREATE INDEX IF NOT EXISTS idx_communication_endpoint_scopes_relationship
            ON communication_endpoint_scopes(relationship_id);
        CREATE INDEX IF NOT EXISTS idx_communication_scoped_consents_profile
            ON communication_scoped_consents(profile_id);
        CREATE INDEX IF NOT EXISTS idx_communication_scoped_consent_events_consent
            ON communication_scoped_consent_events(consent_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_communication_scoped_consent_events_profile
            ON communication_scoped_consent_events(profile_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_communication_scoped_consent_events_endpoint
            ON communication_scoped_consent_events(endpoint_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_communication_scoped_consent_events_actor
            ON communication_scoped_consent_events(actor_person_id, created_at);
        CREATE TRIGGER IF NOT EXISTS communication_scoped_consents_capture_immutable
        BEFORE UPDATE OF profile_id, endpoint_id, purpose, scope_type, scope_id,
                         channel, evidence, granted_at
        ON communication_scoped_consents
        BEGIN
            SELECT RAISE(ABORT, 'communication scoped consent capture is immutable');
        END;
        CREATE TRIGGER IF NOT EXISTS communication_scoped_consent_events_no_update
        BEFORE UPDATE ON communication_scoped_consent_events
        BEGIN
            SELECT RAISE(ABORT, 'communication scoped consent events are append-only');
        END;
        CREATE TRIGGER IF NOT EXISTS communication_scoped_consent_events_no_delete
        BEFORE DELETE ON communication_scoped_consent_events
        BEGIN
            SELECT RAISE(ABORT, 'communication scoped consent events are append-only');
        END;
        CREATE TABLE IF NOT EXISTS communication_consents (
            id TEXT PRIMARY KEY,
            endpoint_id TEXT NOT NULL REFERENCES communication_endpoints(id),
            purpose TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('active', 'revoked')),
            granted_at TEXT NOT NULL,
            revoked_at TEXT,
            evidence TEXT NOT NULL,
            UNIQUE(endpoint_id, purpose)
        );
        CREATE TABLE IF NOT EXISTS communication_consent_events (
            id TEXT PRIMARY KEY,
            endpoint_id TEXT NOT NULL REFERENCES communication_endpoints(id),
            purpose TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('active', 'revoked')),
            actor_id TEXT,
            provenance TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS communication_templates (
            id TEXT PRIMARY KEY,
            template_key TEXT NOT NULL,
            version INTEGER NOT NULL CHECK (version > 0),
            locale TEXT NOT NULL,
            purpose TEXT NOT NULL,
            body TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('draft', 'published', 'retired')),
            owner_id TEXT NOT NULL REFERENCES people(id),
            provider_template_id TEXT,
            provider_approval_state TEXT NOT NULL DEFAULT 'not_required',
            created_at TEXT NOT NULL,
            UNIQUE(template_key, version, locale)
        );
        CREATE TABLE IF NOT EXISTS communication_prompts (
            id TEXT PRIMARY KEY,
            work_item_id TEXT NOT NULL REFERENCES work_items(id),
            allocation_id TEXT NOT NULL REFERENCES crop_allocations(id),
            endpoint_id TEXT NOT NULL REFERENCES communication_endpoints(id),
            template_id TEXT NOT NULL REFERENCES communication_templates(id),
            initiated_by_person_id TEXT NOT NULL REFERENCES people(id),
            idempotency_key TEXT NOT NULL UNIQUE,
            logical_action_key TEXT,
            provider_message_id TEXT UNIQUE,
            status TEXT NOT NULL CHECK (status IN ('pending', 'accepted', 'scheduled', 'delivered', 'failed', 'unknown', 'responded', 'no_response')),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS communication_interaction_runs (
            id TEXT PRIMARY KEY,
            profile_id TEXT REFERENCES communication_profiles(id),
            endpoint_id TEXT NOT NULL REFERENCES communication_endpoints(id),
            allocation_id TEXT REFERENCES crop_allocations(id),
            work_item_id TEXT REFERENCES work_items(id),
            field_information_request_id TEXT REFERENCES field_information_requests(id),
            workflow_version_id TEXT,
            campaign_snapshot_id TEXT,
            legacy_prompt_id TEXT UNIQUE REFERENCES communication_prompts(id),
            context_token_hash TEXT NOT NULL UNIQUE
                CHECK (length(context_token_hash) = 64 AND context_token_hash = lower(context_token_hash)),
            expected_intents_json TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN (
                'ready', 'dispatching', 'dispatched', 'responded', 'expired', 'cancelled'
            )),
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            CHECK (expires_at > created_at),
            CHECK (profile_id IS NOT NULL OR legacy_prompt_id IS NOT NULL)
        );
        CREATE TABLE IF NOT EXISTS communication_interaction_dispatches (
            id TEXT PRIMARY KEY,
            interaction_run_id TEXT NOT NULL UNIQUE REFERENCES communication_interaction_runs(id),
            provider TEXT NOT NULL,
            provider_message_id TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN (
                'accepted', 'scheduled', 'delivered', 'failed', 'unknown'
            )),
            created_at TEXT NOT NULL,
            UNIQUE (provider, provider_message_id)
        );
        CREATE TABLE IF NOT EXISTS communication_outbox (
            id TEXT PRIMARY KEY,
            interaction_run_id TEXT NOT NULL UNIQUE REFERENCES communication_interaction_runs(id),
            legacy_prompt_id TEXT REFERENCES communication_prompts(id),
            provider_message_id TEXT UNIQUE,
            status TEXT NOT NULL CHECK (status IN (
                'pending', 'dispatching', 'dispatched', 'suppressed', 'failed', 'unknown'
            )),
            policy_code TEXT,
            final_send_reserved_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS communication_workflows (
            id TEXT PRIMARY KEY,
            workflow_key TEXT NOT NULL UNIQUE,
            owner_id TEXT NOT NULL REFERENCES people(id),
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS communication_workflow_versions (
            id TEXT PRIMARY KEY,
            workflow_id TEXT NOT NULL REFERENCES communication_workflows(id),
            version INTEGER NOT NULL CHECK (version > 0),
            purpose TEXT NOT NULL CHECK (purpose IN (
                'work_prompt', 'weekly_farmer_checkin', 'field_evidence_request',
                'local_weather_observation', 'problem_report', 'callback_coordination',
                'safety_escalation', 'operational_campaign'
            )),
            owner_id TEXT NOT NULL REFERENCES people(id),
            status TEXT NOT NULL CHECK (status IN ('draft', 'published', 'paused')),
            trigger_json TEXT NOT NULL,
            audience_json TEXT NOT NULL,
            template_id TEXT NOT NULL REFERENCES communication_templates(id),
            expected_intents_json TEXT NOT NULL,
            response_deadline_hours INTEGER NOT NULL CHECK (response_deadline_hours > 0),
            quiet_hours_json TEXT,
            frequency_cap INTEGER CHECK (frequency_cap > 0),
            escalation_owner_id TEXT REFERENCES people(id),
            created_at TEXT NOT NULL,
            published_at TEXT,
            UNIQUE (workflow_id, version)
        );
        CREATE TABLE IF NOT EXISTS communication_workflow_runs (
            id TEXT PRIMARY KEY,
            profile_id TEXT NOT NULL REFERENCES communication_profiles(id),
            endpoint_id TEXT NOT NULL REFERENCES communication_endpoints(id),
            allocation_id TEXT NOT NULL REFERENCES crop_allocations(id),
            workflow_version_id TEXT NOT NULL REFERENCES communication_workflow_versions(id),
            interaction_run_id TEXT NOT NULL UNIQUE REFERENCES communication_interaction_runs(id),
            weekly_window TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE (profile_id, allocation_id, workflow_version_id, weekly_window)
        );
        CREATE TABLE IF NOT EXISTS communication_workflow_run_steps (
            id TEXT PRIMARY KEY,
            workflow_run_id TEXT NOT NULL REFERENCES communication_workflow_runs(id),
            sequence_number INTEGER NOT NULL CHECK (sequence_number > 0),
            kind TEXT NOT NULL CHECK (kind IN ('reminder', 'escalation')),
            due_at TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN (
                'pending', 'ready', 'dispatched', 'suppressed', 'failed', 'unknown',
                'open', 'resolved', 'cancelled'
            )),
            interaction_run_id TEXT UNIQUE REFERENCES communication_interaction_runs(id),
            owner_id TEXT REFERENCES people(id),
            resolved_by_person_id TEXT REFERENCES people(id),
            resolution_note TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (workflow_run_id, sequence_number),
            CHECK (
                (kind = 'reminder' AND owner_id IS NULL)
                OR (kind = 'escalation' AND owner_id IS NOT NULL)
            ),
            CHECK (
                (status = 'resolved' AND resolved_by_person_id IS NOT NULL AND resolution_note IS NOT NULL)
                OR (status != 'resolved' AND resolved_by_person_id IS NULL AND resolution_note IS NULL)
            )
        );
        CREATE TABLE IF NOT EXISTS communication_events (
            id TEXT PRIMARY KEY,
            provider TEXT NOT NULL,
            provider_event_id TEXT NOT NULL,
            provider_message_id TEXT,
            event_type TEXT NOT NULL,
            contact_fingerprint TEXT NOT NULL,
            endpoint_id TEXT REFERENCES communication_endpoints(id),
            envelope_json TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('received', 'processed', 'review_required', 'quarantined')),
            received_at TEXT NOT NULL,
            UNIQUE(provider, provider_event_id)
        );
        CREATE TABLE IF NOT EXISTS communication_provider_health (
            provider TEXT PRIMARY KEY,
            sender_found INTEGER NOT NULL CHECK (sender_found IN (0, 1)),
            sender_active INTEGER NOT NULL CHECK (sender_active IN (0, 1)),
            whatsapp_state TEXT NOT NULL CHECK (
                whatsapp_state IN ('active', 'degradation', 'outage', 'unknown')
            ),
            sender_fingerprint TEXT,
            checked_at TEXT NOT NULL,
            CHECK (sender_active = 0 OR sender_found = 1),
            CONSTRAINT communication_provider_health_sender_fingerprint_check CHECK (
                sender_fingerprint IS NULL OR (
                    length(sender_fingerprint) = 64
                    AND sender_fingerprint = lower(sender_fingerprint)
                    AND sender_fingerprint NOT GLOB '*[^0-9a-f]*'
                )
            )
        );
        CREATE TABLE IF NOT EXISTS communication_attachments (
            id TEXT PRIMARY KEY,
            event_id TEXT NOT NULL REFERENCES communication_events(id),
            source_reference TEXT NOT NULL,
            media_type TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('unavailable', 'retained', 'failed')),
            attempts INTEGER NOT NULL DEFAULT 0,
            last_attempt_at TEXT,
            last_error TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS communication_evidence_links (
            attachment_id TEXT PRIMARY KEY REFERENCES communication_attachments(id),
            evidence_artifact_id TEXT NOT NULL REFERENCES evidence_artifacts(id),
            retained_at TEXT NOT NULL
        );
        -- One private interpretation record per inbound event.  It contains
        -- only opaque evidence identifiers/digests and a validated typed
        -- draft; the sealed receipt remains the sole home for raw text.
        CREATE TABLE IF NOT EXISTS communication_interpretations (
            id TEXT PRIMARY KEY,
            event_id TEXT NOT NULL UNIQUE REFERENCES communication_events(id),
            interaction_run_id TEXT REFERENCES communication_interaction_runs(id),
            reflection_id TEXT REFERENCES communication_farm_reflections(id),
            profile_id TEXT NOT NULL REFERENCES communication_profiles(id),
            endpoint_id TEXT NOT NULL REFERENCES communication_endpoints(id),
            allocation_id TEXT NOT NULL REFERENCES crop_allocations(id),
            actor_person_id TEXT NOT NULL REFERENCES people(id),
            interpreter_version TEXT,
            model TEXT,
            evidence_refs_json TEXT NOT NULL DEFAULT '[]',
            evidence_digest TEXT,
            input_digest TEXT,
            output_digest TEXT,
            draft_json TEXT,
            status TEXT NOT NULL CHECK (status IN (
                'pending', 'waiting_for_evidence', 'awaiting_confirmation',
                'review_required', 'confirmed', 'declined', 'submitted'
            )),
            claim_token TEXT,
            claim_expires_at TEXT,
            attempt_started_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            CHECK ((status = 'awaiting_confirmation' AND draft_json IS NOT NULL)
                OR status <> 'awaiting_confirmation')
        );
        CREATE INDEX IF NOT EXISTS idx_communication_interpretations_pending
            ON communication_interpretations(status, created_at);
        CREATE INDEX IF NOT EXISTS idx_communication_interpretations_claimable
            ON communication_interpretations(status, claim_expires_at, created_at, id)
            WHERE status IN ('pending', 'waiting_for_evidence')
              AND claim_token IS NULL
              AND attempt_started_at IS NULL;
        -- SQLite mirrors every non-unique interpretation FK index from the
        -- private PostgreSQL migration.  The event foreign key is covered by
        -- its UNIQUE constraint, so it deliberately needs no duplicate index.
        CREATE INDEX IF NOT EXISTS idx_communication_interpretations_interaction
            ON communication_interpretations(interaction_run_id);
        CREATE INDEX IF NOT EXISTS idx_communication_interpretations_reflection
            ON communication_interpretations(reflection_id);
        CREATE INDEX IF NOT EXISTS idx_communication_interpretations_profile
            ON communication_interpretations(profile_id);
        CREATE INDEX IF NOT EXISTS idx_communication_interpretations_endpoint
            ON communication_interpretations(endpoint_id);
        CREATE INDEX IF NOT EXISTS idx_communication_interpretations_allocation
            ON communication_interpretations(allocation_id);
        CREATE INDEX IF NOT EXISTS idx_communication_interpretations_actor
            ON communication_interpretations(actor_person_id);
        CREATE TRIGGER IF NOT EXISTS communication_interpretations_capture_immutable
        BEFORE UPDATE OF id, event_id, interaction_run_id, reflection_id, profile_id,
                         endpoint_id, allocation_id, actor_person_id, created_at
        ON communication_interpretations
        BEGIN
            SELECT RAISE(ABORT, 'communication interpretation capture is immutable');
        END;
        CREATE TRIGGER IF NOT EXISTS communication_interpretations_no_delete
        BEFORE DELETE ON communication_interpretations
        BEGIN
            SELECT RAISE(ABORT, 'communication interpretations are append-only');
        END;
        -- A confirmation token is never retained in raw form.  The digest is
        -- an exact correlation proof, not an endpoint-history heuristic.
        CREATE TABLE IF NOT EXISTS communication_interpretation_confirmations (
            interpretation_id TEXT PRIMARY KEY
                REFERENCES communication_interpretations(id),
            context_token_hash TEXT NOT NULL UNIQUE
                CHECK (length(context_token_hash) = 64 AND context_token_hash = lower(context_token_hash)),
            provider_message_id TEXT UNIQUE,
            status TEXT NOT NULL CHECK (status IN (
                'pending', 'dispatching', 'accepted', 'failed', 'unknown', 'confirmed', 'declined'
            )),
            final_send_reserved_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            CHECK ((status = 'dispatching' AND final_send_reserved_at IS NOT NULL)
                OR status <> 'dispatching')
        );
        CREATE INDEX IF NOT EXISTS idx_interpretation_confirmations_open
            ON communication_interpretation_confirmations(status, interpretation_id)
            WHERE status = 'accepted';
        CREATE TRIGGER IF NOT EXISTS communication_interpretation_confirmations_no_delete
        BEFORE DELETE ON communication_interpretation_confirmations
        BEGIN
            SELECT RAISE(ABORT, 'communication interpretation confirmations are append-only');
        END;
        CREATE TABLE IF NOT EXISTS communication_candidates (
            id TEXT PRIMARY KEY,
            event_id TEXT NOT NULL UNIQUE REFERENCES communication_events(id),
            prompt_id TEXT REFERENCES communication_prompts(id),
            allocation_id TEXT REFERENCES crop_allocations(id),
            work_item_id TEXT REFERENCES work_items(id),
            endpoint_id TEXT REFERENCES communication_endpoints(id),
            kind TEXT NOT NULL CHECK (kind IN ('signal', 'exception')),
            status TEXT NOT NULL CHECK (status IN ('review', 'accepted', 'rejected')),
            draft_json TEXT NOT NULL,
            accepted_record_type TEXT,
            accepted_record_id TEXT,
            reviewed_by_person_id TEXT REFERENCES people(id),
            reviewed_at TEXT,
            created_at TEXT NOT NULL
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_communication_candidates_accepted_record
            ON communication_candidates(accepted_record_type, accepted_record_id)
            WHERE accepted_record_type = 'field_signal' AND accepted_record_id IS NOT NULL;
        CREATE TABLE IF NOT EXISTS communication_farm_reflections (
            id TEXT PRIMARY KEY,
            workflow_run_id TEXT NOT NULL UNIQUE REFERENCES communication_workflow_runs(id),
            farm_id TEXT NOT NULL REFERENCES farms(id),
            allocation_id TEXT NOT NULL REFERENCES crop_allocations(id),
            profile_id TEXT NOT NULL REFERENCES communication_profiles(id),
            reflection_on TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('collecting', 'reviewed', 'rejected')),
            crop_stage_answer TEXT,
            condition_answer TEXT CHECK (
                condition_answer IS NULL OR condition_answer IN ('on_track', 'watch', 'urgent')
            ),
            support_answer TEXT,
            reviewed_summary TEXT,
            reported_health_score INTEGER CHECK (
                reported_health_score IS NULL OR reported_health_score BETWEEN 0 AND 100
            ),
            evidence_completeness_score INTEGER NOT NULL DEFAULT 0 CHECK (
                evidence_completeness_score BETWEEN 0 AND 100
            ),
            reviewed_by_person_id TEXT REFERENCES people(id),
            reviewed_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (profile_id, allocation_id, reflection_on),
            CHECK (
                (status = 'reviewed' AND reviewed_by_person_id IS NOT NULL AND reviewed_at IS NOT NULL
                 AND crop_stage_answer IS NOT NULL AND condition_answer IS NOT NULL
                 AND support_answer IS NOT NULL AND reviewed_summary IS NOT NULL
                 AND reported_health_score IS NOT NULL)
                OR (status != 'reviewed' AND reviewed_by_person_id IS NULL AND reviewed_at IS NULL
                    AND reported_health_score IS NULL)
            )
        );
        CREATE TABLE IF NOT EXISTS communication_farm_reflection_events (
            id TEXT PRIMARY KEY,
            reflection_id TEXT NOT NULL REFERENCES communication_farm_reflections(id),
            event_id TEXT NOT NULL UNIQUE REFERENCES communication_events(id),
            candidate_id TEXT NOT NULL UNIQUE REFERENCES communication_candidates(id),
            captured_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS communication_inbound_reviews (
            event_id TEXT PRIMARY KEY REFERENCES communication_events(id),
            state TEXT NOT NULL CHECK (state IN ('identity_review', 'context_review')),
            reason TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS communication_inbound_outcomes (
            event_id TEXT PRIMARY KEY REFERENCES communication_events(id),
            kind TEXT NOT NULL CHECK (kind IN (
                'review_candidate', 'identity_review', 'context_review', 'opt_out', 'declined'
            )),
            interaction_run_id TEXT REFERENCES communication_interaction_runs(id),
            candidate_id TEXT REFERENCES communication_candidates(id),
            created_at TEXT NOT NULL,
            CHECK (
                (kind = 'review_candidate' AND candidate_id IS NOT NULL)
                OR (kind = 'opt_out' AND interaction_run_id IS NOT NULL)
                OR kind IN ('identity_review', 'context_review', 'declined')
            )
        );
        CREATE TABLE IF NOT EXISTS communication_admin_queries (
            id TEXT PRIMARY KEY,
            event_id TEXT NOT NULL UNIQUE REFERENCES communication_events(id),
            person_id TEXT NOT NULL REFERENCES people(id),
            endpoint_id TEXT NOT NULL REFERENCES communication_endpoints(id),
            portal_id TEXT NOT NULL REFERENCES customer_portals(id),
            intent TEXT NOT NULL CHECK (intent IN (
                'operating.summary.read', 'disease.reported.read',
                'visit.coverage.read', 'farm.status.read', 'farm.disease.read'
            )),
            input_fingerprint TEXT NOT NULL CHECK (length(input_fingerprint) = 64),
            arguments_json TEXT NOT NULL,
            result_json TEXT NOT NULL,
            reply_text TEXT NOT NULL,
            reply_status TEXT NOT NULL CHECK (reply_status IN ('pending', 'dispatching', 'accepted', 'failed', 'unknown')),
            provider_message_id TEXT UNIQUE,
            reply_updated_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_communication_prompts_endpoint_status
            ON communication_prompts(endpoint_id, status);
        CREATE INDEX IF NOT EXISTS idx_communication_interaction_runs_profile
            ON communication_interaction_runs(profile_id);
        CREATE INDEX IF NOT EXISTS idx_communication_interaction_runs_endpoint_status
            ON communication_interaction_runs(endpoint_id, status, expires_at);
        CREATE INDEX IF NOT EXISTS idx_communication_interaction_runs_allocation
            ON communication_interaction_runs(allocation_id);
        CREATE INDEX IF NOT EXISTS idx_communication_interaction_runs_work_item
            ON communication_interaction_runs(work_item_id);
        CREATE INDEX IF NOT EXISTS idx_communication_interaction_runs_field_request
            ON communication_interaction_runs(field_information_request_id);
        CREATE INDEX IF NOT EXISTS idx_communication_interaction_dispatches_message
            ON communication_interaction_dispatches(provider, provider_message_id);
        CREATE INDEX IF NOT EXISTS idx_communication_outbox_status
            ON communication_outbox(status, updated_at);
        CREATE INDEX IF NOT EXISTS idx_communication_workflow_versions_workflow_status
            ON communication_workflow_versions(workflow_id, status, version);
        CREATE INDEX IF NOT EXISTS idx_communication_workflow_runs_version_window
            ON communication_workflow_runs(workflow_version_id, weekly_window);
        CREATE INDEX IF NOT EXISTS idx_communication_farm_reflections_farm_date
            ON communication_farm_reflections(farm_id, reflection_on DESC);
        CREATE INDEX IF NOT EXISTS idx_communication_farm_reflections_review_queue
            ON communication_farm_reflections(status, updated_at);
        CREATE INDEX IF NOT EXISTS idx_communication_farm_reflections_allocation
            ON communication_farm_reflections(allocation_id, reflection_on DESC);
        CREATE INDEX IF NOT EXISTS idx_communication_farm_reflection_events_reflection
            ON communication_farm_reflection_events(reflection_id, captured_at);
        CREATE INDEX IF NOT EXISTS idx_communication_workflow_run_steps_due
            ON communication_workflow_run_steps(status, due_at, kind);
        CREATE INDEX IF NOT EXISTS idx_communication_workflow_run_steps_run
            ON communication_workflow_run_steps(workflow_run_id, sequence_number);
        CREATE INDEX IF NOT EXISTS idx_communication_events_contact ON communication_events(provider, contact_fingerprint);
        CREATE INDEX IF NOT EXISTS idx_communication_admin_queries_person_created
            ON communication_admin_queries(person_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_communication_admin_queries_reply
            ON communication_admin_queries(reply_status, reply_updated_at);
        CREATE TABLE IF NOT EXISTS communication_deliveries (
            id TEXT PRIMARY KEY,
            prompt_id TEXT NOT NULL REFERENCES communication_prompts(id),
            attempt INTEGER NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('attempting', 'accepted', 'unknown', 'failed')),
            provider_message_id TEXT,
            error_summary TEXT,
            created_at TEXT NOT NULL,
            UNIQUE(prompt_id, attempt)
        );
        CREATE TABLE IF NOT EXISTS communication_schema_migrations (
            version TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS communication_quarantines (
            id TEXT PRIMARY KEY,
            provider TEXT NOT NULL,
            reason TEXT NOT NULL,
            payload_fingerprint TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS communication_receipts (
            event_id TEXT PRIMARY KEY REFERENCES communication_events(id),
            ciphertext TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('queued', 'processing', 'processed', 'retryable', 'quarantined')),
            attempts INTEGER NOT NULL DEFAULT 0,
            last_error TEXT,
            claim_token TEXT,
            lease_expires_at TEXT,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS communication_reconciliations (
            id TEXT PRIMARY KEY,
            prompt_id TEXT NOT NULL REFERENCES communication_prompts(id),
            provider_message_id TEXT,
            provider_status TEXT,
            provider_error_code INTEGER,
            outcome TEXT NOT NULL CHECK (outcome IN ('awaiting_webhook', 'reconciled', 'lookup_unavailable')),
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_communication_reconciliations_prompt
            ON communication_reconciliations(prompt_id, created_at);
        CREATE TRIGGER IF NOT EXISTS communication_interaction_runs_capture_immutable
        BEFORE UPDATE OF id, profile_id, endpoint_id, allocation_id, work_item_id,
                         field_information_request_id, workflow_version_id,
                         campaign_snapshot_id, legacy_prompt_id, context_token_hash,
                         expected_intents_json, created_at, expires_at
        ON communication_interaction_runs
        BEGIN
            SELECT RAISE(ABORT, 'communication interaction run capture is immutable');
        END;
        CREATE TRIGGER IF NOT EXISTS communication_interaction_runs_no_delete
        BEFORE DELETE ON communication_interaction_runs
        BEGIN
            SELECT RAISE(ABORT, 'communication interaction runs are append-only');
        END;
        CREATE TRIGGER IF NOT EXISTS communication_interaction_dispatches_capture_immutable
        BEFORE UPDATE OF id, interaction_run_id, provider, provider_message_id, created_at
        ON communication_interaction_dispatches
        BEGIN
            SELECT RAISE(ABORT, 'communication interaction dispatch capture is immutable');
        END;
        CREATE TRIGGER IF NOT EXISTS communication_interaction_dispatches_no_delete
        BEFORE DELETE ON communication_interaction_dispatches
        BEGIN
            SELECT RAISE(ABORT, 'communication interaction dispatches are append-only');
        END;
        CREATE TRIGGER IF NOT EXISTS communication_workflow_versions_capture_immutable
        BEFORE UPDATE OF id, workflow_id, version, purpose, owner_id, trigger_json,
                         audience_json, template_id, expected_intents_json,
                         response_deadline_hours, quiet_hours_json, frequency_cap,
                         escalation_owner_id, created_at
        ON communication_workflow_versions
        BEGIN
            SELECT RAISE(ABORT, 'communication workflow version capture is immutable');
        END;
        CREATE TRIGGER IF NOT EXISTS communication_workflow_versions_no_delete
        BEFORE DELETE ON communication_workflow_versions
        BEGIN
            SELECT RAISE(ABORT, 'communication workflow versions are append-only');
        END;
        CREATE TRIGGER IF NOT EXISTS communication_workflow_versions_lifecycle_guard
        BEFORE UPDATE OF status, published_at ON communication_workflow_versions
        WHEN NOT (
            OLD.status = 'draft' AND NEW.status = 'published'
            AND OLD.published_at IS NULL AND NEW.published_at IS NOT NULL
        ) AND NOT (
            OLD.status = 'published' AND NEW.status = 'paused'
            AND NEW.published_at IS OLD.published_at
        )
        BEGIN
            SELECT RAISE(ABORT, 'communication workflow version lifecycle is invalid');
        END;
        CREATE TRIGGER IF NOT EXISTS communication_workflow_runs_no_update
        BEFORE UPDATE ON communication_workflow_runs
        BEGIN
            SELECT RAISE(ABORT, 'communication workflow runs are immutable');
        END;
        CREATE TRIGGER IF NOT EXISTS communication_workflow_runs_no_delete
        BEFORE DELETE ON communication_workflow_runs
        BEGIN
            SELECT RAISE(ABORT, 'communication workflow runs are append-only');
        END;
        CREATE TRIGGER IF NOT EXISTS communication_workflow_run_steps_capture_immutable
        BEFORE UPDATE OF id, workflow_run_id, sequence_number, kind, due_at, owner_id, created_at
        ON communication_workflow_run_steps
        BEGIN
            SELECT RAISE(ABORT, 'communication workflow step capture is immutable');
        END;
        CREATE TRIGGER IF NOT EXISTS communication_workflow_run_steps_interaction_bind_once
        BEFORE UPDATE OF interaction_run_id ON communication_workflow_run_steps
        WHEN OLD.interaction_run_id IS NOT NULL OR NEW.interaction_run_id IS NULL
        BEGIN
            SELECT RAISE(ABORT, 'communication workflow step interaction binding is immutable');
        END;
        CREATE TRIGGER IF NOT EXISTS communication_workflow_run_steps_no_delete
        BEFORE DELETE ON communication_workflow_run_steps
        BEGIN
            SELECT RAISE(ABORT, 'communication workflow steps are append-only');
        END;
        """
    )
    _add_column(conn, "communication_templates", "provider_template_id TEXT")
    _add_column(conn, "communication_templates", "provider_approval_state TEXT NOT NULL DEFAULT 'not_required'")
    _add_column(conn, "communication_prompts", "logical_action_key TEXT")
    _add_column(conn, "communication_attachments", "attempts INTEGER NOT NULL DEFAULT 0")
    _add_column(conn, "communication_attachments", "last_attempt_at TEXT")
    _add_column(conn, "communication_attachments", "last_error TEXT")
    _add_column(conn, "communication_receipts", "claim_token TEXT")
    _add_column(conn, "communication_receipts", "lease_expires_at TEXT")
    _add_column(conn, "communication_interpretations", "attempt_started_at TEXT")
    _add_column(conn, "communication_outbox", "final_send_reserved_at TEXT")
    # Legacy snapshots cannot prove which configured sender was checked. They
    # stay readable for operator diagnosis, but all production send/readiness
    # gates fail closed until the worker refreshes the HMAC binding.
    _add_column(conn, "communication_provider_health", "sender_fingerprint TEXT")
    _migrate_provider_health_fingerprint_constraint(conn)
    _migrate_inbound_outcome_declines(conn)
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_communication_prompts_logical_action ON communication_prompts(logical_action_key) WHERE logical_action_key IS NOT NULL")
    # Repair previews created before reflection review atomically closed its
    # correlated evidence candidates.  The reflection's named reviewer and
    # timestamp are the authoritative review attribution for this backfill.
    conn.execute(
        """UPDATE communication_candidates
           SET status = 'accepted', accepted_record_type = 'farm_reflection',
               accepted_record_id = (
                   SELECT event.reflection_id
                   FROM communication_farm_reflection_events event
                   WHERE event.candidate_id = communication_candidates.id
               ),
               reviewed_by_person_id = (
                   SELECT reflection.reviewed_by_person_id
                   FROM communication_farm_reflection_events event
                   JOIN communication_farm_reflections reflection ON reflection.id = event.reflection_id
                   WHERE event.candidate_id = communication_candidates.id
               ),
               reviewed_at = (
                   SELECT reflection.reviewed_at
                   FROM communication_farm_reflection_events event
                   JOIN communication_farm_reflections reflection ON reflection.id = event.reflection_id
                   WHERE event.candidate_id = communication_candidates.id
               )
           WHERE status = 'review' AND id IN (
               SELECT event.candidate_id
               FROM communication_farm_reflection_events event
               JOIN communication_farm_reflections reflection ON reflection.id = event.reflection_id
               WHERE reflection.status = 'reviewed'
           )""",
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS communication_auto_reply_rules (
            id TEXT PRIMARY KEY,
            match_type TEXT NOT NULL CHECK (match_type IN ('any', 'exact', 'contains', 'starts_with')),
            pattern TEXT,
            reply_text TEXT NOT NULL CHECK (length(reply_text) BETWEEN 1 AND 1000),
            is_enabled INTEGER NOT NULL DEFAULT 1,
            position INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            created_by_person_id TEXT REFERENCES people(id),
            CHECK (
                (match_type = 'any' AND pattern IS NULL)
                OR (match_type <> 'any' AND pattern IS NOT NULL AND length(pattern) BETWEEN 1 AND 200)
            )
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS communication_contact_profiles (
            id TEXT PRIMARY KEY,
            phone TEXT NOT NULL UNIQUE,
            display_name TEXT,
            core_info TEXT,
            custom_prompt TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            created_by_person_id TEXT REFERENCES people(id),
            CHECK (core_info IS NULL OR length(core_info) <= 4000),
            CHECK (custom_prompt IS NULL OR length(custom_prompt) <= 4000)
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS communication_auto_reply_turns (
            id TEXT PRIMARY KEY,
            phone TEXT NOT NULL,
            direction TEXT NOT NULL CHECK (direction IN ('in', 'out')),
            body TEXT NOT NULL,
            created_at TEXT NOT NULL
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_auto_reply_turns_phone_time ON communication_auto_reply_turns(phone, created_at)")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS operating_notes (
            id TEXT PRIMARY KEY,
            author_phone TEXT NOT NULL,
            author_role TEXT NOT NULL,
            note TEXT NOT NULL CHECK (length(note) BETWEEN 1 AND 4000),
            status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
            created_at TEXT NOT NULL
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_operating_notes_created ON operating_notes(created_at)")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS field_officer_identities (
            phone TEXT PRIMARY KEY,
            officer_party_id TEXT,
            display_name TEXT,
            created_at TEXT NOT NULL
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS record_update_requests (
            id TEXT PRIMARY KEY,
            requester_phone TEXT NOT NULL,
            requester_role TEXT NOT NULL,
            subject TEXT NOT NULL CHECK (length(subject) BETWEEN 1 AND 2000),
            target_hint TEXT,
            status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
            resolution TEXT,
            resolved_by_phone TEXT,
            created_at TEXT NOT NULL,
            resolved_at TEXT
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_record_update_requests_status ON record_update_requests(status, created_at)")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS mandi_prices (
            id TEXT PRIMARY KEY,
            state TEXT NOT NULL,
            district TEXT NOT NULL,
            market TEXT NOT NULL,
            commodity TEXT NOT NULL,
            variety TEXT,
            min_price INTEGER,
            max_price INTEGER,
            modal_price INTEGER,
            arrival_date TEXT NOT NULL,
            fetched_at TEXT NOT NULL,
            UNIQUE (state, district, market, commodity, arrival_date)
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_mandi_prices_district ON mandi_prices(district, commodity, arrival_date)")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS mandi_web_cache (
            district TEXT PRIMARY KEY,
            summary TEXT NOT NULL,
            source TEXT,
            fetched_date TEXT NOT NULL
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS field_ndvi (
            party_id TEXT PRIMARY KEY,
            latitude REAL,
            longitude REAL,
            ndvi_mean REAL,
            ndvi_class TEXT,
            window_to TEXT,
            fetched_at TEXT NOT NULL
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS communication_login_codes (
            phone TEXT PRIMARY KEY,
            code_hash TEXT NOT NULL,
            expires_epoch INTEGER NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            created_epoch INTEGER NOT NULL
        )"""
    )
    conn.execute("INSERT OR IGNORE INTO communication_schema_migrations VALUES (?, ?)", ("communications-v2-security", datetime.now(timezone.utc).isoformat()))
    conn.execute("INSERT OR IGNORE INTO communication_schema_migrations VALUES (?, ?)", ("communication-auto-reply-rules", datetime.now(timezone.utc).isoformat()))
    conn.execute("INSERT OR IGNORE INTO communication_schema_migrations VALUES (?, ?)", ("communication-contact-intelligence", datetime.now(timezone.utc).isoformat()))
    conn.execute("INSERT OR IGNORE INTO communication_schema_migrations VALUES (?, ?)", ("communication-login-codes", datetime.now(timezone.utc).isoformat()))
    conn.execute("INSERT OR IGNORE INTO communication_schema_migrations VALUES (?, ?)", ("operating-notes", datetime.now(timezone.utc).isoformat()))
    conn.execute("INSERT OR IGNORE INTO communication_schema_migrations VALUES (?, ?)", ("rbac-phase4", datetime.now(timezone.utc).isoformat()))
    conn.execute("INSERT OR IGNORE INTO communication_schema_migrations VALUES (?, ?)", ("mandi-prices", datetime.now(timezone.utc).isoformat()))
    conn.execute("INSERT OR IGNORE INTO communication_schema_migrations VALUES (?, ?)", ("mandi-web-cache", datetime.now(timezone.utc).isoformat()))
    conn.execute("INSERT OR IGNORE INTO communication_schema_migrations VALUES (?, ?)", ("field-ndvi", datetime.now(timezone.utc).isoformat()))
    conn.commit()


def _migrate_provider_health_fingerprint_constraint(conn: sqlite3.Connection) -> None:
    """Rebuild legacy SQLite health snapshots with PostgreSQL-equivalent checks."""
    definition = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'communication_provider_health'",
    ).fetchone()
    if definition is None or "communication_provider_health_sender_fingerprint_check" in definition["sql"]:
        return
    conn.execute("ALTER TABLE communication_provider_health RENAME TO communication_provider_health_legacy")
    conn.execute(
        """CREATE TABLE communication_provider_health (
               provider TEXT PRIMARY KEY,
               sender_found INTEGER NOT NULL CHECK (sender_found IN (0, 1)),
               sender_active INTEGER NOT NULL CHECK (sender_active IN (0, 1)),
               whatsapp_state TEXT NOT NULL CHECK (
                   whatsapp_state IN ('active', 'degradation', 'outage', 'unknown')
               ),
               sender_fingerprint TEXT,
               checked_at TEXT NOT NULL,
               CHECK (sender_active = 0 OR sender_found = 1),
               CONSTRAINT communication_provider_health_sender_fingerprint_check CHECK (
                   sender_fingerprint IS NULL OR (
                       length(sender_fingerprint) = 64
                       AND sender_fingerprint = lower(sender_fingerprint)
                       AND sender_fingerprint NOT GLOB '*[^0-9a-f]*'
                   )
               )
           )""",
    )
    conn.execute(
        """INSERT INTO communication_provider_health
               (provider, sender_found, sender_active, whatsapp_state, sender_fingerprint, checked_at)
           SELECT provider, sender_found, sender_active, whatsapp_state,
                  CASE
                      WHEN sender_fingerprint IS NULL THEN NULL
                      WHEN length(sender_fingerprint) = 64
                           AND sender_fingerprint = lower(sender_fingerprint)
                           AND sender_fingerprint NOT GLOB '*[^0-9a-f]*'
                      THEN sender_fingerprint
                      ELSE NULL
                  END,
                  checked_at
           FROM communication_provider_health_legacy""",
    )
    conn.execute("DROP TABLE communication_provider_health_legacy")


def _migrate_inbound_outcome_declines(conn: sqlite3.Connection) -> None:
    """Bring existing SQLite previews forward to the private declined outcome.

    SQLite cannot alter a CHECK constraint in place.  This small, additive
    local mirror deliberately retains every existing outcome and creates no
    public relation or grant; production PostgreSQL uses migration 0041.
    """
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'communication_inbound_outcomes'",
    ).fetchone()
    schema = row["sql"] or "" if row is not None else ""
    required_fragments = (
        "'declined'",
        "kind = 'review_candidate' AND candidate_id IS NOT NULL",
        "kind = 'opt_out' AND interaction_run_id IS NOT NULL",
    )
    if row is None or all(fragment in schema for fragment in required_fragments):
        return
    conn.execute("ALTER TABLE communication_inbound_outcomes RENAME TO communication_inbound_outcomes_legacy")
    conn.execute(
        """CREATE TABLE communication_inbound_outcomes (
            event_id TEXT PRIMARY KEY REFERENCES communication_events(id),
            kind TEXT NOT NULL CHECK (kind IN (
                'review_candidate', 'identity_review', 'context_review', 'opt_out', 'declined'
            )),
            interaction_run_id TEXT REFERENCES communication_interaction_runs(id),
            candidate_id TEXT REFERENCES communication_candidates(id),
            created_at TEXT NOT NULL,
            CHECK (
                (kind = 'review_candidate' AND candidate_id IS NOT NULL)
                OR (kind = 'opt_out' AND interaction_run_id IS NOT NULL)
                OR kind IN ('identity_review', 'context_review', 'declined')
            )
        )""",
    )
    conn.execute(
        """INSERT INTO communication_inbound_outcomes
           (event_id, kind, interaction_run_id, candidate_id, created_at)
           SELECT event_id, kind, interaction_run_id, candidate_id, created_at
           FROM communication_inbound_outcomes_legacy""",
    )
    conn.execute("DROP TABLE communication_inbound_outcomes_legacy")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_inbound_outcomes_interaction ON communication_inbound_outcomes(interaction_run_id)",
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_inbound_outcomes_candidate ON communication_inbound_outcomes(candidate_id)",
    )


def _migrate_admin_query_reply_columns(conn: sqlite3.Connection) -> None:
    """Add reply lifecycle fields to databases created during command rollout."""
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'communication_admin_queries'",
    ).fetchone()
    if exists is None:
        return
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(communication_admin_queries)")}
    if "reply_status" not in columns:
        conn.execute(
            "ALTER TABLE communication_admin_queries ADD COLUMN reply_status TEXT NOT NULL DEFAULT 'pending'",
        )
    if "provider_message_id" not in columns:
        conn.execute("ALTER TABLE communication_admin_queries ADD COLUMN provider_message_id TEXT")
    if "reply_updated_at" not in columns:
        conn.execute("ALTER TABLE communication_admin_queries ADD COLUMN reply_updated_at TEXT")
        conn.execute(
            "UPDATE communication_admin_queries SET reply_updated_at = created_at WHERE reply_updated_at IS NULL",
        )
    conn.commit()


def _add_column(conn: sqlite3.Connection, table: str, definition: str) -> None:
    column = definition.split()[0]
    columns = {row["name"] for row in conn.execute("PRAGMA table_info({0})".format(table))}
    if column not in columns:
        conn.execute("ALTER TABLE {0} ADD COLUMN {1}".format(table, definition))


def _migrate_legacy_events(conn: sqlite3.Connection) -> None:
    """Atomically replace the raw c5-preview event family with redacted v2 rows.

    The earliest preview used ``contact_address``, ``payload_json``, and public
    attachment URLs.  We cannot leave those columns in place, but must not lose
    the operational audit trail.  Child tables are rebuilt with their foreign
    keys pointing at the replacement parent before the legacy family is dropped.
    """
    tables = {row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "communication_events" not in tables:
        return
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(communication_events)")}
    if "payload_json" not in columns:
        return
    conn.execute("""CREATE TABLE IF NOT EXISTS communication_quarantines (
        id TEXT PRIMARY KEY, provider TEXT NOT NULL, reason TEXT NOT NULL,
        payload_fingerprint TEXT NOT NULL, created_at TEXT NOT NULL)""")
    foreign_keys_enabled = bool(conn.execute("PRAGMA foreign_keys").fetchone()[0])
    # SQLite does not permit changing FK enforcement inside a transaction.
    # Nothing is acknowledged to a provider while app startup performs this
    # migration, and all subsequent DDL/data conversion is one transaction.
    conn.commit()
    if foreign_keys_enabled:
        conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("BEGIN IMMEDIATE")
        legacy_children = [
            table for table in ("communication_attachments", "communication_evidence_links", "communication_candidates", "communication_receipts")
            if table in tables
        ]
        for table in legacy_children:
            conn.execute("ALTER TABLE {0} RENAME TO {0}_legacy".format(table))
        conn.execute("ALTER TABLE communication_events RENAME TO communication_events_legacy")
        conn.execute("""CREATE TABLE communication_events (
            id TEXT PRIMARY KEY, provider TEXT NOT NULL, provider_event_id TEXT NOT NULL,
            provider_message_id TEXT, event_type TEXT NOT NULL, contact_fingerprint TEXT NOT NULL,
            endpoint_id TEXT, envelope_json TEXT NOT NULL, status TEXT NOT NULL,
            received_at TEXT NOT NULL, UNIQUE(provider, provider_event_id))""")
        conn.execute("""CREATE TABLE communication_attachments (
            id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES communication_events(id),
            source_reference TEXT NOT NULL, media_type TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('unavailable', 'retained', 'failed')),
            created_at TEXT NOT NULL)""")
        conn.execute("""CREATE TABLE communication_evidence_links (
            attachment_id TEXT PRIMARY KEY REFERENCES communication_attachments(id),
            evidence_artifact_id TEXT NOT NULL REFERENCES evidence_artifacts(id), retained_at TEXT NOT NULL)""")
        conn.execute("""CREATE TABLE communication_candidates (
            id TEXT PRIMARY KEY, event_id TEXT NOT NULL UNIQUE REFERENCES communication_events(id),
            prompt_id TEXT REFERENCES communication_prompts(id), allocation_id TEXT REFERENCES crop_allocations(id),
            work_item_id TEXT REFERENCES work_items(id), endpoint_id TEXT REFERENCES communication_endpoints(id),
            kind TEXT NOT NULL CHECK (kind IN ('signal', 'exception')),
            status TEXT NOT NULL CHECK (status IN ('review', 'accepted', 'rejected')),
            draft_json TEXT NOT NULL, accepted_record_type TEXT, accepted_record_id TEXT,
            reviewed_by_person_id TEXT REFERENCES people(id), reviewed_at TEXT, created_at TEXT NOT NULL)""")
        conn.execute("""CREATE TABLE communication_receipts (
            event_id TEXT PRIMARY KEY REFERENCES communication_events(id), ciphertext TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('queued', 'processing', 'processed', 'retryable', 'quarantined')),
            attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT, updated_at TEXT NOT NULL)""")
        rows = conn.execute("SELECT * FROM communication_events_legacy").fetchall()
        for row in rows:
            contact = row["contact_address"] if "contact_address" in columns else ""
            fingerprint = hashlib.sha256((row["provider"] + ":" + contact).encode("utf-8")).hexdigest()
            envelope = _json({"migrated_from": "c5", "payload_redacted": True})
            prior_status = row["status"]
            converted_status = prior_status if prior_status in ("processed", "review_required", "quarantined") else "quarantined"
            conn.execute("INSERT INTO communication_events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (row["id"], row["provider"], row["provider_event_id"], row["provider_message_id"], row["event_type"], fingerprint, row["endpoint_id"], envelope, converted_status, row["received_at"]))
            if prior_status == "received":
                identifier, created = _identity()
                conn.execute("INSERT INTO communication_quarantines VALUES (?, ?, ?, ?, ?)", (identifier, row["provider"], "legacy raw receipt requires re-ingestion", hashlib.sha256(row["payload_json"].encode("utf-8")).hexdigest(), created))
        if "communication_attachments" in legacy_children:
            attachment_columns = {row["name"] for row in conn.execute("PRAGMA table_info(communication_attachments_legacy)")}
            for row in conn.execute("SELECT * FROM communication_attachments_legacy").fetchall():
                raw_reference = row["source_reference"] if "source_reference" in attachment_columns else row["source_url"]
                reference = hashlib.sha256((row["event_id"] + ":" + raw_reference).encode("utf-8")).hexdigest()
                prior_status = row["status"]
                converted_status = "retained" if prior_status == "retained" else "failed" if prior_status == "failed" else "unavailable"
                conn.execute("INSERT INTO communication_attachments VALUES (?, ?, ?, ?, ?, ?)", (row["id"], row["event_id"], reference, row["media_type"], converted_status, row["created_at"]))
        if "communication_candidates" in legacy_children:
            for row in conn.execute("SELECT * FROM communication_candidates_legacy").fetchall():
                # Candidate text can have been copied from payload_json.  Keep its
                # review/audit identity but force a new reviewed submission.
                draft = _json({"migrated_from": "c5", "content_redacted": True, "requires_reingestion": True, "attachment_ids": []})
                conn.execute("""INSERT INTO communication_candidates
                    (id, event_id, prompt_id, allocation_id, work_item_id, endpoint_id, kind, status,
                     draft_json, accepted_record_type, accepted_record_id, reviewed_by_person_id, reviewed_at, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (
                    row["id"], row["event_id"], row["prompt_id"], row["allocation_id"], row["work_item_id"],
                    row["endpoint_id"], row["kind"], row["status"], draft, row["accepted_record_type"],
                    row["accepted_record_id"], row["reviewed_by_person_id"], row["reviewed_at"], row["created_at"],
                ))
        if "communication_evidence_links" in legacy_children:
            for row in conn.execute("SELECT * FROM communication_evidence_links_legacy").fetchall():
                conn.execute("INSERT INTO communication_evidence_links VALUES (?, ?, ?)", (row["attachment_id"], row["evidence_artifact_id"], row["retained_at"]))
        if "communication_receipts" in legacy_children:
            for row in conn.execute("SELECT * FROM communication_receipts_legacy").fetchall():
                identifier, created = _identity()
                conn.execute("INSERT INTO communication_receipts VALUES (?, ?, 'quarantined', ?, ?, ?)", (row["event_id"], row["ciphertext"], row["attempts"], "legacy receipt requires re-ingestion", row["updated_at"]))
                conn.execute("INSERT INTO communication_quarantines VALUES (?, ?, ?, ?, ?)", (identifier, "loopmessage", "legacy receipt requires re-ingestion", hashlib.sha256(row["ciphertext"].encode("utf-8")).hexdigest(), created))
        for table in legacy_children:
            conn.execute("DROP TABLE {0}_legacy".format(table))
        conn.execute("DROP TABLE communication_events_legacy")
        # SQLite keeps an index name when its table is renamed.  Recreate the
        # current-table index explicitly rather than letting IF NOT EXISTS mask
        # an index that is about to be dropped with the legacy table.
        conn.execute("DROP INDEX IF EXISTS idx_communication_events_contact")
        conn.execute("CREATE INDEX idx_communication_events_contact ON communication_events(provider, contact_fingerprint)")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        if foreign_keys_enabled:
            conn.execute("PRAGMA foreign_keys = ON")
    violations = conn.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise RuntimeError("communication migration left foreign-key violations")


def _normalize_e164(address: str) -> str:
    normalized = re.sub(r"[\s\-()]+", "", address)
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", normalized):
        raise ValueError("communication endpoint must be E.164")
    return normalized


def create_endpoint(conn: sqlite3.Connection, person_id: str, provider: str, address: str, locale: str) -> Dict[str, Any]:
    if conn.execute("SELECT 1 FROM people WHERE id = ?", (person_id,)).fetchone() is None:
        raise ValueError("endpoint person does not exist")
    address = _normalize_e164(address)
    existing = conn.execute("SELECT * FROM communication_endpoints WHERE provider = ? AND address = ?", (provider, address)).fetchone()
    if existing is not None:
        if existing["person_id"] != person_id:
            raise ValueError("communication phone is already mapped to another person")
        if existing["status"] != "active":
            raise ValueError("communication endpoint is not active")
        return dict(existing)
    identifier, created_at = _identity()
    conn.execute("INSERT INTO communication_endpoints VALUES (?, ?, ?, ?, ?, 'active', ?)", (identifier, person_id, provider, address, locale, created_at))
    conn.commit()
    return dict(conn.execute("SELECT * FROM communication_endpoints WHERE id = ?", (identifier,)).fetchone())


def create_communication_profile(
    conn: sqlite3.Connection, portal_id: str, person_id: str, locale: str, time_zone: str,
) -> Dict[str, Any]:
    """Create an explicit portal/person communications identity.

    The caller supplies both canonical identifiers. Contact data is never used
    to infer the person or their portal role.
    """
    membership = conn.execute(
        """SELECT portal.status AS portal_status, membership.membership_status
           FROM customer_portals portal
           JOIN portal_memberships membership ON membership.portal_id = portal.id
           WHERE portal.id = ? AND membership.person_id = ?""",
        (portal_id, person_id),
    ).fetchone()
    if membership is None:
        raise ValueError("communication profile requires an explicit portal membership")
    if membership["portal_status"] != "active" or membership["membership_status"] != "active":
        raise ValueError("communication profile requires an active portal membership")
    if not locale or len(locale) > 35:
        raise ValueError("communication profile locale is invalid")
    try:
        ZoneInfo(time_zone)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        raise ValueError("communication profile time zone is invalid") from None

    existing = conn.execute(
        "SELECT * FROM communication_profiles WHERE portal_id = ? AND person_id = ?",
        (portal_id, person_id),
    ).fetchone()
    if existing is not None:
        return dict(existing)
    identifier, created_at = _identity()
    conn.execute(
        """INSERT INTO communication_profiles
           (id, portal_id, person_id, status, locale, time_zone, created_at)
           VALUES (?, ?, ?, 'active', ?, ?, ?)""",
        (identifier, portal_id, person_id, locale, time_zone, created_at),
    )
    conn.commit()
    return dict(conn.execute(
        "SELECT * FROM communication_profiles WHERE id = ?", (identifier,),
    ).fetchone())


def verify_endpoint(
    conn: sqlite3.Connection, profile_id: str, provider: str, address: str,
    verification_method: str, verified_by_person_id: str,
) -> Dict[str, Any]:
    """Bind a provider endpoint to one explicit profile person."""
    profile = conn.execute(
        "SELECT * FROM communication_profiles WHERE id = ? AND status = 'active'",
        (profile_id,),
    ).fetchone()
    if profile is None:
        raise ValueError("active communication profile does not exist")
    if conn.execute(
        "SELECT 1 FROM people WHERE id = ?", (verified_by_person_id,),
    ).fetchone() is None:
        raise ValueError("endpoint verifier does not exist")
    if not verification_method or len(verification_method) > 80:
        raise ValueError("endpoint verification method is invalid")

    normalized_address = _normalize_e164(address)
    endpoint = conn.execute(
        "SELECT * FROM communication_endpoints WHERE provider = ? AND address = ?",
        (provider, normalized_address),
    ).fetchone()
    if endpoint is None:
        endpoint = create_endpoint(
            conn, profile["person_id"], provider, normalized_address, profile["locale"],
        )
    else:
        endpoint = dict(endpoint)
        if endpoint["person_id"] != profile["person_id"]:
            raise ValueError("endpoint person does not match communication profile person")
        if endpoint["status"] != "active":
            raise ValueError("communication endpoint is not active")

    existing = conn.execute(
        """SELECT 1 FROM communication_endpoint_verifications
           WHERE profile_id = ? AND endpoint_id = ? AND status = 'active'""",
        (profile_id, endpoint["id"]),
    ).fetchone()
    if existing is None:
        identifier, verified_at = _identity()
        conn.execute(
            """INSERT INTO communication_endpoint_verifications
               (id, profile_id, endpoint_id, verification_method, verified_by_person_id,
                verified_at, status, revoked_at)
               VALUES (?, ?, ?, ?, ?, ?, 'active', NULL)""",
            (
                identifier, profile_id, endpoint["id"], verification_method,
                verified_by_person_id, verified_at,
            ),
        )
        conn.commit()
    return endpoint


def _active_profile_scope(
    conn: sqlite3.Connection, profile: sqlite3.Row, scope_type: str, scope_id: str,
) -> sqlite3.Row:
    relation, relationship_column = _SCOPE_RELATIONS[scope_type]
    if conn.execute(
        "SELECT 1 FROM {0} WHERE id = ?".format(relation), (scope_id,),
    ).fetchone() is None:
        raise ValueError("communication scope record does not exist")
    relationship = conn.execute(
        """SELECT * FROM person_operating_relationships
           WHERE person_id = ? AND scope_type = ? AND {0} = ? AND status = 'active'""".format(
            relationship_column
        ),
        (profile["person_id"], scope_type, scope_id),
    ).fetchone()
    if relationship is None:
        raise ValueError("communication profile has no active relationship for scope")
    return relationship


def set_scoped_consent(
    conn: sqlite3.Connection, profile_id: str, endpoint_id: str, purpose: str,
    scope_type: str, scope_id: str, active: bool, evidence: str,
    actor_person_id: str, channel: str = "whatsapp", *, commit: bool = True,
) -> Dict[str, Any]:
    """Append a scoped consent transition while retaining capture evidence."""
    if purpose not in COMMUNICATION_PURPOSES:
        raise ValueError("unknown communication purpose")
    if scope_type not in COMMUNICATION_SCOPES:
        raise ValueError("unknown communication scope")
    if channel not in COMMUNICATION_CHANNELS:
        raise ValueError("unknown communication channel")
    if not scope_id:
        raise ValueError("communication scope id is required")
    if not evidence or not evidence.strip():
        raise ValueError("communication consent evidence is required")
    if conn.execute(
        "SELECT 1 FROM people WHERE id = ?", (actor_person_id,),
    ).fetchone() is None:
        raise ValueError("communication consent actor does not exist")

    profile = conn.execute(
        "SELECT * FROM communication_profiles WHERE id = ? AND status = 'active'",
        (profile_id,),
    ).fetchone()
    if profile is None:
        raise ValueError("active communication profile does not exist")
    endpoint = conn.execute(
        "SELECT * FROM communication_endpoints WHERE id = ? AND status = 'active'",
        (endpoint_id,),
    ).fetchone()
    if endpoint is None:
        raise ValueError("active communication endpoint does not exist")
    if endpoint["person_id"] != profile["person_id"]:
        raise ValueError("endpoint person does not match communication profile person")
    if conn.execute(
        """SELECT 1 FROM communication_endpoint_verifications
           WHERE profile_id = ? AND endpoint_id = ? AND status = 'active'""",
        (profile_id, endpoint_id),
    ).fetchone() is None:
        raise ValueError("communication endpoint is not verified for profile")
    relationship = _active_profile_scope(conn, profile, scope_type, scope_id)

    now = datetime.now(timezone.utc).isoformat()
    status = "active" if active else "revoked"
    try:
        scope = conn.execute(
            """SELECT * FROM communication_endpoint_scopes
               WHERE profile_id = ? AND relationship_id = ? AND scope_type = ? AND scope_id = ?""",
            (profile_id, relationship["id"], scope_type, scope_id),
        ).fetchone()
        if scope is None:
            scope_identifier, _ = _identity()
            conn.execute(
                """INSERT INTO communication_endpoint_scopes
                   (id, profile_id, relationship_id, scope_type, scope_id, starts_on, ends_on, status)
                   VALUES (?, ?, ?, ?, ?, ?, NULL, 'active')""",
                (
                    scope_identifier, profile_id, relationship["id"], scope_type,
                    scope_id, relationship["starts_on"],
                ),
            )

        consent = conn.execute(
            """SELECT * FROM communication_scoped_consents
               WHERE endpoint_id = ? AND purpose = ? AND scope_type = ?
                 AND scope_id = ? AND channel = ?""",
            (endpoint_id, purpose, scope_type, scope_id, channel),
        ).fetchone()
        if consent is None:
            if not active:
                raise ValueError("cannot revoke scoped consent before grant")
            consent_id, granted_at = _identity()
            conn.execute(
                """INSERT INTO communication_scoped_consents
                   (id, profile_id, endpoint_id, purpose, scope_type, scope_id, channel,
                    status, evidence, granted_at, revoked_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    consent_id, profile_id, endpoint_id, purpose, scope_type, scope_id,
                    channel, status, evidence, granted_at, None if active else now,
                ),
            )
        else:
            if consent["profile_id"] != profile_id:
                raise ValueError("scoped consent belongs to another communication profile")
            consent_id = consent["id"]
            conn.execute(
                """UPDATE communication_scoped_consents
                   SET status = ?, revoked_at = ? WHERE id = ?""",
                (status, None if active else now, consent_id),
            )

        event_id, created_at = _identity()
        conn.execute(
            """INSERT INTO communication_scoped_consent_events
               (id, consent_id, profile_id, endpoint_id, purpose, scope_type, scope_id,
                channel, status, evidence, actor_person_id, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                event_id, consent_id, profile_id, endpoint_id, purpose, scope_type,
                scope_id, channel, status, evidence, actor_person_id, created_at,
            ),
        )
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    return dict(conn.execute(
        "SELECT * FROM communication_scoped_consents WHERE id = ?", (consent_id,),
    ).fetchone())


def has_scoped_consent(
    conn: sqlite3.Connection, profile_id: str, endpoint_id: str, purpose: str,
    scope_type: str, scope_id: str, channel: str = "whatsapp",
) -> bool:
    """Return consent only through its active tenant authority chain."""
    if purpose not in COMMUNICATION_PURPOSES or scope_type not in COMMUNICATION_SCOPES:
        return False
    if channel not in COMMUNICATION_CHANNELS:
        return False
    _relation, relationship_column = _SCOPE_RELATIONS[scope_type]
    return conn.execute(
        """SELECT 1
           FROM communication_scoped_consents consent
           JOIN communication_profiles profile
             ON profile.id = consent.profile_id AND profile.status = 'active'
           JOIN customer_portals portal
             ON portal.id = profile.portal_id AND portal.status = 'active'
           JOIN portal_memberships membership
             ON membership.portal_id = profile.portal_id
            AND membership.person_id = profile.person_id
            AND membership.membership_status = 'active'
           JOIN communication_endpoints endpoint
             ON endpoint.id = consent.endpoint_id
            AND endpoint.person_id = profile.person_id
            AND endpoint.status = 'active'
           JOIN communication_endpoint_verifications verification
             ON verification.profile_id = profile.id
            AND verification.endpoint_id = endpoint.id
            AND verification.status = 'active'
           JOIN communication_endpoint_scopes scope
             ON scope.profile_id = profile.id
            AND scope.scope_type = consent.scope_type
            AND scope.scope_id = consent.scope_id
            AND scope.status = 'active'
           JOIN person_operating_relationships relationship
             ON relationship.id = scope.relationship_id
            AND relationship.person_id = profile.person_id
            AND relationship.scope_type = scope.scope_type
            AND relationship.{0} = scope.scope_id
            AND relationship.status = 'active'
           WHERE consent.profile_id = ? AND consent.endpoint_id = ?
             AND consent.purpose = ? AND consent.scope_type = ? AND consent.scope_id = ?
             AND consent.channel = ? AND consent.status = 'active'""".format(
            relationship_column
        ),
        (profile_id, endpoint_id, purpose, scope_type, scope_id, channel),
    ).fetchone() is not None


def profile_for_endpoint(
    conn: sqlite3.Connection, provider: str, address: str, portal_id: str,
) -> Optional[Dict[str, Any]]:
    normalized_address = _normalize_e164(address)
    row = conn.execute(
        """SELECT profile.*
           FROM communication_profiles profile
           JOIN communication_endpoint_verifications verification
             ON verification.profile_id = profile.id AND verification.status = 'active'
           JOIN communication_endpoints endpoint
             ON endpoint.id = verification.endpoint_id AND endpoint.status = 'active'
           WHERE endpoint.provider = ? AND endpoint.address = ?
             AND profile.portal_id = ? AND profile.status = 'active'""",
        (provider, normalized_address, portal_id),
    ).fetchone()
    return dict(row) if row is not None else None


def set_consent(conn: sqlite3.Connection, endpoint_id: str, purpose: str, active: bool, evidence: str, actor_id: Optional[str] = None) -> Dict[str, Any]:
    if conn.execute("SELECT 1 FROM communication_endpoints WHERE id = ?", (endpoint_id,)).fetchone() is None:
        raise ValueError("communication endpoint does not exist")
    row = conn.execute("SELECT * FROM communication_consents WHERE endpoint_id = ? AND purpose = ?", (endpoint_id, purpose)).fetchone()
    now = datetime.now(timezone.utc).isoformat()
    if actor_id is not None and conn.execute("SELECT 1 FROM people WHERE id = ?", (actor_id,)).fetchone() is None:
        raise ValueError("consent actor does not exist")
    if row is None:
        identifier, _ = _identity()
        conn.execute("INSERT INTO communication_consents VALUES (?, ?, ?, ?, ?, ?, ?)", (identifier, endpoint_id, purpose, 'active' if active else 'revoked', now, None if active else now, evidence))
    else:
        conn.execute("UPDATE communication_consents SET status = ?, granted_at = ?, revoked_at = ?, evidence = ? WHERE id = ?", ('active' if active else 'revoked', now if active else row['granted_at'], None if active else now, evidence, row['id']))
    conn.commit()
    identifier, created_at = _identity()
    conn.execute("INSERT INTO communication_consent_events VALUES (?, ?, ?, ?, ?, ?, ?)", (identifier, endpoint_id, purpose, 'active' if active else 'revoked', actor_id, evidence, created_at))
    conn.commit()
    return dict(conn.execute("SELECT * FROM communication_consents WHERE endpoint_id = ? AND purpose = ?", (endpoint_id, purpose)).fetchone())


def has_active_consent(conn: sqlite3.Connection, endpoint_id: str, purpose: str) -> bool:
    return conn.execute("SELECT 1 FROM communication_consents WHERE endpoint_id = ? AND purpose = ? AND status = 'active'", (endpoint_id, purpose)).fetchone() is not None


def create_template(conn: sqlite3.Connection, template_key: str, version: int, locale: str, purpose: str, body: str, owner_id: str, provider_template_id: Optional[str] = None, provider_approval_state: str = "not_required", status: str = 'draft') -> Dict[str, Any]:
    if conn.execute("SELECT 1 FROM people WHERE id = ?", (owner_id,)).fetchone() is None:
        raise ValueError("template owner does not exist")
    identifier, created_at = _identity()
    conn.execute("INSERT INTO communication_templates (id, template_key, version, locale, purpose, body, status, owner_id, provider_template_id, provider_approval_state, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (identifier, template_key, version, locale, purpose, body, status, owner_id, provider_template_id, provider_approval_state, created_at))
    conn.commit()
    return dict(conn.execute("SELECT * FROM communication_templates WHERE id = ?", (identifier,)).fetchone())


def publish_template(conn: sqlite3.Connection, template_id: str, publisher_id: str) -> Dict[str, Any]:
    if conn.execute("SELECT 1 FROM people WHERE id = ?", (publisher_id,)).fetchone() is None:
        raise ValueError("template publisher does not exist")
    row = conn.execute("SELECT * FROM communication_templates WHERE id = ?", (template_id,)).fetchone()
    if row is None or row["status"] != "draft":
        raise ValueError("draft communication template not found")
    conn.execute("UPDATE communication_templates SET status = 'published' WHERE id = ?", (template_id,))
    conn.commit()
    return dict(conn.execute("SELECT * FROM communication_templates WHERE id = ?", (template_id,)).fetchone())


def create_prompt(conn: sqlite3.Connection, work_item_id: str, allocation_id: str, endpoint_id: str, template_id: str, initiated_by: str, idempotency_key: str) -> Tuple[Dict[str, Any], bool]:
    existing = conn.execute("SELECT * FROM communication_prompts WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
    if existing is not None:
        return dict(existing), False
    logical_action_key = "work_prompt:{0}:{1}:{2}".format(work_item_id, endpoint_id, template_id)
    logical = conn.execute("SELECT * FROM communication_prompts WHERE logical_action_key = ?", (logical_action_key,)).fetchone()
    if logical is not None:
        return dict(logical), False
    identifier, now = _identity()
    conn.execute("INSERT INTO communication_prompts (id, work_item_id, allocation_id, endpoint_id, template_id, initiated_by_person_id, idempotency_key, logical_action_key, provider_message_id, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, 'pending', ?, ?)", (identifier, work_item_id, allocation_id, endpoint_id, template_id, initiated_by, idempotency_key, logical_action_key, now, now))
    conn.commit()
    return dict(conn.execute("SELECT * FROM communication_prompts WHERE id = ?", (identifier,)).fetchone()), True


def update_prompt(conn: sqlite3.Connection, prompt_id: str, status: str, provider_message_id: Optional[str] = None) -> Dict[str, Any]:
    row = conn.execute("SELECT status FROM communication_prompts WHERE id = ?", (prompt_id,)).fetchone()
    allowed = {
        "pending": {"accepted", "scheduled", "delivered", "failed", "unknown"},
        "accepted": {"scheduled", "delivered", "failed", "unknown", "responded", "no_response"},
        "scheduled": {"delivered", "failed", "unknown", "responded", "no_response"},
        "delivered": {"failed", "unknown", "responded", "no_response"},
        # Unknown means an API response was interrupted or the provider could
        # not currently identify the message; a later webhook/status lookup can
        # safely resolve it without sending another message.
        "unknown": {"accepted", "scheduled", "delivered", "failed", "responded", "no_response"},
    }
    if row is None or status not in allowed.get(row["status"], set()):
        raise ValueError("invalid communication prompt transition")
    now = datetime.now(timezone.utc).isoformat()
    if provider_message_id is None:
        conn.execute("UPDATE communication_prompts SET status = ?, updated_at = ? WHERE id = ?", (status, now, prompt_id))
    else:
        conn.execute("UPDATE communication_prompts SET status = ?, provider_message_id = ?, updated_at = ? WHERE id = ?", (status, provider_message_id, now, prompt_id))
    conn.commit()
    return dict(conn.execute("SELECT * FROM communication_prompts WHERE id = ?", (prompt_id,)).fetchone())


def create_delivery_attempt(conn: sqlite3.Connection, prompt_id: str, status: str, provider_message_id: Optional[str] = None, error_summary: Optional[str] = None) -> None:
    attempt = conn.execute("SELECT count(*) FROM communication_deliveries WHERE prompt_id = ?", (prompt_id,)).fetchone()[0] + 1
    identifier, created_at = _identity()
    conn.execute("INSERT INTO communication_deliveries VALUES (?, ?, ?, ?, ?, ?, ?)", (identifier, prompt_id, attempt, status, provider_message_id, error_summary, created_at))
    conn.commit()


def create_reconciliation(
    conn: sqlite3.Connection, prompt_id: str, outcome: str, provider_message_id: Optional[str] = None,
    provider_status: Optional[str] = None, provider_error_code: Optional[int] = None,
) -> None:
    latest = conn.execute(
        "SELECT provider_message_id, provider_status, provider_error_code, outcome FROM communication_reconciliations "
        "WHERE prompt_id = ? ORDER BY created_at DESC LIMIT 1",
        (prompt_id,),
    ).fetchone()
    if latest is not None and (
        latest["provider_message_id"], latest["provider_status"], latest["provider_error_code"], latest["outcome"]
    ) == (provider_message_id, provider_status, provider_error_code, outcome):
        return
    identifier, created_at = _identity()
    conn.execute(
        "INSERT INTO communication_reconciliations VALUES (?, ?, ?, ?, ?, ?, ?)",
        (identifier, prompt_id, provider_message_id, provider_status, provider_error_code, outcome, created_at),
    )
    conn.commit()


def prompts_requiring_reconciliation(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """SELECT prompt.*, (
                SELECT delivery.status FROM communication_deliveries delivery
                WHERE delivery.prompt_id = prompt.id ORDER BY delivery.attempt DESC LIMIT 1
            ) AS latest_delivery_status
            FROM communication_prompts prompt
            WHERE prompt.status = 'unknown'
               OR (prompt.status = 'pending' AND EXISTS (
                   SELECT 1 FROM communication_deliveries delivery
                   WHERE delivery.prompt_id = prompt.id AND delivery.status = 'attempting'
               ))
            ORDER BY prompt.updated_at"""
    ).fetchall()
    return [dict(row) for row in rows]


def has_unknown_delivery_attempt(conn: sqlite3.Connection, prompt_id: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM communication_deliveries WHERE prompt_id = ? AND status = 'unknown'", (prompt_id,)
    ).fetchone() is not None


def create_outbox_entry(
    conn: sqlite3.Connection, interaction_run_id: str, legacy_prompt_id: Optional[str] = None,
    *, commit: bool = True,
) -> Tuple[Dict[str, Any], bool]:
    """Durably reserve one logical interaction before any provider call.

    The outbox deliberately contains correlation IDs and lifecycle state only.
    Contacts, provider request bodies, template parameters, and raw context
    tokens are assembled transiently at dispatch time and are never retained
    here.
    """
    identifier, now = _identity()
    cursor = conn.execute(
        """INSERT OR IGNORE INTO communication_outbox
           (id, interaction_run_id, legacy_prompt_id, provider_message_id, status, policy_code, created_at, updated_at)
           VALUES (?, ?, ?, NULL, 'pending', NULL, ?, ?)""",
        (identifier, interaction_run_id, legacy_prompt_id, now, now),
    )
    # Both sqlite3 and the private Postgres cursor expose the affected row
    # count. Do not use SQLite's SELECT changes(), which is not portable.
    created = cursor.rowcount == 1
    if commit:
        conn.commit()
    entry = outbox_entry(conn, interaction_run_id)
    if entry is None:
        raise RuntimeError("communication outbox entry was not created")
    return entry, created


def outbox_entry(conn: sqlite3.Connection, interaction_run_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM communication_outbox WHERE interaction_run_id = ?", (interaction_run_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def update_outbox_entry(
    conn: sqlite3.Connection,
    interaction_run_id: str,
    status: str,
    *,
    provider_message_id: Optional[str] = None,
    policy_code: Optional[str] = None,
) -> Dict[str, Any]:
    """Advance an outbox entry without allowing a second send lifecycle."""
    row = conn.execute(
        "SELECT * FROM communication_outbox WHERE interaction_run_id = ?", (interaction_run_id,),
    ).fetchone()
    if row is None:
        raise ValueError("communication outbox entry does not exist")
    if status == "suppressed" and row["final_send_reserved_at"] is not None:
        raise ValueError("outbox send is already reserved")
    allowed = {
        "pending": {"dispatching", "suppressed"},
        "dispatching": {"dispatched", "failed", "unknown", "suppressed"},
        "unknown": {"dispatched", "failed"},
        "dispatched": {"dispatched"},
        "failed": {"failed"},
        "suppressed": {"suppressed"},
    }
    if status not in allowed.get(row["status"], set()):
        raise ValueError("invalid communication outbox transition")
    if provider_message_id is not None and row["provider_message_id"] not in (None, provider_message_id):
        raise ValueError("outbox interaction is already bound to another provider message")
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """UPDATE communication_outbox
           SET status = ?, provider_message_id = COALESCE(?, provider_message_id),
               policy_code = COALESCE(?, policy_code), updated_at = ?
           WHERE interaction_run_id = ?""",
        (status, provider_message_id, policy_code, now, interaction_run_id),
    )
    conn.commit()
    updated = outbox_entry(conn, interaction_run_id)
    if updated is None:
        raise RuntimeError("communication outbox entry disappeared")
    return updated


def claim_outbox_dispatch(conn: sqlite3.Connection, interaction_run_id: str) -> bool:
    """Atomically claim a pending send; only the successful worker may call out."""
    now = datetime.now(timezone.utc).isoformat()
    cursor = conn.execute(
        """UPDATE communication_outbox SET status = 'dispatching', updated_at = ?
           WHERE interaction_run_id = ? AND status = 'pending'""",
        (now, interaction_run_id),
    )
    conn.commit()
    return cursor.rowcount == 1


def claim_outbox_final_send(conn: sqlite3.Connection, interaction_run_id: str) -> bool:
    """Durably reserve the one provider attempt after all mutable policy checks.

    A matching opt-out uses the opposite conditional transition: it can only
    suppress an entry while this marker is NULL.  The two updates serialize in
    the database, establishing a truthful committed order without holding a
    transaction open around provider I/O.
    """
    now = datetime.now(timezone.utc).isoformat()
    cursor = conn.execute(
        """UPDATE communication_outbox
           SET final_send_reserved_at = ?, updated_at = ?
           WHERE interaction_run_id = ? AND status = 'dispatching'
             AND final_send_reserved_at IS NULL""",
        (now, now, interaction_run_id),
    )
    conn.commit()
    return cursor.rowcount == 1


def suppress_outbox_if_unreserved(
    conn: sqlite3.Connection, interaction_run_id: str, policy_code: str, *, commit: bool = True,
) -> bool:
    """Suppress a future dispatch only if its provider attempt is not reserved."""
    now = datetime.now(timezone.utc).isoformat()
    cursor = conn.execute(
        """UPDATE communication_outbox
           SET status = 'suppressed', policy_code = COALESCE(?, policy_code), updated_at = ?
           WHERE interaction_run_id = ? AND status IN ('pending', 'dispatching')
             AND final_send_reserved_at IS NULL""",
        (policy_code, now, interaction_run_id),
    )
    if commit:
        conn.commit()
    return cursor.rowcount == 1


def outbox_requiring_reconciliation(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """SELECT * FROM communication_outbox
           WHERE status IN ('dispatching', 'unknown')
           ORDER BY updated_at""",
    ).fetchall()
    return [dict(row) for row in rows]


def workflow_dispatch_count(
    conn: sqlite3.Connection, profile_id: str, workflow_version_id: str, weekly_window: str,
) -> int:
    row = conn.execute(
        """SELECT COUNT(*) AS count
           FROM communication_outbox outbox
           JOIN communication_interaction_runs interaction
             ON interaction.id = outbox.interaction_run_id
           LEFT JOIN communication_workflow_runs direct_run
             ON direct_run.interaction_run_id = interaction.id
           LEFT JOIN communication_workflow_run_steps step
             ON step.interaction_run_id = interaction.id
           LEFT JOIN communication_workflow_runs parent_run
             ON parent_run.id = step.workflow_run_id
           WHERE COALESCE(direct_run.profile_id, parent_run.profile_id) = ?
             AND COALESCE(direct_run.workflow_version_id, parent_run.workflow_version_id) = ?
             AND COALESCE(direct_run.weekly_window, parent_run.weekly_window) = ?
             AND outbox.status = 'dispatched'""",
        (profile_id, workflow_version_id, weekly_window),
    ).fetchone()
    return int(row["count"])


def quarantine(conn: sqlite3.Connection, provider: str, reason: str, payload: bytes) -> None:
    identifier, created_at = _identity()
    fingerprint = hashlib.sha256(payload).hexdigest()
    conn.execute("INSERT INTO communication_quarantines VALUES (?, ?, ?, ?, ?)", (identifier, provider, reason[:200], fingerprint, created_at))
    conn.commit()


def pending_receipts(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    return [dict(row) for row in conn.execute("SELECT * FROM communication_receipts WHERE status IN ('queued', 'retryable') ORDER BY updated_at").fetchall()]


def release_expired_receipt_claims(conn: sqlite3.Connection, now: str) -> None:
    """Make work from a crashed worker recoverable after its bounded lease."""
    conn.execute(
        "UPDATE communication_receipts SET status = 'retryable', claim_token = NULL, lease_expires_at = NULL, "
        "last_error = 'processing lease expired', updated_at = ? "
        "WHERE status = 'processing' AND (lease_expires_at IS NULL OR lease_expires_at <= ?)",
        (now, now),
    )
    conn.commit()


def claim_receipt(conn: sqlite3.Connection, event_id: str, lease_expires_at: str) -> Optional[str]:
    """Atomically claim a queued receipt so concurrent workers cannot replay it."""
    token = str(uuid.uuid4())
    cursor = conn.execute(
        "UPDATE communication_receipts SET status = 'processing', attempts = attempts + 1, last_error = NULL, "
        "claim_token = ?, lease_expires_at = ?, updated_at = ? "
        "WHERE event_id = ? AND status IN ('queued', 'retryable')",
        (token, lease_expires_at, datetime.now(timezone.utc).isoformat(), event_id),
    )
    conn.commit()
    return token if cursor.rowcount == 1 else None


def complete_receipt(conn: sqlite3.Connection, event_id: str, claim_token: str) -> bool:
    cursor = conn.execute(
        "UPDATE communication_receipts SET status = 'processed', last_error = NULL, claim_token = NULL, lease_expires_at = NULL, updated_at = ? "
        "WHERE event_id = ? AND status = 'processing' AND claim_token = ?",
        (datetime.now(timezone.utc).isoformat(), event_id, claim_token),
    )
    conn.commit()
    return cursor.rowcount == 1


def retry_receipt(conn: sqlite3.Connection, event_id: str, claim_token: str, error: str) -> bool:
    cursor = conn.execute(
        "UPDATE communication_receipts SET status = 'retryable', last_error = ?, claim_token = NULL, lease_expires_at = NULL, updated_at = ? "
        "WHERE event_id = ? AND status = 'processing' AND claim_token = ?",
        (error[:200], datetime.now(timezone.utc).isoformat(), event_id, claim_token),
    )
    conn.commit()
    return cursor.rowcount == 1


def quarantine_receipt(conn: sqlite3.Connection, event_id: str, claim_token: str, ciphertext: str, error: str) -> bool:
    """Stop replay of an unreadable protected receipt without exposing it."""
    now = datetime.now(timezone.utc).isoformat()
    identifier, created_at = _identity()
    cursor = conn.execute(
        "UPDATE communication_receipts SET status = 'quarantined', last_error = ?, claim_token = NULL, lease_expires_at = NULL, updated_at = ? "
        "WHERE event_id = ? AND status = 'processing' AND claim_token = ?",
        (error[:200], now, event_id, claim_token),
    )
    if cursor.rowcount != 1:
        conn.commit()
        return False
    conn.execute("UPDATE communication_events SET status = 'quarantined' WHERE id = ?", (event_id,))
    conn.execute(
        "INSERT INTO communication_quarantines VALUES (?, ?, ?, ?, ?)",
        (identifier, "loopmessage", error[:200], hashlib.sha256(ciphertext.encode("utf-8")).hexdigest(), created_at),
    )
    conn.commit()
    return True


def find_endpoint(conn: sqlite3.Connection, provider: str, address: str) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT * FROM communication_endpoints WHERE provider = ? AND address = ? AND status = 'active'", (provider, address)).fetchone()
    return dict(row) if row is not None else None


def record_event_with_receipt(
    conn: sqlite3.Connection, provider: str, event_id: str, message_id: str, event_type: str,
    contact: str, endpoint_id: Optional[str], envelope: Dict[str, Any], ciphertext: str,
) -> Tuple[Dict[str, Any], bool]:
    """Persist the redacted event and protected replay receipt before an HTTP ACK."""
    identifier, received_at = _identity()
    fingerprint = hashlib.sha256((provider + ":" + contact).encode("utf-8")).hexdigest()
    encoded_envelope = _json(envelope)
    now = datetime.now(timezone.utc).isoformat()
    conn.execute("BEGIN IMMEDIATE")
    try:
        inserted = conn.execute(
            """INSERT INTO communication_events
               (id, provider, provider_event_id, provider_message_id, event_type,
                contact_fingerprint, endpoint_id, envelope_json, status, received_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'received', ?)
               ON CONFLICT(provider, provider_event_id) DO NOTHING
               RETURNING *""",
            (
                identifier, provider, event_id, message_id or None, event_type,
                fingerprint, endpoint_id, encoded_envelope, received_at,
            ),
        ).fetchone()
        if inserted is not None:
            stored = dict(inserted)
            created = True
        else:
            stored_row = conn.execute(
                "SELECT * FROM communication_events WHERE provider = ? AND provider_event_id = ?", (provider, event_id)
            ).fetchone()
            if stored_row is None:
                raise RuntimeError("conflicted communication event was not found")
            stored = dict(stored_row)
            created = False
        conn.execute(
            "INSERT OR IGNORE INTO communication_receipts "
            "(event_id, ciphertext, status, attempts, last_error, claim_token, lease_expires_at, updated_at) "
            "VALUES (?, ?, 'queued', 0, NULL, NULL, NULL, ?)",
            (stored["id"], ciphertext, now),
        )
        # Replays wake retryable work, or a demonstrably expired lease.  They
        # must not steal a healthy worker's active claim.
        conn.execute(
            "UPDATE communication_receipts SET status = 'queued', claim_token = NULL, lease_expires_at = NULL, updated_at = ? "
            "WHERE event_id = ? AND (status = 'retryable' OR (status = 'processing' AND (lease_expires_at IS NULL OR lease_expires_at <= ?)))",
            (now, stored["id"], now),
        )
        conn.commit()
        return stored, created
    except Exception:
        conn.rollback()
        raise


def update_event_status(conn: sqlite3.Connection, event_id: str, status: str) -> None:
    conn.execute("UPDATE communication_events SET status = ? WHERE id = ?", (status, event_id))
    conn.commit()


def record_provider_health(
    conn: sqlite3.Connection,
    provider: str,
    *,
    sender_found: bool,
    sender_active: bool,
    whatsapp_state: str,
    checked_at: Optional[str] = None,
    sender_fingerprint: Optional[str] = None,
) -> None:
    """Store the worker's content-free sender evidence, replacing only its snapshot."""
    if not isinstance(provider, str) or not provider or len(provider) > 100:
        raise ValueError("provider health provider is invalid")
    if not isinstance(sender_found, bool) or not isinstance(sender_active, bool):
        raise ValueError("provider health sender evidence is invalid")
    if sender_active and not sender_found:
        raise ValueError("active provider sender must be found")
    if whatsapp_state not in {"active", "degradation", "outage", "unknown"}:
        raise ValueError("provider health WhatsApp state is invalid")
    if sender_fingerprint is not None and (
        not isinstance(sender_fingerprint, str)
        or re.fullmatch(r"[0-9a-f]{64}", sender_fingerprint) is None
    ):
        raise ValueError("provider health sender fingerprint is invalid")
    observed_at = checked_at or datetime.now(timezone.utc).isoformat()
    conn.execute(
        """INSERT INTO communication_provider_health
           (provider, sender_found, sender_active, whatsapp_state, sender_fingerprint, checked_at)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(provider) DO UPDATE SET
             sender_found = excluded.sender_found,
             sender_active = excluded.sender_active,
             whatsapp_state = excluded.whatsapp_state,
             sender_fingerprint = excluded.sender_fingerprint,
             checked_at = excluded.checked_at""",
        (provider, int(sender_found), int(sender_active), whatsapp_state, sender_fingerprint, observed_at),
    )
    conn.commit()


def provider_health(conn: sqlite3.Connection, provider: str) -> Optional[Dict[str, Any]]:
    """Return only content-free provider evidence suitable for readiness reduction."""
    row = conn.execute(
        """SELECT provider, sender_found, sender_active, whatsapp_state, sender_fingerprint, checked_at
           FROM communication_provider_health WHERE provider = ?""",
        (provider,),
    ).fetchone()
    if row is None:
        return None
    return {
        "provider": row["provider"],
        "sender_found": bool(row["sender_found"]),
        "sender_active": bool(row["sender_active"]),
        "whatsapp_state": row["whatsapp_state"],
        "sender_fingerprint": row["sender_fingerprint"],
        "checked_at": row["checked_at"],
    }


def find_prompt_for_message(conn: sqlite3.Connection, provider_message_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT * FROM communication_prompts WHERE provider_message_id = ?", (provider_message_id,)).fetchone()
    return dict(row) if row is not None else None


def find_prompt_for_passthrough(conn: sqlite3.Connection, passthrough: Optional[str], provider: str, contact: str) -> Optional[Dict[str, Any]]:
    if not passthrough:
        return None
    row = conn.execute(
        """SELECT prompt.* FROM communication_prompts prompt
            JOIN communication_endpoints endpoint ON endpoint.id = prompt.endpoint_id
            WHERE prompt.id = ? AND endpoint.provider = ? AND endpoint.address = ?""",
        (passthrough, provider, contact),
    ).fetchone()
    return dict(row) if row is not None else None


def single_open_prompt(conn: sqlite3.Connection, endpoint_id: str) -> Optional[Dict[str, Any]]:
    rows = conn.execute("SELECT * FROM communication_prompts WHERE endpoint_id = ? AND status IN ('accepted', 'delivered') ORDER BY created_at", (endpoint_id,)).fetchall()
    return dict(rows[0]) if len(rows) == 1 else None


def attachment_reference(event_id: str, source_url: str) -> str:
    return hashlib.sha256((event_id + ":" + source_url).encode("utf-8")).hexdigest()


def add_attachment(conn: sqlite3.Connection, event_id: str, source_url: str, media_type: str) -> Dict[str, Any]:
    reference = attachment_reference(event_id, source_url)
    existing = conn.execute("SELECT * FROM communication_attachments WHERE event_id = ? AND source_reference = ?", (event_id, reference)).fetchone()
    if existing is not None:
        return dict(existing)
    identifier, created_at = _identity()
    conn.execute(
        "INSERT INTO communication_attachments (id, event_id, source_reference, media_type, status, attempts, last_attempt_at, last_error, created_at) "
        "VALUES (?, ?, ?, ?, 'unavailable', 0, NULL, NULL, ?)",
        (identifier, event_id, reference, media_type, created_at),
    )
    conn.commit()
    return dict(conn.execute("SELECT * FROM communication_attachments WHERE id = ?", (identifier,)).fetchone())


def attachments_needing_retention(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """SELECT attachment.*, receipt.ciphertext
            FROM communication_attachments attachment
            JOIN communication_receipts receipt ON receipt.event_id = attachment.event_id
            WHERE attachment.status = 'unavailable' AND receipt.status = 'processed'
            ORDER BY attachment.created_at"""
    ).fetchall()
    return [dict(row) for row in rows]


def record_attachment_attempt(conn: sqlite3.Connection, attachment_id: str, error: Optional[str] = None, failed: bool = False) -> None:
    conn.execute(
        "UPDATE communication_attachments SET attempts = attempts + 1, last_attempt_at = ?, last_error = ?, status = ? WHERE id = ?",
        (datetime.now(timezone.utc).isoformat(), error[:200] if error else None, "failed" if failed else "unavailable", attachment_id),
    )
    conn.commit()


def link_retained_evidence(conn: sqlite3.Connection, attachment_id: str, evidence_artifact_id: str) -> None:
    attachment = conn.execute("SELECT 1 FROM communication_attachments WHERE id = ?", (attachment_id,)).fetchone()
    artifact = conn.execute("SELECT 1 FROM evidence_artifacts WHERE id = ?", (evidence_artifact_id,)).fetchone()
    if attachment is None or artifact is None:
        raise ValueError("communication attachment and retained evidence are required")
    conn.execute("INSERT OR IGNORE INTO communication_evidence_links VALUES (?, ?, ?)", (attachment_id, evidence_artifact_id, datetime.now(timezone.utc).isoformat()))
    conn.execute("UPDATE communication_attachments SET status = 'retained' WHERE id = ?", (attachment_id,))
    conn.commit()


def evidence_is_linked_to_event(conn: sqlite3.Connection, event_id: str, evidence_artifact_id: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM communication_evidence_links link "
        "JOIN communication_attachments attachment ON attachment.id = link.attachment_id "
        "WHERE attachment.event_id = ? AND link.evidence_artifact_id = ? AND attachment.status = 'retained'",
        (event_id, evidence_artifact_id),
    ).fetchone() is not None


def create_interpretation_job(
    conn: sqlite3.Connection, event_id: str, interaction_run_id: Optional[str],
    reflection_id: Optional[str], profile_id: str, endpoint_id: str,
    allocation_id: str, actor_person_id: str,
) -> Dict[str, Any]:
    """Create one replay-safe, review-first interpretation job for an event.

    The caller must supply established relational context.  This helper does
    not derive person or farm scope from contact data and never creates a
    candidate, signal, exception, or reflection event.
    """
    _validate_interpretation_job_context(
        conn, event_id, interaction_run_id, reflection_id, profile_id, endpoint_id,
        allocation_id, actor_person_id,
    )
    existing = interpretation_for_event(conn, event_id)
    if existing is not None:
        return existing
    identifier, now = _identity()
    try:
        conn.execute(
            """INSERT INTO communication_interpretations
               (id, event_id, interaction_run_id, reflection_id, profile_id, endpoint_id,
                allocation_id, actor_person_id, interpreter_version, model, evidence_refs_json,
                evidence_digest, input_digest, output_digest, draft_json, status,
                claim_token, claim_expires_at, attempt_started_at, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, '[]', NULL, NULL, NULL,
                       NULL, 'pending', NULL, NULL, NULL, ?, ?)""",
            (identifier, event_id, interaction_run_id, reflection_id, profile_id,
             endpoint_id, allocation_id, actor_person_id, now, now),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        existing = interpretation_for_event(conn, event_id)
        if existing is None:
            raise
        return existing
    return interpretation_for_event(conn, event_id)  # type: ignore[return-value]


def _validate_interpretation_job_context(
    conn: sqlite3.Connection, event_id: str, interaction_run_id: Optional[str],
    reflection_id: Optional[str], profile_id: str, endpoint_id: str,
    allocation_id: str, actor_person_id: str,
) -> None:
    """Reject every cross-wired or no-longer-authorized interpretation job.

    A job is either an exact reflection response (both interaction and
    reflection references) or a uniquely scoped unprompted observation
    (neither reference).  The captured IDs are an audit record, never a way to
    bypass the current endpoint and allocation authority checks.
    """
    if (interaction_run_id is None) != (reflection_id is None):
        raise ValueError("interpretation job requires paired interaction and reflection context")
    row = conn.execute(
        """SELECT event.provider, event.endpoint_id AS event_endpoint_id,
                  endpoint.address, endpoint.person_id AS endpoint_person_id,
                  profile.portal_id, profile.person_id AS profile_person_id
           FROM communication_events event
           JOIN communication_endpoints endpoint ON endpoint.id = ?
           JOIN communication_profiles profile ON profile.id = ?
           WHERE event.id = ?""",
        (endpoint_id, profile_id, event_id),
    ).fetchone()
    if row is None or row["event_endpoint_id"] != endpoint_id:
        raise ValueError("interpretation event endpoint context is invalid")
    if row["endpoint_person_id"] != actor_person_id or row["profile_person_id"] != actor_person_id:
        raise ValueError("interpretation profile and endpoint ownership must match actor")
    if conn.execute("SELECT 1 FROM crop_allocations WHERE id = ?", (allocation_id,)).fetchone() is None:
        raise ValueError("interpretation allocation does not exist")

    if interaction_run_id is not None:
        bound = conn.execute(
            """SELECT interaction.profile_id, interaction.endpoint_id, interaction.allocation_id,
                      interaction.status AS interaction_status, interaction.expires_at,
                      reflection.workflow_run_id, reflection.status AS reflection_status,
                      workflow.interaction_run_id,
                      reflection.profile_id AS reflection_profile_id,
                      reflection.allocation_id AS reflection_allocation_id
               FROM communication_interaction_runs interaction
               JOIN communication_farm_reflections reflection ON reflection.id = ?
               JOIN communication_workflow_runs workflow ON workflow.id = reflection.workflow_run_id
               WHERE interaction.id = ?""",
            (reflection_id, interaction_run_id),
        ).fetchone()
        if bound is None or any((
            bound["profile_id"] != profile_id,
            bound["endpoint_id"] != endpoint_id,
            bound["allocation_id"] != allocation_id,
            bound["interaction_run_id"] != interaction_run_id,
            bound["reflection_profile_id"] != profile_id,
            bound["reflection_allocation_id"] != allocation_id,
            bound["interaction_status"] not in {"dispatched", "responded"},
            not _future_timestamp(bound["expires_at"]),
            bound["reflection_status"] != "collecting",
        )):
            raise ValueError("interpretation interaction and reflection context is cross-wired")

    # Import locally to keep the identity module independent from persistence.
    from ffl.communications.identity import resolve_communication_endpoint

    resolution = resolve_communication_endpoint(
        conn, row["provider"], row["address"], row["portal_id"],
        allocation_id if interaction_run_id is not None else None,
    )
    allowed = {"eligible_farmer", "eligible_field_worker"}
    valid_scope = resolution.allocation_ids == (allocation_id,)
    if (
        resolution.state not in allowed
        or resolution.person_id != actor_person_id
        or resolution.endpoint_id != endpoint_id
        or not valid_scope
    ):
        raise ValueError("interpretation actor lacks current unique allocation authority")


def interpretation_context_is_current(conn: sqlite3.Connection, job: Dict[str, Any]) -> bool:
    """Revalidate captured relational bindings and live authority for a job."""
    try:
        _validate_interpretation_job_context(
            conn, job["event_id"], job.get("interaction_run_id"), job.get("reflection_id"),
            job["profile_id"], job["endpoint_id"], job["allocation_id"], job["actor_person_id"],
        )
    except (KeyError, TypeError, ValueError):
        return False
    return True


def interpretation_for_event(conn: sqlite3.Connection, event_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM communication_interpretations WHERE event_id = ?", (event_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def pending_interpretation_jobs(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """SELECT interpretation.*, event.provider, event.received_at, endpoint.address,
                  profile.portal_id
           FROM communication_interpretations interpretation
           JOIN communication_events event ON event.id = interpretation.event_id
           JOIN communication_endpoints endpoint ON endpoint.id = interpretation.endpoint_id
           JOIN communication_profiles profile ON profile.id = interpretation.profile_id
           WHERE interpretation.status IN ('pending', 'waiting_for_evidence')
             AND interpretation.claim_token IS NULL
             AND interpretation.attempt_started_at IS NULL
           ORDER BY interpretation.created_at, interpretation.id""",
    ).fetchall()
    return [dict(row) for row in rows]


def claim_interpretation_job(conn: sqlite3.Connection, job_id: str) -> Optional[Dict[str, Any]]:
    """Lease a pending job without adding a mutable processing status.

    The finite public lifecycle stays intact; the private lease merely prevents
    a second worker from crossing the model boundary for the same job.
    """
    token = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    expires = now.timestamp() + 120
    expiry = datetime.fromtimestamp(expires, timezone.utc).isoformat()
    conn.execute("BEGIN IMMEDIATE")
    try:
        changed = conn.execute(
            """UPDATE communication_interpretations
               SET claim_token = ?, claim_expires_at = ?, updated_at = ?
               WHERE id = ? AND status IN ('pending', 'waiting_for_evidence')
                 AND claim_token IS NULL AND attempt_started_at IS NULL""",
            (token, expiry, now.isoformat(), job_id),
        ).rowcount
        if changed != 1:
            conn.commit()
            return None
        row = conn.execute(
            "SELECT * FROM communication_interpretations WHERE id = ? AND claim_token = ?",
            (job_id, token),
        ).fetchone()
        conn.commit()
        return dict(row) if row is not None else None
    except Exception:
        conn.rollback()
        raise


def expire_interpretation_claims(conn: sqlite3.Connection, now: Optional[str] = None) -> int:
    """Fail closed after a crashed lease; model I/O is deliberately single-shot."""
    instant = now or datetime.now(timezone.utc).isoformat()
    changed = conn.execute(
        """UPDATE communication_interpretations
           SET status = 'review_required', claim_token = NULL, claim_expires_at = NULL,
               updated_at = ?
           WHERE status IN ('pending', 'waiting_for_evidence')
             AND claim_token IS NOT NULL
             AND (claim_expires_at IS NULL OR claim_expires_at <= ?)""",
        (instant, instant),
    ).rowcount
    conn.commit()
    return changed


def record_interpretation_attempt(
    conn: sqlite3.Connection, job_id: str, claim_token: str, *, evidence_refs: List[Dict[str, str]],
    evidence_digest: str, input_digest: str, interpreter_version: str, model: str,
) -> bool:
    """Durably fence non-idempotent model I/O before crossing the boundary."""
    now = datetime.now(timezone.utc).isoformat()
    changed = conn.execute(
        """UPDATE communication_interpretations
           SET evidence_refs_json = ?, evidence_digest = ?, input_digest = ?,
               interpreter_version = ?, model = ?, attempt_started_at = ?, updated_at = ?
           WHERE id = ? AND claim_token = ?
             AND status IN ('pending', 'waiting_for_evidence')
             AND attempt_started_at IS NULL""",
        (_json(evidence_refs), evidence_digest, input_digest, interpreter_version, model,
         now, now, job_id, claim_token),
    ).rowcount
    conn.commit()
    return changed == 1


def interpretation_claim_is_current(conn: sqlite3.Connection, job_id: str, claim_token: str) -> bool:
    row = conn.execute(
        """SELECT 1 FROM communication_interpretations
           WHERE id = ? AND claim_token = ?
             AND status IN ('pending', 'waiting_for_evidence')
             AND attempt_started_at IS NOT NULL
             AND claim_expires_at > ?""",
        (job_id, claim_token, datetime.now(timezone.utc).isoformat()),
    ).fetchone()
    return row is not None


def finish_interpretation_job(
    conn: sqlite3.Connection, job_id: str, claim_token: str, *, status: str,
    evidence_refs: List[Dict[str, str]], evidence_digest: Optional[str] = None,
    input_digest: Optional[str] = None, output_digest: Optional[str] = None,
    draft_json: Optional[Dict[str, Any]] = None, interpreter_version: Optional[str] = None,
    model: Optional[str] = None,
) -> bool:
    if status not in {'waiting_for_evidence', 'awaiting_confirmation', 'review_required'}:
        raise ValueError('invalid interpretation completion state')
    now = datetime.now(timezone.utc).isoformat()
    changed = conn.execute(
        """UPDATE communication_interpretations
           SET status = ?,
               evidence_refs_json = CASE
                   WHEN ? = 'review_required' AND attempt_started_at IS NOT NULL THEN evidence_refs_json
                   ELSE ? END,
               evidence_digest = CASE
                   WHEN ? = 'review_required' AND attempt_started_at IS NOT NULL THEN evidence_digest
                   ELSE ? END,
               input_digest = CASE
                   WHEN ? = 'review_required' AND attempt_started_at IS NOT NULL THEN input_digest
                   ELSE ? END,
               output_digest = CASE WHEN ? = 'review_required' THEN NULL ELSE ? END,
               draft_json = CASE WHEN ? = 'review_required' THEN NULL ELSE ? END,
               interpreter_version = CASE
                   WHEN ? = 'review_required' AND attempt_started_at IS NOT NULL THEN interpreter_version
                   ELSE ? END,
               model = CASE
                   WHEN ? = 'review_required' AND attempt_started_at IS NOT NULL THEN model
                   ELSE ? END,
               claim_token = NULL, claim_expires_at = NULL, updated_at = ?
           WHERE id = ? AND claim_token = ? AND status IN ('pending', 'waiting_for_evidence')""",
        (
            status,
            status, _json(evidence_refs),
            status, evidence_digest,
            status, input_digest,
            status, output_digest,
            status, _json(draft_json) if draft_json is not None else None,
            status, interpreter_version,
            status, model,
            now, job_id, claim_token,
        ),
    ).rowcount
    conn.commit()
    return changed == 1


def create_interpretation_confirmation(
    conn: sqlite3.Connection, interpretation_id: str, context_token_hash: str,
) -> Optional[Dict[str, Any]]:
    """Create the one durable outbound confirmation for a valid draft.

    The raw outbound token is intentionally never stored.  A caller must have
    already regenerated it from the private context key and supplied only its
    SHA-256 digest here.
    """
    if not isinstance(context_token_hash, str) or re.fullmatch(r"[0-9a-f]{64}", context_token_hash) is None:
        raise ValueError("interpretation confirmation context digest is invalid")
    existing = interpretation_confirmation(conn, interpretation_id)
    if existing is not None:
        return existing
    interpretation = conn.execute(
        "SELECT status FROM communication_interpretations WHERE id = ?", (interpretation_id,),
    ).fetchone()
    if interpretation is None or interpretation["status"] != "awaiting_confirmation":
        return None
    now = datetime.now(timezone.utc).isoformat()
    try:
        conn.execute(
            """INSERT INTO communication_interpretation_confirmations
               (interpretation_id, context_token_hash, provider_message_id, status,
                final_send_reserved_at, created_at, updated_at)
               VALUES (?, ?, NULL, 'pending', NULL, ?, ?)""",
            (interpretation_id, context_token_hash, now, now),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
    return interpretation_confirmation(conn, interpretation_id)


def interpretation_confirmation(conn: sqlite3.Connection, interpretation_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM communication_interpretation_confirmations WHERE interpretation_id = ?",
        (interpretation_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def awaiting_interpretation_confirmations(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    """Return only drafts that may receive their one outbound confirmation."""
    rows = conn.execute(
        """SELECT interpretation.*, endpoint.address, endpoint.provider,
                  confirmation.status AS confirmation_status,
                  confirmation.context_token_hash, confirmation.provider_message_id
           FROM communication_interpretations interpretation
           JOIN communication_endpoints endpoint ON endpoint.id = interpretation.endpoint_id
           LEFT JOIN communication_interpretation_confirmations confirmation
             ON confirmation.interpretation_id = interpretation.id
           WHERE interpretation.status = 'awaiting_confirmation'
             AND endpoint.status = 'active'
             AND (confirmation.interpretation_id IS NULL OR confirmation.status = 'pending')
           ORDER BY interpretation.created_at, interpretation.id""",
    ).fetchall()
    return [dict(row) for row in rows]


def claim_interpretation_confirmation(
    conn: sqlite3.Connection, interpretation_id: str,
) -> Optional[Dict[str, Any]]:
    """Atomically reserve the irreversible confirmation send exactly once."""
    now = datetime.now(timezone.utc).isoformat()
    conn.execute("BEGIN IMMEDIATE")
    try:
        changed = conn.execute(
            """UPDATE communication_interpretation_confirmations
               SET status = 'dispatching', final_send_reserved_at = ?, updated_at = ?
               WHERE interpretation_id = ? AND status = 'pending'
                 AND EXISTS (
                   SELECT 1 FROM communication_interpretations
                   WHERE id = communication_interpretation_confirmations.interpretation_id
                     AND status = 'awaiting_confirmation'
                 )""",
            (now, now, interpretation_id),
        ).rowcount
        if changed != 1:
            conn.commit()
            return None
        row = conn.execute(
            """SELECT confirmation.*, interpretation.*, endpoint.address
               FROM communication_interpretation_confirmations confirmation
               JOIN communication_interpretations interpretation
                 ON interpretation.id = confirmation.interpretation_id
               JOIN communication_endpoints endpoint ON endpoint.id = interpretation.endpoint_id
               WHERE confirmation.interpretation_id = ? AND confirmation.status = 'dispatching'""",
            (interpretation_id,),
        ).fetchone()
        conn.commit()
        return dict(row) if row is not None else None
    except Exception:
        conn.rollback()
        raise


def finish_interpretation_confirmation(
    conn: sqlite3.Connection, interpretation_id: str, status: str,
    provider_message_id: Optional[str] = None,
) -> bool:
    if status not in {"accepted", "failed", "unknown"}:
        raise ValueError("invalid interpretation confirmation completion state")
    changed = conn.execute(
        """UPDATE communication_interpretation_confirmations
           SET status = ?, provider_message_id = ?, updated_at = ?
           WHERE interpretation_id = ? AND status = 'dispatching'""",
        (status, provider_message_id, datetime.now(timezone.utc).isoformat(), interpretation_id),
    ).rowcount
    conn.commit()
    return changed == 1


def expire_interpretation_confirmation_dispatches(conn: sqlite3.Connection) -> int:
    """Fail closed after a process dies after final-send reservation.

    There is deliberately no time-based resend path.  A later worker only
    records that the reserved send is indeterminate.
    """
    # A live worker can still be waiting on provider I/O.  Only a stale final
    # reservation is abandoned, and abandonment records uncertainty rather
    # than reopening the send.
    cutoff = datetime.now(timezone.utc).timestamp() - 300
    cutoff_at = datetime.fromtimestamp(cutoff, timezone.utc).isoformat()
    changed = conn.execute(
        """UPDATE communication_interpretation_confirmations
           SET status = 'unknown', updated_at = ?
           WHERE status = 'dispatching' AND final_send_reserved_at <= ?""",
        (datetime.now(timezone.utc).isoformat(), cutoff_at),
    ).rowcount
    conn.commit()
    return changed


def single_open_interpretation_confirmation(
    conn: sqlite3.Connection, endpoint_id: str, context_token_hash: Optional[str],
) -> Optional[Dict[str, Any]]:
    """Find one accepted confirmation without treating contact history as proof.

    A supplied token digest must match exactly.  Endpoint-only correlation is
    allowed solely when no token was supplied and exactly one accepted draft is
    open for the endpoint; it never guesses among multiple drafts.
    """
    if context_token_hash is not None and re.fullmatch(r"[0-9a-f]{64}", context_token_hash) is None:
        return None
    query = """SELECT interpretation.*, confirmation.status AS confirmation_status,
                      confirmation.context_token_hash, confirmation.provider_message_id
               FROM communication_interpretation_confirmations confirmation
               JOIN communication_interpretations interpretation
                 ON interpretation.id = confirmation.interpretation_id
               JOIN communication_endpoints endpoint ON endpoint.id = interpretation.endpoint_id
               WHERE interpretation.endpoint_id = ? AND endpoint.status = 'active'
                 AND interpretation.status = 'awaiting_confirmation'
                 AND confirmation.status = 'accepted'"""
    arguments: list[Any] = [endpoint_id]
    if context_token_hash is not None:
        query += " AND confirmation.context_token_hash = ?"
        arguments.append(context_token_hash)
    rows = conn.execute(query, tuple(arguments)).fetchall()
    return dict(rows[0]) if len(rows) == 1 else None


def resolve_interpretation_confirmation(
    conn: sqlite3.Connection, reply_event_id: str, endpoint_id: str,
    context_token_hash: Optional[str], intent: str,
) -> Optional[Dict[str, Any]]:
    """Resolve exact sender intent only after repeating all mutable authority.

    A confirmed draft becomes a normal ``communication_candidates`` review
    row.  This function intentionally has no canonical-record write path.
    """
    if intent not in {"confirm", "decline"}:
        return None
    conn.execute("BEGIN IMMEDIATE")
    try:
        # Recovery and concurrent replays observe the reply-event outcome
        # created by this very transaction; they cannot manufacture another
        # candidate or confirmation transition.
        existing = get_inbound_outcome_for_event(conn, reply_event_id)
        if existing is not None:
            conn.rollback()
            if existing["kind"] == "review_candidate":
                return {"outcome": "submitted", "candidate_id": existing["candidate_id"]}
            if existing["kind"] == "declined":
                return {"outcome": "declined"}
            return None
        # Re-read every mutable authority under the write lock so duplicate
        # replies cannot both submit.  A candidate from before this exact
        # transaction is a hard block, never a reusable confirmation result.
        current = single_open_interpretation_confirmation(conn, endpoint_id, context_token_hash)
        if current is None or not interpretation_context_is_current(conn, current):
            conn.rollback()
            return None
        if get_candidate_for_event(conn, current["event_id"]) is not None:
            conn.rollback()
            return None
        try:
            draft = validated_interpretation_confirmation_draft(conn, current)
        except (TypeError, ValueError, json.JSONDecodeError):
            conn.rollback()
            return None
        now = datetime.now(timezone.utc).isoformat()
        if intent == "decline":
            updated = conn.execute(
                """UPDATE communication_interpretation_confirmations
                   SET status = 'declined', updated_at = ?
                   WHERE interpretation_id = ? AND status = 'accepted'""",
                (now, current["id"]),
            ).rowcount
            if updated != 1:
                conn.rollback()
                return None
            interpretation_updated = conn.execute(
                """UPDATE communication_interpretations SET status = 'declined', updated_at = ?
                   WHERE id = ? AND status = 'awaiting_confirmation'""",
                (now, current["id"]),
            ).rowcount
            if interpretation_updated != 1:
                conn.rollback()
                return None
            conn.execute(
                """INSERT INTO communication_inbound_outcomes
                   (event_id, kind, interaction_run_id, candidate_id, created_at)
                   VALUES (?, 'declined', NULL, NULL, ?)""",
                (reply_event_id, now),
            )
            conn.execute("UPDATE communication_events SET status = 'processed' WHERE id = ?", (reply_event_id,))
            conn.commit()
            return {"outcome": "declined", "interpretation_id": current["id"]}

        candidate_id, created_at = _identity()
        conn.execute(
            """INSERT INTO communication_candidates
               (id, event_id, prompt_id, allocation_id, work_item_id, endpoint_id,
                kind, status, draft_json, accepted_record_type, accepted_record_id,
                reviewed_by_person_id, reviewed_at, created_at)
               VALUES (?, ?, NULL, ?, NULL, ?, 'signal', 'review', ?, NULL, NULL, NULL, NULL, ?)""",
            (
                candidate_id, current["event_id"], current["allocation_id"], endpoint_id,
                _json(_candidate_draft_from_interpretation(conn, current, draft, now)), created_at,
            ),
        )
        updated = conn.execute(
            """UPDATE communication_interpretation_confirmations
               SET status = 'confirmed', updated_at = ?
               WHERE interpretation_id = ? AND status = 'accepted'""",
            (now, current["id"]),
        ).rowcount
        if updated != 1:
            conn.rollback()
            return None
        interpretation_updated = conn.execute(
            """UPDATE communication_interpretations SET status = 'submitted', updated_at = ?
               WHERE id = ? AND status = 'awaiting_confirmation'""",
            (now, current["id"]),
        ).rowcount
        if interpretation_updated != 1:
            conn.rollback()
            return None
        if current.get("interaction_run_id"):
            reflection = conn.execute(
                """SELECT reflection.id FROM communication_farm_reflections reflection
                   JOIN communication_workflow_runs run ON run.id = reflection.workflow_run_id
                   WHERE run.interaction_run_id = ? AND reflection.status = 'collecting'""",
                (current["interaction_run_id"],),
            ).fetchone()
            if reflection is not None:
                conn.execute(
                    """INSERT INTO communication_farm_reflection_events
                       (id, reflection_id, event_id, candidate_id, captured_at)
                       VALUES (?, ?, ?, ?, ?)""",
                    (str(uuid.uuid4()), reflection["id"], current["event_id"], candidate_id, now),
                )
                conn.execute(
                    "UPDATE communication_farm_reflections SET updated_at = ? WHERE id = ? AND status = 'collecting'",
                    (now, reflection["id"]),
                )
        conn.execute(
            """INSERT INTO communication_inbound_outcomes
               (event_id, kind, interaction_run_id, candidate_id, created_at)
               VALUES (?, 'review_candidate', NULL, ?, ?)""",
            (reply_event_id, candidate_id, now),
        )
        conn.execute("UPDATE communication_events SET status = 'review_required' WHERE id = ?", (reply_event_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {"outcome": "submitted", "interpretation_id": current["id"], "candidate_id": candidate_id}


def validated_interpretation_confirmation_draft(
    conn: sqlite3.Connection, interpretation: Dict[str, Any],
) -> Dict[str, Any]:
    """Admit only the finite Task 5 projection, never stored free-form text."""
    decoded = json.loads(interpretation["draft_json"])
    if not isinstance(decoded, dict):
        raise ValueError("interpretation draft is invalid")
    from ffl.communications.communication_interpreter import (
        CONDITIONS, CROP_STAGES, PROBLEM_TYPES, UNCERTAINTY_CODES, WORK_CHANGES, WORK_STATUSES,
    )
    if decoded.get("condition") not in CONDITIONS:
        raise ValueError("interpretation condition is invalid")
    for name, permitted in (("crop_stage", CROP_STAGES), ("work_change", WORK_CHANGES), ("problem_type", PROBLEM_TYPES)):
        value = decoded.get(name)
        if value is not None and value not in permitted:
            raise ValueError("interpretation finite field is invalid")
    if decoded.get("work_status") not in WORK_STATUSES or type(decoded.get("support_requested")) is not bool:
        raise ValueError("interpretation status is invalid")
    if decoded.get("requires_sender_confirmation") is not True:
        raise ValueError("interpretation is not sender confirmable")
    if type(decoded.get("requires_admin_publication")) is not bool:
        raise ValueError("interpretation publication authority is invalid")
    confidence = decoded.get("confidence")
    if confidence is not None and (type(confidence) is not float or not 0.0 <= confidence <= 1.0):
        raise ValueError("interpretation confidence is invalid")
    refs = json.loads(interpretation["evidence_refs_json"])
    if not isinstance(refs, list) or not all(isinstance(item, dict) and isinstance(item.get("evidence_id"), str) for item in refs):
        raise ValueError("interpretation evidence references are invalid")
    allowed_refs = {item["evidence_id"] for item in refs}
    citations = decoded.get("citations")
    uncertainties = decoded.get("uncertainties")
    if not isinstance(citations, dict) or not isinstance(uncertainties, list):
        raise ValueError("interpretation citations are invalid")
    def valid_refs(values: Any) -> bool:
        return isinstance(values, list) and all(isinstance(value, str) and value in allowed_refs for value in values)
    allowed_citation_names = {
        "summary", "condition", "crop_stage", "work_change", "problem_type",
        "work_status", "support_requested", "communication_preference",
    }
    if not citations or not all(name in allowed_citation_names and valid_refs(values) for name, values in citations.items()):
        raise ValueError("interpretation citations are invalid")
    if not all(isinstance(item, dict) and item.get("code") in UNCERTAINTY_CODES and valid_refs(item.get("citations")) for item in uncertainties):
        raise ValueError("interpretation uncertainties are invalid")
    return {
        "condition": decoded["condition"], "crop_stage": decoded.get("crop_stage"),
        "work_change": decoded.get("work_change"), "problem_type": decoded.get("problem_type"),
        "work_status": decoded["work_status"], "support_requested": decoded["support_requested"],
        "confidence": confidence, "citations": citations, "uncertainties": uncertainties,
        "requires_admin_publication": decoded["requires_admin_publication"],
    }


def _candidate_draft_from_interpretation(
    conn: sqlite3.Connection, interpretation: Dict[str, Any], draft: Dict[str, Any], confirmed_at: str,
) -> Dict[str, Any]:
    """Keep a review candidate structured, citation-bound, and content-free."""
    attachments = [row["id"] for row in conn.execute(
        "SELECT id FROM communication_attachments WHERE event_id = ? ORDER BY id",
        (interpretation["event_id"],),
    ).fetchall()]
    return {
        "intent": "sender_confirmed_interpretation",
        "redacted_summary": render_interpretation_confirmation(draft),
        "message_type": "interpreted_media",
        "attachment_ids": attachments,
        "context_resolved": True,
        "interpretation_id": interpretation["id"],
        "interpreter_version": interpretation.get("interpreter_version"),
        "model": interpretation.get("model"),
        "sender_confirmed_at": confirmed_at,
        **draft,
    }


def render_interpretation_confirmation(draft: Dict[str, Any]) -> str:
    """Code-render a bounded confirmation from finite validated fields only."""
    parts = ["condition: " + draft["condition"]]
    for label, key in (("crop stage", "crop_stage"), ("work change", "work_change"), ("problem", "problem_type")):
        if draft.get(key) is not None:
            parts.append(label + ": " + draft[key])
    if draft["work_status"] != "not_reported":
        parts.append("work status: " + draft["work_status"])
    if draft["support_requested"]:
        parts.append("support requested")
    rendered = "Please confirm this field-update draft: " + "; ".join(parts) + ". Reply YES to submit for admin review or NO to discard."
    if len(rendered) > 800:
        raise ValueError("interpretation confirmation is too long")
    return rendered


def create_candidate(conn: sqlite3.Connection, event_id: str, prompt_id: Optional[str], allocation_id: Optional[str], work_item_id: Optional[str], endpoint_id: Optional[str], kind: str, draft: Dict[str, Any]) -> Dict[str, Any]:
    identifier, created_at = _identity()
    conn.execute("INSERT INTO communication_candidates VALUES (?, ?, ?, ?, ?, ?, ?, 'review', ?, NULL, NULL, NULL, NULL, ?)", (identifier, event_id, prompt_id, allocation_id, work_item_id, endpoint_id, kind, _json(draft), created_at))
    conn.commit()
    return dict(conn.execute("SELECT * FROM communication_candidates WHERE id = ?", (identifier,)).fetchone())


def get_candidate(conn: sqlite3.Connection, candidate_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT * FROM communication_candidates WHERE id = ?", (candidate_id,)).fetchone()
    return dict(row) if row is not None else None


def get_candidate_for_event(conn: sqlite3.Connection, event_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT * FROM communication_candidates WHERE event_id = ?", (event_id,)).fetchone()
    return dict(row) if row is not None else None


def create_inbound_review(
    conn: sqlite3.Connection, event_id: str, state: str, reason: str,
) -> Dict[str, Any]:
    """Persist a redacted review state without turning it into a farm candidate."""
    if state not in {"identity_review", "context_review"}:
        raise ValueError("invalid inbound review state")
    conn.execute(
        "INSERT OR IGNORE INTO communication_inbound_reviews (event_id, state, reason, created_at) VALUES (?, ?, ?, ?)",
        (event_id, state, reason[:120], datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()
    review = get_inbound_review_for_event(conn, event_id)
    if review is None:
        raise RuntimeError("communication inbound review was not created")
    return review


def get_inbound_review_for_event(conn: sqlite3.Connection, event_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM communication_inbound_reviews WHERE event_id = ?", (event_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def create_inbound_outcome(
    conn: sqlite3.Connection,
    event_id: str,
    kind: str,
    *,
    interaction_run_id: Optional[str] = None,
    candidate_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Store an idempotency marker for a private inbound routing decision."""
    if kind not in {"review_candidate", "identity_review", "context_review", "opt_out", "declined"}:
        raise ValueError("invalid inbound outcome kind")
    conn.execute(
        """INSERT OR IGNORE INTO communication_inbound_outcomes
           (event_id, kind, interaction_run_id, candidate_id, created_at)
           VALUES (?, ?, ?, ?, ?)""",
        (event_id, kind, interaction_run_id, candidate_id, datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()
    outcome = get_inbound_outcome_for_event(conn, event_id)
    if outcome is None:
        raise RuntimeError("communication inbound outcome was not created")
    return outcome


def get_inbound_outcome_for_event(conn: sqlite3.Connection, event_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM communication_inbound_outcomes WHERE event_id = ?", (event_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def create_admin_query(
    conn: sqlite3.Connection, *, event_id: str, person_id: str, endpoint_id: str,
    portal_id: str, intent: str, input_text: str, arguments: Dict[str, str],
    result: Dict[str, Any], reply_text: str,
) -> Dict[str, Any]:
    """Persist one private, replay-safe audit record without keeping raw command text."""
    if intent not in {
        "operating.summary.read", "disease.reported.read", "visit.coverage.read",
        "farm.status.read", "farm.disease.read",
    }:
        raise ValueError("unsupported admin query intent")
    if not isinstance(input_text, str) or not isinstance(reply_text, str) or not reply_text:
        raise ValueError("admin query input is invalid")
    existing = get_admin_query_for_event(conn, event_id)
    if existing is not None:
        return existing
    identifier, created_at = _identity()
    fingerprint = hashlib.sha256(input_text.encode("utf-8")).hexdigest()
    conn.execute(
        """INSERT INTO communication_admin_queries
           (id, event_id, person_id, endpoint_id, portal_id, intent,
            input_fingerprint, arguments_json, result_json, reply_text,
            reply_status, provider_message_id, reply_updated_at, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', NULL, ?, ?)""",
        (
            identifier, event_id, person_id, endpoint_id, portal_id, intent,
            fingerprint, _json(arguments), _json(result), reply_text, created_at, created_at,
        ),
    )
    conn.commit()
    stored = get_admin_query_for_event(conn, event_id)
    if stored is None:
        raise RuntimeError("admin query audit was not created")
    return stored


def get_admin_query_for_event(conn: sqlite3.Connection, event_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM communication_admin_queries WHERE event_id = ?", (event_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def pending_admin_query_replies(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """SELECT query.*, endpoint.address, endpoint.provider
           FROM communication_admin_queries query
           JOIN communication_endpoints endpoint ON endpoint.id = query.endpoint_id
           WHERE query.reply_status = 'pending' AND endpoint.status = 'active'
           ORDER BY query.created_at""",
    ).fetchall()
    return [dict(row) for row in rows]


def claim_admin_query_reply(conn: sqlite3.Connection, query_id: str) -> bool:
    """Reserve one reply before provider I/O; a crash is never retried blindly."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        changed = conn.execute(
            """UPDATE communication_admin_queries
               SET reply_status = 'dispatching', reply_updated_at = ?
               WHERE id = ? AND reply_status = 'pending'""",
            (datetime.now(timezone.utc).isoformat(), query_id),
        ).rowcount
        conn.commit()
        return changed == 1
    except Exception:
        conn.rollback()
        raise


def finish_admin_query_reply(
    conn: sqlite3.Connection, query_id: str, status: str, provider_message_id: Optional[str] = None,
) -> None:
    if status not in {"accepted", "failed", "unknown"}:
        raise ValueError("invalid admin query reply status")
    conn.execute(
        """UPDATE communication_admin_queries
           SET reply_status = ?, provider_message_id = ?, reply_updated_at = ?
           WHERE id = ? AND reply_status = 'dispatching'""",
        (status, provider_message_id, datetime.now(timezone.utc).isoformat(), query_id),
    )
    conn.commit()


def candidate_detail(conn: sqlite3.Connection, candidate_id: str) -> Optional[Dict[str, Any]]:
    candidate = get_candidate(conn, candidate_id)
    if candidate is None:
        return None
    event = conn.execute(
        "SELECT provider, received_at FROM communication_events WHERE id = ?", (candidate["event_id"],)
    ).fetchone()
    if event is None:
        return None
    endpoint = None
    if candidate["endpoint_id"]:
        endpoint_row = conn.execute(
            "SELECT id, person_id, provider, address, locale, status FROM communication_endpoints WHERE id = ?",
            (candidate["endpoint_id"],),
        ).fetchone()
        if endpoint_row is not None:
            endpoint = dict(endpoint_row)
    attachments = [
        dict(row) for row in conn.execute(
            """SELECT attachment.id, attachment.media_type, attachment.status, attachment.attempts,
                      attachment.last_attempt_at, attachment.created_at,
                      artifact.id AS evidence_artifact_id, artifact.media_type AS evidence_media_type,
                      artifact.size_bytes AS evidence_size_bytes, artifact.created_at AS evidence_created_at
               FROM communication_attachments attachment
               LEFT JOIN communication_evidence_links link ON link.attachment_id = attachment.id
               LEFT JOIN evidence_artifacts artifact ON artifact.id = link.evidence_artifact_id
               WHERE attachment.event_id = ? ORDER BY attachment.created_at""",
            (candidate["event_id"],),
        ).fetchall()
    ]
    return {"candidate": candidate, "event": dict(event), "endpoint": endpoint, "attachments": attachments}


def review_candidate(conn: sqlite3.Connection, candidate_id: str, status: str, reviewer_id: str, record_type: Optional[str] = None, record_id: Optional[str] = None) -> Dict[str, Any]:
    if status not in ("accepted", "rejected") or conn.execute("SELECT 1 FROM people WHERE id = ?", (reviewer_id,)).fetchone() is None:
        raise ValueError("invalid communication candidate review")
    now = datetime.now(timezone.utc).isoformat()
    conn.execute("UPDATE communication_candidates SET status = ?, accepted_record_type = ?, accepted_record_id = ?, reviewed_by_person_id = ?, reviewed_at = ? WHERE id = ?", (status, record_type, record_id, reviewer_id, now, candidate_id))
    conn.commit()
    return get_candidate(conn, candidate_id)  # type: ignore[return-value]


def inbox(conn: sqlite3.Connection, portal_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return review candidates, optionally limited to one proven portal.

    Historic/unresolved events have no portal authority and deliberately do
    not appear in a customer portal view.  Internal manager callers can still
    review that operational backlog without inferring a tenant from a phone.
    """
    if portal_id is None:
        rows = conn.execute(
            "SELECT id, kind, status, allocation_id, work_item_id, created_at "
            "FROM communication_candidates WHERE status = 'review' ORDER BY created_at",
        ).fetchall()
    else:
        rows = conn.execute(
            """SELECT candidate.id, candidate.kind, candidate.status,
                      candidate.allocation_id, candidate.work_item_id, candidate.created_at
               FROM communication_candidates candidate
               JOIN communication_inbound_outcomes outcome
                 ON outcome.candidate_id = candidate.id
               JOIN communication_interaction_runs interaction
                 ON interaction.id = outcome.interaction_run_id
               JOIN communication_profiles profile ON profile.id = interaction.profile_id
               WHERE candidate.status = 'review' AND profile.portal_id = ?
               ORDER BY candidate.created_at""",
            (portal_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def health(conn: sqlite3.Connection, portal_id: Optional[str] = None) -> Dict[str, int]:
    """Report global or portal-proven communications health without leakage."""
    if portal_id is None:
        failed = conn.execute("SELECT count(*) FROM communication_prompts WHERE status = 'failed'").fetchone()[0]
        awaiting = conn.execute("SELECT count(*) FROM communication_prompts WHERE status IN ('accepted', 'delivered')").fetchone()[0]
        review = conn.execute("SELECT count(*) FROM communication_candidates WHERE status = 'review'").fetchone()[0]
        unknown = conn.execute("SELECT count(*) FROM communication_prompts WHERE status = 'unknown'").fetchone()[0]
        retryable_receipts = conn.execute("SELECT count(*) FROM communication_receipts WHERE status = 'retryable'").fetchone()[0]
        unavailable_media = conn.execute("SELECT count(*) FROM communication_attachments WHERE status = 'unavailable'").fetchone()[0]
        failed_media = conn.execute("SELECT count(*) FROM communication_attachments WHERE status = 'failed'").fetchone()[0]
        identity_reviews = conn.execute(
            "SELECT count(*) FROM communication_inbound_reviews WHERE state = 'identity_review'",
        ).fetchone()[0]
        context_reviews = conn.execute(
            "SELECT count(*) FROM communication_inbound_reviews WHERE state = 'context_review'",
        ).fetchone()[0]
    else:
        prompt_count = """SELECT count(*)
                          FROM communication_prompts prompt
                          JOIN communication_interaction_runs interaction
                            ON interaction.legacy_prompt_id = prompt.id
                          JOIN communication_profiles profile ON profile.id = interaction.profile_id
                          WHERE profile.portal_id = ? AND prompt.status {condition}"""
        event_count = """SELECT count(*)
                         FROM {table} item
                         JOIN communication_inbound_outcomes outcome ON outcome.event_id = item.event_id
                         JOIN communication_interaction_runs interaction
                           ON interaction.id = outcome.interaction_run_id
                         JOIN communication_profiles profile ON profile.id = interaction.profile_id
                         WHERE profile.portal_id = ? AND {condition}"""
        failed = conn.execute(prompt_count.format(condition="= 'failed'"), (portal_id,)).fetchone()[0]
        awaiting = conn.execute(
            prompt_count.format(condition="IN ('accepted', 'delivered')"), (portal_id,),
        ).fetchone()[0]
        unknown = conn.execute(prompt_count.format(condition="= 'unknown'"), (portal_id,)).fetchone()[0]
        review = conn.execute(
            """SELECT count(*)
               FROM communication_candidates candidate
               JOIN communication_inbound_outcomes outcome ON outcome.candidate_id = candidate.id
               JOIN communication_interaction_runs interaction
                 ON interaction.id = outcome.interaction_run_id
               JOIN communication_profiles profile ON profile.id = interaction.profile_id
               WHERE profile.portal_id = ? AND candidate.status = 'review'""",
            (portal_id,),
        ).fetchone()[0]
        retryable_receipts = conn.execute(
            event_count.format(table="communication_receipts", condition="item.status = 'retryable'"),
            (portal_id,),
        ).fetchone()[0]
        unavailable_media = conn.execute(
            event_count.format(table="communication_attachments", condition="item.status = 'unavailable'"),
            (portal_id,),
        ).fetchone()[0]
        failed_media = conn.execute(
            event_count.format(table="communication_attachments", condition="item.status = 'failed'"),
            (portal_id,),
        ).fetchone()[0]
        identity_reviews = conn.execute(
            event_count.format(table="communication_inbound_reviews", condition="item.state = 'identity_review'"),
            (portal_id,),
        ).fetchone()[0]
        context_reviews = conn.execute(
            event_count.format(table="communication_inbound_reviews", condition="item.state = 'context_review'"),
            (portal_id,),
        ).fetchone()[0]
    return {
        "failed_delivery_count": failed,
        "unknown_delivery_count": unknown,
        "awaiting_response_count": awaiting,
        "review_required_count": review,
        "retryable_receipt_count": retryable_receipts,
        "unavailable_media_count": unavailable_media,
        "failed_media_count": failed_media,
        "identity_review_count": identity_reviews,
        "context_review_count": context_reviews,
    }
