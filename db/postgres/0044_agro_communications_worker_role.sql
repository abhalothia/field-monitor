-- Exact NOLOGIN group-role contract for the private ingress/worker database
-- lane.  A separately provisioned unprivileged login must inherit this role.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

DO $contract$
DECLARE
    worker_role pg_catalog.pg_roles%ROWTYPE;
BEGIN
    SELECT * INTO worker_role
    FROM pg_catalog.pg_roles
    WHERE rolname = 'agro_communications_worker';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'required communications worker group role is absent';
    END IF;
    IF worker_role.rolsuper
       OR worker_role.rolcreaterole
       OR worker_role.rolcreatedb
       OR worker_role.rolcanlogin
       OR worker_role.rolreplication
       OR worker_role.rolbypassrls
       OR NOT worker_role.rolinherit THEN
        RAISE EXCEPTION 'communications worker group role attributes are unsafe';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_catalog.pg_auth_members membership
        WHERE membership.member = worker_role.oid
    ) THEN
        RAISE EXCEPTION 'communications worker group role must not inherit another role';
    END IF;
END
$contract$;

REVOKE ALL ON SCHEMA agro FROM PUBLIC, agro_communications_worker;
REVOKE ALL ON ALL TABLES IN SCHEMA agro FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA agro FROM agro_communications_worker;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA agro FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA agro FROM agro_communications_worker;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA agro FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA agro FROM agro_communications_worker;

GRANT USAGE ON SCHEMA agro TO agro_communications_worker;
REVOKE CREATE ON SCHEMA agro FROM agro_communications_worker;

GRANT SELECT ON TABLE
    agro_block_parcels,
    agro_communication_admin_queries,
    agro_communication_attachments,
    agro_communication_candidates,
    agro_communication_consent_events,
    agro_communication_consents,
    agro_communication_deliveries,
    agro_communication_endpoint_scopes,
    agro_communication_endpoint_verifications,
    agro_communication_endpoints,
    agro_communication_events,
    agro_communication_evidence_links,
    agro_communication_farm_reflection_events,
    agro_communication_farm_reflections,
    agro_communication_inbound_outcomes,
    agro_communication_inbound_reviews,
    agro_communication_interaction_dispatches,
    agro_communication_interaction_runs,
    agro_communication_interpretation_confirmations,
    agro_communication_interpretations,
    agro_communication_outbox,
    agro_communication_profiles,
    agro_communication_prompts,
    agro_communication_provider_health,
    agro_communication_quarantines,
    agro_communication_receipts,
    agro_communication_reconciliations,
    agro_communication_schema_migrations,
    agro_communication_scoped_consent_events,
    agro_communication_scoped_consents,
    agro_communication_templates,
    agro_communication_workflow_run_steps,
    agro_communication_workflow_runs,
    agro_communication_workflow_versions,
    agro_communication_workflows,
    agro_crop_allocations,
    agro_customer_portals,
    agro_entity_operating_snapshots,
    agro_evidence_artifacts,
    agro_farm_fields,
    agro_farm_grower_relationships,
    agro_farms,
    agro_field_signals,
    agro_land_parcels,
    agro_operating_agent_run_recipients,
    agro_operating_agent_runs,
    agro_operating_agent_workflow_links,
    agro_operating_group_memberships,
    agro_operating_groups,
    agro_operating_unit_locations,
    agro_operating_units,
    agro_operational_blocks,
    agro_people,
    agro_person_operating_relationships,
    agro_place_catalog,
    agro_place_operating_summaries,
    agro_portal_memberships,
    agro_seasons,
    agro_signal_templates,
    agro_source_registry,
    agro_source_runs,
    agro_task_type_taxonomy,
    agro_trackolap_records,
    agro_trackwick_crop_inputs,
    agro_trackwick_location_observations,
    agro_trackwick_media_references,
    agro_trackwick_parties,
    agro_trackwick_registration_plots,
    agro_trackwick_registrations,
    agro_trackwick_task_allocation_links,
    agro_trackwick_tasks,
    agro_trackwick_visit_findings,
    agro_trackwick_visits,
    agro_trackwick_worker_days,
    agro_work_items
TO agro_communications_worker;

GRANT INSERT ON TABLE
    agro_communication_admin_queries,
    agro_communication_attachments,
    agro_communication_candidates,
    agro_communication_consent_events,
    agro_communication_consents,
    agro_communication_deliveries,
    agro_communication_events,
    agro_communication_evidence_links,
    agro_communication_farm_reflection_events,
    agro_communication_farm_reflections,
    agro_communication_inbound_outcomes,
    agro_communication_inbound_reviews,
    agro_communication_interaction_dispatches,
    agro_communication_interaction_runs,
    agro_communication_interpretation_confirmations,
    agro_communication_interpretations,
    agro_communication_outbox,
    agro_communication_provider_health,
    agro_communication_quarantines,
    agro_communication_receipts,
    agro_communication_reconciliations,
    agro_communication_scoped_consent_events,
    agro_communication_scoped_consents,
    agro_evidence_artifacts
TO agro_communications_worker;

GRANT UPDATE ON TABLE
    agro_communication_admin_queries,
    agro_communication_attachments,
    agro_communication_consents,
    agro_communication_events,
    agro_communication_farm_reflections,
    agro_communication_interaction_dispatches,
    agro_communication_interaction_runs,
    agro_communication_interpretation_confirmations,
    agro_communication_interpretations,
    agro_communication_outbox,
    agro_communication_prompts,
    agro_communication_provider_health,
    agro_communication_receipts,
    agro_communication_scoped_consents,
    agro_communication_workflow_run_steps
TO agro_communications_worker;

INSERT INTO agro_communication_schema_migrations (version, applied_at)
VALUES ('0044-agro-communications-worker-role', CURRENT_TIMESTAMP)
ON CONFLICT (version) DO NOTHING;

COMMIT;
