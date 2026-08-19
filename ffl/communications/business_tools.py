"""Whitelisted, read-only drill-down lookups for the WhatsApp assistant.

Simple by design: a small registry of named lookups, each a single parameterised
read-only query over the TrackWick operating record. The model only ever picks a
tool name + string/number arguments; those arguments are passed as SQL parameters
(never concatenated), so there is no arbitrary SQL and no injection surface. Every
result is a compact text block the answer step can quote from.

Only reached for owner/admin senders (see business_context.contact_access_role).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional


def _rows(conn, sql: str, params: tuple = ()) -> Optional[list]:
    try:
        return conn.execute(sql, params).fetchall()
    except Exception:
        return None


def _n(v: Any) -> str:
    try:
        return format(round(float(v)), ",")
    except Exception:
        return str(v)


def farmer_lookup(conn, args: Dict[str, Any]) -> str:
    q = str(args.get("query") or args.get("name") or "").strip()
    if not q:
        return "No farmer name or code was provided."
    rows = _rows(conn, """
        SELECT p.display_name AS name, r.reported_total_area_acres AS acres,
               r.village_name AS village, r.block_name AS block,
               r.district_name AS district, r.registration_status AS status
        FROM trackwick_registrations r
        JOIN trackwick_parties p ON p.id = r.farmer_party_id
        WHERE LOWER(p.display_name) LIKE LOWER(?)
        ORDER BY COALESCE(r.reported_total_area_acres, 0) DESC LIMIT 8
    """, ("%" + q + "%",))
    if not rows:
        return f"No farmer matching '{q}' was found."
    out = [f"Farmers matching '{q}':"]
    for r in rows:
        out.append(f"- {r['name']}: {_n(r['acres'])} ac, {r['village'] or '?'} ({r['block'] or '?'}, {r['district'] or '?'}), {r['status'] or 'n/a'}")
    return "\n".join(out)


def area_rollup(conn, args: Dict[str, Any]) -> str:
    level = str(args.get("level") or "district").strip().lower()
    col = {"district": "district_name", "block": "block_name", "village": "village_name"}.get(level, "district_name")
    name = str(args.get("name") or "").strip()
    where = f"WHERE {col} IS NOT NULL AND {col} <> ''"
    params: tuple = ()
    if name:
        where += f" AND LOWER({col}) LIKE LOWER(?)"
        params = ("%" + name + "%",)
    rows = _rows(conn, f"""
        SELECT {col} AS area, count(*) AS farmers,
               COALESCE(SUM(reported_total_area_acres), 0) AS acres
        FROM trackwick_registrations {where}
        GROUP BY {col} ORDER BY farmers DESC LIMIT 12
    """, params)
    if not rows:
        return f"No {level} data found" + (f" for '{name}'." if name else ".")
    out = [f"Farmers by {level}" + (f" matching '{name}'" if name else "") + ":"]
    for r in rows:
        out.append(f"- {r['area']}: {_n(r['farmers'])} farmers, {_n(r['acres'])} ac")
    return "\n".join(out)


def top_farmers(conn, args: Dict[str, Any]) -> str:
    try:
        limit = min(max(int(args.get("limit", 5)), 1), 15)
    except Exception:
        limit = 5
    rows = _rows(conn, """
        SELECT p.display_name AS name, r.reported_total_area_acres AS acres,
               r.district_name AS district
        FROM trackwick_registrations r
        JOIN trackwick_parties p ON p.id = r.farmer_party_id
        WHERE r.reported_total_area_acres IS NOT NULL
        ORDER BY r.reported_total_area_acres DESC LIMIT ?
    """, (limit,))
    if not rows:
        return "No farmer acreage data found."
    return "Largest farmers by acreage:\n" + "\n".join(
        f"- {r['name']}: {_n(r['acres'])} ac ({r['district'] or '?'})" for r in rows)


def worker_leaderboard(conn, args: Dict[str, Any]) -> str:
    try:
        limit = min(max(int(args.get("limit", 5)), 1), 15)
    except Exception:
        limit = 5
    rows = _rows(conn, """
        SELECT p.display_name AS name,
               count(*) FILTER (WHERE w.attendance_status = 'present') AS present,
               count(*) AS total
        FROM trackwick_worker_days w
        JOIN trackwick_parties p ON p.id = w.field_worker_party_id
        GROUP BY p.display_name ORDER BY present DESC LIMIT ?
    """, (limit,))
    if not rows:
        return "No worker attendance data found."
    return "Field workers by days present:\n" + "\n".join(
        f"- {r['name']}: {_n(r['present'])}/{_n(r['total'])} days present" for r in rows)


def task_breakdown(conn, args: Dict[str, Any]) -> str:
    by = "task_type" if str(args.get("by") or "").lower() in ("type", "task_type") else "task_status"
    rows = _rows(conn, f"""
        SELECT {by} AS k, count(*) AS n FROM trackwick_tasks
        GROUP BY {by} ORDER BY n DESC LIMIT 12
    """)
    if not rows:
        return "No task data found."
    label = "type" if by == "task_type" else "status"
    return f"Field tasks by {label}:\n" + "\n".join(f"- {r['k'] or 'unknown'}: {_n(r['n'])}" for r in rows)


def input_usage(conn, args: Dict[str, Any]) -> str:
    product = str(args.get("product") or "").strip()
    where = "WHERE reported_product IS NOT NULL AND reported_product <> ''"
    params: tuple = ()
    if product:
        where += " AND LOWER(reported_product) LIKE LOWER(?)"
        params = ("%" + product + "%",)
    rows = _rows(conn, f"""
        SELECT reported_product AS product, count(*) AS n
        FROM trackwick_crop_inputs {where}
        GROUP BY reported_product ORDER BY n DESC LIMIT 12
    """, params)
    if not rows:
        return "No matching input usage found."
    return "Input usage (times applied):\n" + "\n".join(f"- {r['product']}: {_n(r['n'])}" for r in rows)


def officer_performance(conn, args: Dict[str, Any]) -> str:
    try:
        limit = min(max(int(args.get("limit", 8)), 1), 20)
    except Exception:
        limit = 8
    order = "ASC" if str(args.get("order") or "").lower() in ("asc", "least", "bottom", "lowest") else "DESC"
    rows = _rows(conn, f"""
        SELECT p.display_name AS name, count(*) AS tasks,
               count(*) FILTER (WHERE t.task_status = 'completed') AS done
        FROM trackwick_tasks t
        JOIN trackwick_parties p ON p.id = t.field_worker_party_id
        GROUP BY p.display_name ORDER BY tasks {order} LIMIT ?
    """, (limit,))
    if not rows:
        return "No officer task data found."
    return "Field officers by task load:\n" + "\n".join(
        f"- {r['name']}: {_n(r['tasks'])} tasks ({_n(r['done'])} completed)" for r in rows)


def field_findings(conn, args: Dict[str, Any]) -> str:
    kind = str(args.get("kind") or args.get("issue") or "").strip()
    where, params = "", ()
    if kind:
        where = "WHERE LOWER(finding_kind) LIKE LOWER(?)"
        params = ("%" + kind + "%",)
    rows = _rows(conn, f"""
        SELECT finding_kind AS kind, count(*) AS n FROM trackwick_visit_findings {where}
        GROUP BY finding_kind ORDER BY n DESC LIMIT 12
    """, params)
    if not rows:
        return "No field findings recorded" + (f" for '{kind}'." if kind else ".")
    sev = _rows(conn, f"SELECT declared_severity AS s, count(*) AS n FROM trackwick_visit_findings {where} GROUP BY declared_severity ORDER BY n DESC LIMIT 6", params)
    out = ["Field findings" + (f" matching '{kind}'" if kind else "") + ":"]
    out += [f"- {r['kind'] or 'unknown'}: {_n(r['n'])}" for r in rows]
    if sev:
        out.append("By severity: " + ", ".join(f"{r['s'] or 'n/a'} {_n(r['n'])}" for r in sev))
    return "\n".join(out)


def crop_health(conn, args: Dict[str, Any]) -> str:
    water = _rows(conn, "SELECT water_condition AS k, count(*) AS n FROM trackwick_visits WHERE water_condition IS NOT NULL GROUP BY k ORDER BY n DESC LIMIT 6")
    stage = _rows(conn, "SELECT crop_stage AS k, count(*) AS n FROM trackwick_visits WHERE crop_stage IS NOT NULL GROUP BY k ORDER BY n DESC LIMIT 8")
    low = _rows(conn, "SELECT count(*) AS n FROM trackwick_visits WHERE crop_condition_score < 5")
    avg = _rows(conn, "SELECT ROUND(AVG(crop_condition_score)::numeric, 2) AS a FROM trackwick_visits WHERE crop_condition_score IS NOT NULL")
    if not (water or stage):
        return "No visit/crop-health data found."
    out = ["Crop health from field visits:"]
    if avg and avg[0]["a"] is not None:
        out.append(f"- Avg condition score: {avg[0]['a']} (visits scoring under 5: {_n(low[0]['n']) if low else '0'})")
    if water:
        out.append("- Water: " + ", ".join(f"{r['k']} {_n(r['n'])}" for r in water))
    if stage:
        out.append("- Crop stage: " + ", ".join(f"{r['k']} {_n(r['n'])}" for r in stage))
    return "\n".join(out)


def recall_notes(conn, args: Dict[str, Any]) -> str:
    q = str(args.get("query") or "").strip()

    def fetch(filter_q: str):
        where, params = "WHERE status = 'active'", ()
        if filter_q:
            where += " AND LOWER(note) LIKE LOWER(?)"
            params = ("%" + filter_q + "%",)
        return _rows(conn, f"SELECT note, author_role, created_at FROM operating_notes {where} ORDER BY created_at DESC LIMIT 15", params)

    rows = fetch(q)
    # A specific query the model guessed often won't literally appear; fall back
    # to recent notes rather than falsely claiming there are none.
    if not rows and q:
        rows = fetch("")
    if not rows:
        return "No saved notes yet."
    return "Saved Fortune notes:\n" + "\n".join(
        f"- {r['note']} ({r['author_role']}, {str(r['created_at'])[:10]})" for r in rows)


def farmer_self_summary(conn, party_id: str) -> Optional[str]:
    """A farmer's own record, looked up by party id (works even with no registration)."""
    rows = _rows(conn, """
        SELECT p.display_name AS name, r.reported_total_area_acres AS acres,
               r.village_name AS village, r.block_name AS block,
               r.district_name AS district, r.registration_status AS status
        FROM trackwick_parties p
        LEFT JOIN trackwick_registrations r ON r.farmer_party_id = p.id
        WHERE p.id = ? LIMIT 1
    """, (party_id,))
    if not rows:
        return None
    r = rows[0]
    tasks = _rows(conn, "SELECT count(*) AS n, count(*) FILTER (WHERE task_status = 'completed') AS done FROM trackwick_tasks WHERE farmer_party_id = ?", (party_id,))
    parts = [f"Name: {r['name']}"]
    if r["acres"] is not None:
        parts.append(f"Land: {_n(r['acres'])} acres")
    if r["village"] or r["district"]:
        parts.append(f"Location: {r['village'] or '?'}, {r['block'] or '?'}, {r['district'] or '?'}")
    if r["status"]:
        parts.append(f"Registration: {r['status']}")
    if tasks and tasks[0]["n"]:
        parts.append(f"Field tasks: {_n(tasks[0]['n'])} ({_n(tasks[0]['done'])} completed)")
    return "; ".join(parts)


def save_note(conn, *, author_phone: str, author_role: str, note: str) -> Optional[str]:
    """Write one Fortune-owned note. Returns the saved text, or None on failure."""
    import uuid
    from datetime import datetime, timezone

    text = (note or "").strip()
    if not text:
        return None
    text = text[:4000]
    try:
        conn.execute(
            "INSERT INTO operating_notes (id, author_phone, author_role, note, status, created_at) "
            "VALUES (?, ?, ?, ?, 'active', ?)",
            (str(uuid.uuid4()), author_phone, author_role, text, datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
    except Exception:
        return None
    return text


def request_record_update(conn, *, requester_phone: str, requester_role: str, subject: str, target_hint: Optional[str] = None) -> Optional[str]:
    """Capture a scoped update request for owner review (never a direct mutation)."""
    import uuid
    from datetime import datetime, timezone

    text = (subject or "").strip()
    if not text:
        return None
    text = text[:2000]
    try:
        conn.execute(
            "INSERT INTO record_update_requests "
            "(id, requester_phone, requester_role, subject, target_hint, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'pending', ?)",
            (str(uuid.uuid4()), requester_phone, requester_role, text, (target_hint or None), datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
    except Exception:
        return None
    return text


def pending_updates(conn, args: Dict[str, Any]) -> str:
    rows = _rows(conn, """
        SELECT requester_role, target_hint, subject, created_at
        FROM record_update_requests WHERE status = 'pending'
        ORDER BY created_at DESC LIMIT 15
    """)
    if not rows:
        return "No pending update requests."
    out = ["Pending update requests (from farmers/field officers):"]
    for r in rows:
        who = (r["target_hint"] + " " if r["target_hint"] else "") + f"({r['requester_role']})"
        out.append(f"- {who}: {r['subject']} [{str(r['created_at'])[:10]}]")
    return "\n".join(out)


FORTUNE_DISTRICTS = ["Aligarh", "Bulandshahr", "Mathura", "Gautam Buddha Nagar", "Hathras"]


def crop_satellite(conn, args: Dict[str, Any]) -> str:
    from ffl.communications import sentinel

    q = str(args.get("farmer") or args.get("query") or "").strip()
    if not q:
        return "Satellite crop vigor (NDVI) is per field — name a farmer to get their field's reading."
    # Prefer a matching farmer that actually has a GPS point on file.
    rows = _rows(conn, """
        SELECT p.id, p.display_name FROM trackwick_parties p
        WHERE p.party_kind = 'farmer' AND LOWER(p.display_name) LIKE LOWER(?)
        ORDER BY (EXISTS (SELECT 1 FROM trackwick_location_observations l
                          WHERE l.party_id = p.id AND l.latitude IS NOT NULL)) DESC, p.id
        LIMIT 1
    """, ("%" + q + "%",))
    if not rows:
        return f"No farmer matching '{q}'."
    # Explicit ask: allow one controlled fetch (negative-cached, weekly).
    summary = sentinel.field_ndvi_summary(conn, rows[0]["id"], allow_fetch=True)
    return f"{rows[0]['display_name']} — {summary}" if summary else \
        f"No satellite reading for {rows[0]['display_name']} (no GPS on file or imagery unavailable)."


def mandi_price(conn, args: Dict[str, Any]) -> str:
    from ffl.communications import mandi

    district = str(args.get("district") or "").strip()
    if district:
        summary = mandi.price_summary_for_district(conn, district)
        return summary or f"No mandi paddy price available for {district} right now (may be out of season)."
    return mandi.owner_price_table(conn, FORTUNE_DISTRICTS)


# name -> (description with args, function)
TOOLS: Dict[str, Dict[str, Any]] = {
    "farmer_lookup": {"desc": "Find a specific farmer by name or code. args: {query}", "run": farmer_lookup},
    "area_rollup": {"desc": "Farmer counts and acres grouped by area. args: {level: district|block|village, name (optional filter)}", "run": area_rollup},
    "top_farmers": {"desc": "Largest farmers by acreage. args: {limit}", "run": top_farmers},
    "worker_leaderboard": {"desc": "Field workers ranked by days present. args: {limit}", "run": worker_leaderboard},
    "task_breakdown": {"desc": "Task counts grouped by status or type. args: {by: status|type}", "run": task_breakdown},
    "input_usage": {"desc": "How often each input/product was applied. args: {product (optional filter)}", "run": input_usage},
    "officer_performance": {"desc": "Field officers ranked by task load and completions. args: {limit, order: desc|asc}", "run": officer_performance},
    "field_findings": {"desc": "Field issues/observations officers logged, by kind and severity (pest/disease/crop). args: {kind (optional filter)}", "run": field_findings},
    "crop_health": {"desc": "Crop health & field conditions from visits — avg condition score, low-scoring/at-risk count, water status (flooded/wet/dry), and crop growth stage. Use for any water/flooding/drought/crop-stage/risk question. args: {}", "run": crop_health},
    "recall_notes": {"desc": "Read back Fortune's own saved notes (decisions, procurement facts, reminders). args: {query (optional filter)}", "run": recall_notes},
    "save_note": {"desc": "Save a Fortune note the user is asking to remember/record (e.g. 'note that...', 'remember...', 'log that we paid...'). args: {note: the text to save}", "run": None},
    "pending_updates": {"desc": "List pending record-update requests submitted by farmers/field officers, for owner/admin review. args: {}", "run": pending_updates},
    "mandi_price": {"desc": "Today's mandi (market) paddy price. args: {district (optional — omit for a table of all Fortune districts)}. Use for any question about price/rate/mandi/market/₹ per quintal.", "run": mandi_price},
    "crop_satellite": {"desc": "Satellite (Sentinel-2) NDVI crop vigor for a specific farmer's field. args: {farmer: name/code}. Use for satellite/NDVI/greenness/'from space'/crop-vigor questions about a farmer.", "run": crop_satellite},
    "request_update": {"desc": "A farmer or field officer wants to update/correct a record in their own scope (e.g. 'my number changed to...', 'mark my visit done', 'update the acreage to...'). Capture it for review. args: {subject: what they want changed}", "run": None},
}

# Tools that mutate; executed only for principals with write access, via the
# assistant (which supplies the authenticated author), never through run_tool.
WRITE_TOOLS = frozenset({"save_note", "request_update"})


def catalog_text() -> str:
    return "\n".join(f"- {name}: {spec['desc']}" for name, spec in TOOLS.items())


def run_tool(conn, name: str, args: Optional[Dict[str, Any]]) -> Optional[str]:
    spec = TOOLS.get(name)
    if spec is None or name in WRITE_TOOLS or spec.get("run") is None:
        return None
    try:
        return spec["run"](conn, args or {})
    except Exception:
        return None
