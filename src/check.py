"""
Check that this machine is ready for embeddings and the database.
Read-only: it changes nothing, it only reports.

Usage:
    python -m src.check

Checks, each with a fix when it fails:
    1. .env has the PostgreSQL settings
    2. PostgreSQL accepts the connection
    3. the pgvector extension is installed in that database
    4. the RAG tables exist (python -m src.storage.init_db)
    5. Ollama is running
    6. the embedding model (OLLAMA_EMBEDDING_MODEL, default bge-m3) is pulled
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv  # noqa: E402

DB_VARS = ["POSTGRES_HOST", "POSTGRES_PORT", "POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD"]

results: list[bool] = []


def report(ok: bool, label: str, detail: str = "") -> bool:
    mark = "OK  " if ok else "FAIL"
    print(f"[{mark}] {label}" + (f" — {detail}" if detail else ""))
    results.append(ok)
    return ok


def check_database() -> None:
    missing = [v for v in DB_VARS if not os.getenv(v)]

    if not report(
        not missing,
        ".env PostgreSQL settings",
        f"empty: {', '.join(missing)}" if missing else os.getenv("POSTGRES_DB", ""),
    ):
        return

    try:
        from src.storage.init_db import RAG_TABLES, connect, existing_tables

        with connect() as conn:
            report(True, "PostgreSQL connection")

            with conn.cursor() as cur:
                cur.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
                row = cur.fetchone()

            if not report(
                row is not None,
                "pgvector extension",
                row[0] if row else "not installed in this database; as a superuser run: CREATE EXTENSION vector;",
            ):
                return

            missing_tables = [t for t in RAG_TABLES if t not in existing_tables(conn)]
            report(
                not missing_tables,
                "RAG tables",
                "all 4 present" if not missing_tables
                else f"missing {', '.join(missing_tables)}; run: python -m src.storage.init_db",
            )
    except ImportError as exc:
        report(False, "PostgreSQL connection", f"package missing ({exc}); run: pip install -r requirements.txt")
    except RuntimeError as exc:
        report(False, "PostgreSQL connection", str(exc))


def check_ollama() -> None:
    import requests

    base_url = (os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434").rstrip("/")
    model = os.getenv("OLLAMA_EMBEDDING_MODEL") or "bge-m3"

    try:
        response = requests.get(f"{base_url}/api/tags", timeout=5)
        response.raise_for_status()
    except requests.RequestException:
        report(False, "Ollama", f"not reachable at {base_url}; open the Ollama app or run: ollama serve")
        return

    installed = sorted(m.get("name", "") for m in response.json().get("models", []))
    report(True, "Ollama", f"{base_url}, models: {', '.join(installed) or 'none'}")

    present = model in installed or f"{model}:latest" in installed
    report(
        present,
        f"embedding model '{model}'",
        "installed" if present else f"not pulled; run: ollama pull {model}",
    )


def main() -> None:
    load_dotenv()

    print("Checking database...")
    check_database()
    print("\nChecking Ollama...")
    check_ollama()

    failed = results.count(False)
    print()

    if failed:
        print(f"{failed} check(s) failed — fix them in order, top first.")
        sys.exit(1)

    print("All checks passed. Next, for each document:")
    print("  python -m src.embeddings.embedder --stem <stem> --provider ollama")
    print("  python -m src.storage.loader --stem <stem>")


if __name__ == "__main__":
    main()
