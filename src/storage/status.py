"""
Show what's loaded in the database: documents, chunks per pipeline,
and how many chunks have an embedding per model. Read-only.

Usage:
    python -m src.storage.status
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.storage.init_db import RAG_TABLES, connect, existing_tables  # noqa: E402

QUERY = """
SELECT d.doc_id,
       d.source_stem,
       d.structure_type,
       (SELECT count(*) FROM elements e WHERE e.doc_id = d.doc_id) AS elements,
       c.pipeline,
       count(DISTINCT c.chunk_id) AS chunks,
       count(DISTINCT ce.chunk_id) AS embedded,
       string_agg(DISTINCT ce.model, ', ') AS models
FROM documents d
LEFT JOIN chunks c ON c.doc_id = d.doc_id
LEFT JOIN chunk_embeddings ce ON ce.chunk_id = c.chunk_id
GROUP BY d.doc_id, d.source_stem, d.structure_type, c.pipeline
ORDER BY d.doc_id, c.pipeline
"""


def main() -> None:
    try:
        with connect() as conn:
            missing = [t for t in RAG_TABLES if t not in existing_tables(conn)]

            if missing:
                print(
                    "Tables missing: " + ", ".join(missing)
                    + ". Create them with: python -m src.storage.init_db"
                )
                return

            with conn.cursor() as cur:
                cur.execute(QUERY)
                rows = cur.fetchall()
    except RuntimeError as exc:
        print(f"ERROR: {exc}")
        sys.exit(1)

    if not rows:
        print("The database is empty. Load a document: python -m src.storage.loader --stem <stem>")
        return

    header = f"{'doc_id':<14}{'type':<9}{'elements':>9}  {'pipeline':<10}{'chunks':>7}{'embedded':>10}  models"
    print(header)
    print("-" * len(header))

    for doc_id, _stem, structure_type, elements, pipeline, chunks, embedded, models in rows:
        print(
            f"{doc_id:<14}{(structure_type or '-'):<9}{elements:>9}  "
            f"{(pipeline or '-'):<10}{chunks:>7}{embedded:>10}  {models or '-'}"
        )


if __name__ == "__main__":
    main()
