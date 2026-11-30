"""
Create the database tables and indexes (roadmap step 7).

Usage:
    python -m src.storage.init_db            create anything missing (safe to re-run)
    python -m src.storage.init_db --reset    drop the four RAG tables and recreate
                                             them empty (asks you to type 'yes')

Connection settings come from .env (POSTGRES_HOST, POSTGRES_PORT,
POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD) via src/db.py.
The schema itself is in src/storage/schema.sql.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

RAG_TABLES = ["chunk_embeddings", "chunks", "elements", "documents"]


def connect():
    """Open a connection, turning connection errors into a clear message."""

    import psycopg

    from src.db import get_connection

    try:
        return get_connection()
    except psycopg.OperationalError as exc:
        raise RuntimeError(
            "Cannot connect to PostgreSQL with the POSTGRES_* settings in "
            f".env. Check that PostgreSQL is running and the settings are "
            f"right. Details: {str(exc).strip()}"
        ) from exc


def existing_tables(conn) -> list[str]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = current_schema() AND table_name = ANY(%s)",
            (RAG_TABLES,),
        )
        found = {row[0] for row in cur.fetchall()}

    return [t for t in RAG_TABLES if t in found]


def init_db(reset: bool = False) -> None:
    sql = SCHEMA_PATH.read_text(encoding="utf-8")

    with connect() as conn:
        if reset:
            with conn.cursor() as cur:
                cur.execute(
                    "DROP TABLE IF EXISTS "
                    + ", ".join(RAG_TABLES)
                    + " CASCADE"
                )
            print("Dropped: " + ", ".join(RAG_TABLES))

        before = set(existing_tables(conn))

        with conn.cursor() as cur:
            cur.execute(sql)

        after = existing_tables(conn)

        with conn.cursor() as cur:
            cur.execute(
                "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
            )
            vector_version = cur.fetchone()[0]

    created = [t for t in after if t not in before]

    print(f"pgvector: {vector_version}")
    print("Tables:   " + ", ".join(after))

    if created:
        print("Created:  " + ", ".join(created))
    else:
        print("Nothing new to create — the schema was already in place.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Create the RAG database tables.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Drop the RAG tables (all loaded data) and recreate them empty.",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="With --reset: skip the confirmation prompt.",
    )
    args = parser.parse_args()

    if args.reset and not args.yes:
        answer = input(
            "This deletes ALL loaded documents, chunks and embeddings from the "
            "database (your files in data/ are not touched). Type 'yes' to continue: "
        ).strip()

        if answer != "yes":
            print("Cancelled.")
            return

    try:
        init_db(reset=args.reset)
    except RuntimeError as exc:
        print(f"ERROR: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
