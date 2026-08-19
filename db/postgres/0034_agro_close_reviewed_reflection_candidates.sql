-- Close legacy evidence candidates whose reviewed farm reflection is already
-- the authoritative manager decision. New reviews perform this atomically in
-- the application transaction; this migration repairs pre-release rows.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

UPDATE agro_communication_candidates candidate
SET status = 'accepted',
    accepted_record_type = 'farm_reflection',
    accepted_record_id = reflection.id,
    reviewed_by_person_id = reflection.reviewed_by_person_id,
    reviewed_at = reflection.reviewed_at
FROM agro_communication_farm_reflection_events reflection_event
JOIN agro_communication_farm_reflections reflection
  ON reflection.id = reflection_event.reflection_id
WHERE candidate.id = reflection_event.candidate_id
  AND candidate.status = 'review'
  AND reflection.status = 'reviewed';

COMMIT;
