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


# name -> (description with args, function)
TOOLS: Dict[str, Dict[str, Any]] = {
    "farmer_lookup": {"desc": "Find a specific farmer by name or code. args: {query}", "run": farmer_lookup},
    "area_rollup": {"desc": "Farmer counts and acres grouped by area. args: {level: district|block|village, name (optional filter)}", "run": area_rollup},
    "top_farmers": {"desc": "Largest farmers by acreage. args: {limit}", "run": top_farmers},
    "worker_leaderboard": {"desc": "Field workers ranked by days present. args: {limit}", "run": worker_leaderboard},
    "task_breakdown": {"desc": "Task counts grouped by status or type. args: {by: status|type}", "run": task_breakdown},
    "input_usage": {"desc": "How often each input/product was applied. args: {product (optional filter)}", "run": input_usage},
}


def catalog_text() -> str:
    return "\n".join(f"- {name}: {spec['desc']}" for name, spec in TOOLS.items())


def run_tool(conn, name: str, args: Optional[Dict[str, Any]]) -> Optional[str]:
    spec = TOOLS.get(name)
    if spec is None:
        return None
    try:
        return spec["run"](conn, args or {})
    except Exception:
        return None
