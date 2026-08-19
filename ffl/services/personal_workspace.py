"""Read one authenticated person's own bounded operating workspace."""

from __future__ import annotations


def personal_workspace(conn, *, person_id: str, person_name: str, role: str) -> dict:
    """Return only work and requests explicitly assigned to one person."""

    work_rows = conn.execute(
        """SELECT work.id, work.title, work.status, work.due_at,
                  block.name AS field_name, allocation.crop_name
           FROM work_items work
           JOIN crop_allocations allocation ON allocation.id = work.allocation_id
           JOIN operational_blocks block ON block.id = allocation.operational_block_id
           WHERE work.owner_id = ?
           ORDER BY work.due_at, work.created_at
           LIMIT 30""",
        (person_id,),
    ).fetchall()
    request_rows = conn.execute(
        """SELECT request.id, request.request_kind, request.evidence_required, request.due_at,
                  request.status, block.name AS field_name, allocation.crop_name
           FROM field_information_requests request
           JOIN crop_allocations allocation ON allocation.id = request.allocation_id
           JOIN operational_blocks block ON block.id = allocation.operational_block_id
           WHERE request.target_person_id = ?
             AND request.status IN ('draft', 'ready', 'dispatched')
           ORDER BY request.due_at, request.created_at
           LIMIT 30""",
        (person_id,),
    ).fetchall()
    return {
        "person": {"name": person_name, "role": role},
        "work": [
            {
                "id": row["id"], "title": row["title"], "status": row["status"],
                "due_at": row["due_at"], "field_name": row["field_name"],
                "crop_name": row["crop_name"],
            }
            for row in work_rows
        ],
        "requests": [
            {
                "id": row["id"], "request_kind": row["request_kind"],
                "evidence_required": bool(row["evidence_required"]), "status": row["status"],
                "due_at": row["due_at"], "field_name": row["field_name"],
                "crop_name": row["crop_name"],
            }
            for row in request_rows
        ],
    }
