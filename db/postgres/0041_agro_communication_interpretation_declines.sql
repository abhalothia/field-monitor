-- Private, terminal sender declines for governed interpretation drafts.
-- This follows the coordinated 0040 group migration without depending on it.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

ALTER TABLE agro_communication_inbound_outcomes
    DROP CONSTRAINT IF EXISTS agro_communication_inbound_outcomes_kind_check;
ALTER TABLE agro_communication_inbound_outcomes
    DROP CONSTRAINT IF EXISTS agro_communication_inbound_outcomes_check;

ALTER TABLE agro_communication_inbound_outcomes
    ADD CONSTRAINT agro_communication_inbound_outcomes_kind_check
    CHECK (kind IN (
        'review_candidate', 'identity_review', 'context_review', 'opt_out', 'declined'
    ));
ALTER TABLE agro_communication_inbound_outcomes
    ADD CONSTRAINT agro_communication_inbound_outcomes_check
    CHECK (
        (kind = 'review_candidate' AND candidate_id IS NOT NULL)
        OR (kind = 'opt_out' AND interaction_run_id IS NOT NULL)
        OR kind IN ('identity_review', 'context_review', 'declined')
    );

REVOKE ALL ON TABLE agro_communication_inbound_outcomes FROM PUBLIC;

COMMIT;
