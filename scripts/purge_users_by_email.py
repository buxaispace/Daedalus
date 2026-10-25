#!/usr/bin/env python3
"""Delete Daedalus users whose email matches a regular expression.

Neon cascades conversations and messages. usage_counters and mcp_connections
do not, so this script removes those rows first.

By default the script only prints what it would delete. Pass --yes to delete.
Accounts with a paid plan, a Stripe id, a Cash App code, or any chat message
are skipped unless you opt in. Owner emails are never deleted.

The pattern is a Python regular expression. On Postgres it is also applied
with the database ~ operator, so keep it to syntax both accept. Example:

    python scripts/purge_users_by_email.py \\
        --email-regex '^arizona-[0-9a-f]{8}@gmail\\.com$'

    python scripts/purge_users_by_email.py \\
        --email-regex '^arizona-[0-9a-f]{8}@gmail\\.com$' --yes

Requires DATABASE_URL (the same Neon connection the web app uses).
"""

from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import signup_guard
from sqlalchemy import create_engine


def _owners() -> set:
    raw = os.getenv("OWNER_EMAILS", "buxsoftware@gmail.com")
    return {part.strip().lower() for part in raw.split(",") if part.strip()}


def main() -> int:
    parser = argparse.ArgumentParser(description="Delete users by email regular expression.")
    parser.add_argument("--email-regex", required=True, help="Regular expression matched against users.email")
    parser.add_argument("--yes", action="store_true", help="Delete the matched free accounts that have no messages")
    parser.add_argument("--include-active", action="store_true", help="Also delete free accounts that already have chat messages")
    parser.add_argument("--include-paid", action="store_true", help="Also delete paid accounts and accounts with billing fields")
    parser.add_argument("--limit", type=int, default=2000, help="Refuse to delete more than this many users (default 2000)")
    args = parser.parse_args()
    try:
        re.compile(args.email_regex)
    except re.error as exc:
        print(f"Invalid regular expression: {exc}", file=sys.stderr)
        return 2
    if args.limit < 1:
        print("--limit must be at least 1", file=sys.stderr)
        return 2

    database_url = os.getenv("DATABASE_URL", "").strip()
    if database_url.startswith("postgres://"):
        database_url = database_url.replace("postgres://", "postgresql://", 1)
    if not database_url:
        print("DATABASE_URL is not set.", file=sys.stderr)
        return 2

    engine = create_engine(database_url, pool_pre_ping=True)
    owners = _owners()
    with engine.begin() as conn:
        rows = signup_guard.users_matching_email(conn, args.email_regex)
        chosen = signup_guard.classify_email_matches(rows, owners, args.include_paid)
        if not args.include_active and chosen["delete"]:
            active = signup_guard.user_ids_with_messages(conn, [int(row["id"]) for row in chosen["delete"]])
            kept = []
            for row in chosen["delete"]:
                if int(row["id"]) in active:
                    row = dict(row)
                    row["skip_reason"] = "has messages"
                    chosen["skip"].append(row)
                else:
                    kept.append(row)
            chosen["delete"] = kept

        print(f"Matched {len(rows)} user(s).")
        print(f"Will delete {len(chosen['delete'])}. Skipping {len(chosen['skip'])}.")
        for row in chosen["skip"][:40]:
            print(f"  skip {row.get('email')} ({row.get('skip_reason')})")
        if len(chosen["skip"]) > 40:
            print(f"  ... {len(chosen['skip']) - 40} more skipped")
        for row in chosen["delete"][:40]:
            print(f"  delete {row.get('email')} id={row.get('id')} plan={row.get('plan') or 'free'}")
        if len(chosen["delete"]) > 40:
            print(f"  ... {len(chosen['delete']) - 40} more")

        if not args.yes:
            print("Dry run only. Pass --yes to delete these accounts.")
            return 0
        if len(chosen["delete"]) > args.limit:
            print(f"Refusing to delete {len(chosen['delete'])} users; the limit is {args.limit}.", file=sys.stderr)
            return 2
        ids = [int(row["id"]) for row in chosen["delete"]]
        signup_guard.delete_user_ids(conn, ids)
        pending = signup_guard.delete_pending_matching(conn, args.email_regex)
        print(f"Deleted {len(ids)} user(s) and {pending} pending signup(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
