"""Read-only Fortune business context for the WhatsApp assistant.

Owners and admins (provisioned portal members) can ask the assistant about the
real operating business. Access is gated on the sender's phone mapping to an
active owner/admin portal membership — the same identities that can sign in — so
farmers and unknown numbers never receive operating data. Everything here is
read-only and best-effort: any query error is skipped, not fatal.
"""

from __future__ import annotations

from typing import Any, List, Optional


def contact_access_role(conn, phone: str) -> Optional[str]:
    """Return 'owner'/'admin' when the phone is a provisioned manager, else None."""
    try:
        row = conn.execute(
            """SELECT membership.portal_role AS portal_role
               FROM portal_identities identity
               JOIN portal_memberships membership ON membership.identity_id = identity.id
               JOIN customer_portals portal ON portal.id = membership.portal_id
               WHERE identity.phone_e164 = ?
                 AND portal.status = 'active'
                 AND identity.identity_status IN ('invited', 'active')
                 AND membership.membership_status IN ('invited', 'active')
               ORDER BY CASE membership.portal_role
                        WHEN 'owner' THEN 0 WHEN 'admin' THEN 1 ELSE 2 END
               LIMIT 1""",
            (phone,),
        ).fetchone()
    except Exception:
        return None
    if row is None:
        return None
    role = row["portal_role"]
    return role if role in ("owner", "admin") else None


def _rows(conn, sql: str) -> Optional[list]:
    try:
        return conn.execute(sql).fetchall()
    except Exception:
        return None


def _num(value: Any) -> str:
    try:
        return format(round(float(value)), ",")
    except Exception:
        return "0"


def fortune_business_snapshot(conn) -> str:
    """A compact, read-only snapshot of the current operating business."""
    lines: List[str] = []

    reg = _rows(conn, """
        SELECT count(*) AS n,
               COALESCE(SUM(reported_total_area_acres), 0) AS acres,
               COALESCE(SUM(reported_pb1_area_acres), 0) AS pb1,
               COALESCE(SUM(reported_1718_area_acres), 0) AS a1718
        FROM trackwick_registrations""")
    if reg:
        r = reg[0]
        lines.append(
            f"Registered farmers: {_num(r['n'])} across {_num(r['acres'])} acres "
            f"(PB1 {_num(r['pb1'])} ac, 1718 {_num(r['a1718'])} ac).")

    districts = _rows(conn, """
        SELECT district_name, count(*) AS n FROM trackwick_registrations
        WHERE district_name IS NOT NULL AND district_name <> ''
        GROUP BY district_name ORDER BY n DESC LIMIT 5""")
    if districts:
        lines.append("Top districts: " + ", ".join(f"{d['district_name']} ({_num(d['n'])})" for d in districts) + ".")

    tstatus = _rows(conn, """
        SELECT task_status, count(*) AS n FROM trackwick_tasks
        GROUP BY task_status ORDER BY n DESC LIMIT 8""")
    if tstatus:
        total = sum(int(t["n"]) for t in tstatus)
        lines.append(f"Field tasks: {_num(total)} total — " + ", ".join(f"{t['task_status'] or 'unknown'}: {_num(t['n'])}" for t in tstatus) + ".")

    ttype = _rows(conn, """
        SELECT task_type, count(*) AS n FROM trackwick_tasks
        WHERE task_type IS NOT NULL GROUP BY task_type ORDER BY n DESC LIMIT 6""")
    if ttype:
        lines.append("Task types: " + ", ".join(f"{t['task_type']} ({_num(t['n'])})" for t in ttype) + ".")

    visits = _rows(conn, """
        SELECT count(*) AS n, MAX(observed_at) AS latest,
               ROUND(AVG(crop_condition_score)::numeric, 2) AS avg_score
        FROM trackwick_visits WHERE observed_at IS NOT NULL""")
    if visits and visits[0]["n"]:
        v = visits[0]
        score = f", avg crop condition {v['avg_score']}" if v["avg_score"] is not None else ""
        lines.append(f"Field visits logged: {_num(v['n'])} (latest {str(v['latest'])[:10]}{score}).")

    inputs = _rows(conn, """
        SELECT reported_product, count(*) AS n FROM trackwick_crop_inputs
        WHERE reported_product IS NOT NULL AND reported_product <> ''
        GROUP BY reported_product ORDER BY n DESC LIMIT 5""")
    if inputs:
        lines.append("Most-used inputs: " + ", ".join(f"{i['reported_product']} ({_num(i['n'])})" for i in inputs) + ".")

    workers = _rows(conn, """
        SELECT attendance_status, count(*) AS n FROM trackwick_worker_days
        GROUP BY attendance_status ORDER BY n DESC LIMIT 5""")
    if workers:
        lines.append("Worker-day records: " + ", ".join(f"{w['attendance_status'] or 'unknown'}: {_num(w['n'])}" for w in workers) + ".")

    parties = _rows(conn, """
        SELECT party_kind, count(*) AS n FROM trackwick_parties
        GROUP BY party_kind ORDER BY n DESC LIMIT 5""")
    if parties:
        lines.append("Parties on record: " + ", ".join(f"{p['party_kind']}: {_num(p['n'])}" for p in parties) + ".")

    if not lines:
        return ""
    return "\n".join("- " + line for line in lines)
