#!/usr/bin/env python3
"""Approve one portal owner/admin without putting their phone in argv or Git."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ffl.admin_provisioning import provision_portal_manager
from ffl.communications.persistence import create_communications_schema
from ffl.config import FFL_DATABASE_PATH
from ffl.persistence.database import open_connection
from ffl.persistence.schema import create_schema


def main() -> int:
    parser = argparse.ArgumentParser(description="Approve one named WhatsApp pilot manager")
    parser.add_argument("--portal-slug", default="field-monitor-pilot")
    parser.add_argument("--name", required=True)
    parser.add_argument("--role", choices=("owner", "admin"), required=True)
    args = parser.parse_args()
    phone = os.environ.get("FFL_ADMIN_PHONE_E164")
    if not phone:
        print("FFL_ADMIN_PHONE_E164 is required", file=sys.stderr)
        return 2
    conn = open_connection(os.environ.get("FFL_DATABASE_PATH", FFL_DATABASE_PATH))
    try:
        create_schema(conn)
        create_communications_schema(conn)
        result = provision_portal_manager(
            conn, portal_slug=args.portal_slug, person_name=args.name,
            portal_role=args.role, phone_e164=phone,
        )
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    finally:
        conn.close()
    print(
        "Approved {0} as {1}; login {2}; phone ••••{3}.".format(
            result["person_name"], result["portal_role"],
            result["login_status"], result["phone_last4"],
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
