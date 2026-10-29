#!/usr/bin/env python3
"""Copy the Daedalus user database out, and put missing rows back.

Accounts, chats, messages, and the other web tables live in DATABASE_URL
(Neon Postgres in production, not a file on the web server). This script
writes a gzipped JSON copy and can insert those rows into a database that
already has the same tables.

It never deletes or updates a row that is already there. A second restore
of the same file leaves the target as it was.

    python scripts/backup_db.py
    python scripts/backup_db.py --out /var/backups/daedalus
    python scripts/backup_db.py --restore backups/daedalus-YYYYMMDDTHHMMSSZ.daedalus-backup.json.gz --confirm
    python scripts/backup_db.py --self-test

A daily job is a cron line, for example at 04:10 UTC:

    10 4 * * * cd /path/to/daedalus && /usr/bin/python3 scripts/backup_db.py --out /var/backups/daedalus

The backup file contains password hashes and chat text. Keep it private.
Neon also keeps its own point-in-time history in the Neon console. This
script is an extra copy you can download and store somewhere else.
"""

from __future__ import annotations

import argparse
import base64
import gzip
import json
import os
import sys
import tempfile
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import Column, ForeignKey, Integer, MetaData, String, Table, create_engine, inspect, text
from sqlalchemy.engine import Engine


_IDENT = __import__("re").compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_FORMAT = "daedalus-backup-v1"


def _quote(name: str) -> str:
    if not _IDENT.fullmatch(name or ""):
        raise ValueError("unsafe identifier")
    return '"' + name + '"'


def _json_value(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"__b64__": base64.b64encode(bytes(value)).decode("ascii")}
    return value


def _bind_value(value):
    if isinstance(value, dict) and set(value) == {"__b64__"}:
        return base64.b64decode(value["__b64__"])
    return value


def _table_order(insp) -> list:
    names = [n for n in insp.get_table_names() if _IDENT.fullmatch(n or "") and not n.startswith("sqlite_")]
    deps = {n: set() for n in names}
    for name in names:
        for fk in insp.get_foreign_keys(name):
            ref = fk.get("referred_table")
            if ref in deps and ref != name:
                deps[name].add(ref)
    ordered, pending = [], set(names)
    while pending:
        ready = sorted(t for t in pending if deps[t] <= set(ordered))
        if not ready:
            ordered.extend(sorted(pending))
            break
        ordered.extend(ready)
        pending -= set(ready)
    return ordered


def _pk_columns(insp, table: str) -> list:
    pk = insp.get_pk_constraint(table) or {}
    cols = [c for c in (pk.get("constrained_columns") or []) if _IDENT.fullmatch(c or "")]
    return cols


def backup_database(url: str, dest_dir: str) -> str:
    os.makedirs(dest_dir, exist_ok=True)
    engine = create_engine(url)
    insp = inspect(engine)
    tables = {}
    with engine.connect() as conn:
        for name in _table_order(insp):
            rows = conn.execute(text("SELECT * FROM " + _quote(name))).mappings().all()
            tables[name] = [{k: _json_value(v) for k, v in dict(row).items()} for row in rows]
    payload = {
        "format": _FORMAT,
        "created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dialect": engine.dialect.name,
        "tables": tables,
    }
    stamp = payload["created"].replace("-", "").replace(":", "")
    path = os.path.join(dest_dir, "daedalus-" + stamp + ".daedalus-backup.json.gz")
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        json.dump(payload, fh)
    counts = {name: len(rows) for name, rows in tables.items()}
    print("wrote " + path)
    print("rows " + json.dumps(counts, sort_keys=True))
    return path


def _load(path: str) -> dict:
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as fh:
        payload = json.load(fh)
    if not isinstance(payload, dict) or payload.get("format") != _FORMAT or not isinstance(payload.get("tables"), dict):
        raise SystemExit("That file is not a Daedalus backup.")
    return payload


def restore_database(url: str, path: str) -> dict:
    """Insert rows that are missing. Existing rows are left in place."""
    payload = _load(path)
    engine = create_engine(url)
    insp = inspect(engine)
    present = {n for n in insp.get_table_names() if _IDENT.fullmatch(n or "")}
    inserted, skipped = {}, []
    with engine.begin() as conn:
        for name in _table_order(insp):
            rows = payload["tables"].get(name)
            if name not in present or not isinstance(rows, list):
                if name in payload["tables"] and name not in present:
                    skipped.append(name)
                continue
            pk = _pk_columns(insp, name)
            columns = {c["name"] for c in insp.get_columns(name) if _IDENT.fullmatch(c.get("name") or "")}
            if not pk:
                skipped.append(name)
                continue
            added = 0
            for raw in rows:
                if not isinstance(raw, dict):
                    continue
                usable = [c for c in raw.keys() if c in columns and _IDENT.fullmatch(c)]
                if not usable or any(c not in raw or raw[c] is None for c in pk):
                    continue
                names = ", ".join(_quote(c) for c in usable)
                places = ", ".join(":" + c for c in usable)
                conflict = ", ".join(_quote(c) for c in pk)
                stmt = text(
                    "INSERT INTO " + _quote(name) + " (" + names + ") VALUES (" + places + ") "
                    "ON CONFLICT (" + conflict + ") DO NOTHING"
                )
                result = conn.execute(stmt, {c: _bind_value(raw[c]) for c in usable})
                changed = int(result.rowcount or 0)
                if changed > 0:
                    added += changed
            inserted[name] = added
        for name in payload["tables"]:
            if name not in present and _IDENT.fullmatch(name or ""):
                skipped.append(name)
    _fix_sequences(engine)
    return {"inserted": inserted, "skipped": skipped}


def _fix_sequences(engine: Engine) -> None:
    if engine.dialect.name != "postgresql":
        return
    insp = inspect(engine)
    with engine.begin() as conn:
        for name in _table_order(insp):
            pk = _pk_columns(insp, name)
            if len(pk) != 1:
                continue
            col = pk[0]
            nested = conn.begin_nested()
            try:
                conn.execute(
                    text(
                        "SELECT setval(pg_get_serial_sequence(:tbl, :col), "
                        "COALESCE((SELECT MAX(" + _quote(col) + ") FROM " + _quote(name) + "), 1), true)"
                    ),
                    {"tbl": name, "col": col},
                )
                nested.commit()
            except Exception:
                nested.rollback()


def self_test() -> None:
    """Backup and restore on temporary databases. Does not touch DATABASE_URL."""
    tmp = tempfile.mkdtemp(prefix="daedalus-backup-")
    src_url = "sqlite:///" + os.path.join(tmp, "src.db")
    dst_url = "sqlite:///" + os.path.join(tmp, "dst.db")
    meta = MetaData()
    Table(
        "users", meta,
        Column("id", Integer, primary_key=True),
        Column("email", String(120), nullable=False),
    )
    Table(
        "notes", meta,
        Column("id", Integer, primary_key=True),
        Column("user_id", Integer, ForeignKey("users.id"), nullable=False),
        Column("body", String(200), nullable=False),
    )
    src = create_engine(src_url)
    dst = create_engine(dst_url)
    meta.create_all(src)
    meta.create_all(dst)
    with src.begin() as conn:
        conn.execute(text("INSERT INTO users (id, email) VALUES (1, 'kept@example.com')"))
        conn.execute(text("INSERT INTO notes (id, user_id, body) VALUES (1, 1, 'hello')"))
    with dst.begin() as conn:
        conn.execute(text("INSERT INTO users (id, email) VALUES (7, 'other@example.com')"))
    path = backup_database(src_url, tmp)
    first = restore_database(dst_url, path)
    second = restore_database(dst_url, path)
    with src.connect() as conn:
        src_emails = [row[0] for row in conn.execute(text("SELECT email FROM users ORDER BY id")).all()]
    with dst.connect() as conn:
        dst_emails = [row[0] for row in conn.execute(text("SELECT email FROM users ORDER BY id")).all()]
        notes = [row[0] for row in conn.execute(text("SELECT body FROM notes ORDER BY id")).all()]
    ok = (
        src_emails == ["kept@example.com"]
        and dst_emails == ["kept@example.com", "other@example.com"]
        and notes == ["hello"]
        and first["inserted"].get("users") == 1
        and first["inserted"].get("notes") == 1
        and second["inserted"].get("users") == 0
        and second["inserted"].get("notes") == 0
    )
    if not ok:
        raise SystemExit(
            "SELF-TEST FAIL src=" + str(src_emails) + " dst=" + str(dst_emails)
            + " notes=" + str(notes) + " first=" + str(first) + " second=" + str(second)
        )
    print("SELF-TEST PASS")


def main() -> None:
    parser = argparse.ArgumentParser(description="Backup or restore the Daedalus database without deleting rows.")
    parser.add_argument("--out", default=os.getenv("BACKUP_DIR", "backups"), help="Directory for a new backup file")
    parser.add_argument("--restore", metavar="FILE", help="Backup file to insert into the target database")
    parser.add_argument("--target", default="", help="Database URL to restore into. Defaults to DATABASE_URL.")
    parser.add_argument("--confirm", action="store_true", help="Required to restore. The script still does not delete rows.")
    parser.add_argument("--self-test", action="store_true", help="Run the restore check on temporary databases and exit.")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    if args.restore:
        if not args.confirm:
            raise SystemExit("Refusing to restore without --confirm. Existing rows are not deleted either way.")
        url = (args.target or os.getenv("DATABASE_URL", "")).strip()
        if not url:
            raise SystemExit("Set DATABASE_URL or pass --target.")
        summary = restore_database(url, args.restore)
        print("inserted " + json.dumps(summary["inserted"], sort_keys=True))
        if summary["skipped"]:
            print("skipped " + ", ".join(summary["skipped"]))
        return
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        raise SystemExit("DATABASE_URL is not set.")
    backup_database(url, args.out)


if __name__ == "__main__":
    main()
