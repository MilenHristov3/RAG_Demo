"""
Load a document's processed files into PostgreSQL (roadmap step 7).

For one document stem it reads, from data/source/ and data/extracted/:
    <stem>.meta.json                      -> documents
    <stem>.structure.json                 -> elements          (native pipeline)
    <stem>.chunks.jsonl                   -> chunks            (pipeline 'native')
    <stem>.langchain.chunks.jsonl         -> chunks            (pipeline 'langchain')
    <stem>.embeddings.jsonl               -> chunk_embeddings  (for the native chunks)
    <stem>.langchain.embeddings.jsonl     -> chunk_embeddings  (for the langchain chunks)
Missing files are skipped with a note; chunks can be loaded before
embeddings exist and the embeddings added by loading again later.

Re-running replaces that document's rows for the pipeline(s) loaded —
it never duplicates them — and everything for one document is loaded
in a single transaction: on any error nothing is changed.

An embedding whose chunk text has changed since it was made (you
re-ran the chunker but not the embedder) is skipped, with a message.

Usage:
    python -m src.storage.loader --stem <stem>
    python -m src.storage.loader --stem <stem> --pipeline native
    python -m src.storage.loader --all
    python -m src.storage.loader --stem <stem> --no-embeddings

Create the tables first: python -m src.storage.init_db
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.common.docmeta import list_source_stems, load_metadata  # noqa: E402
from src.storage.init_db import RAG_TABLES, connect, existing_tables  # noqa: E402

EXTRACTED_DIR = Path("data/extracted")

PIPELINE_FILES = {
    # pipeline -> suffix inserted before .chunks.jsonl / .embeddings.jsonl
    "native": "",
    "langchain": ".langchain",
}


def text_sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def vector_literal(values: list[float]) -> str:
    return "[" + ",".join(repr(float(v)) for v in values) + "]"


def embedding_column_dimensions(conn) -> int | None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT atttypmod FROM pg_attribute "
            "WHERE attrelid = 'chunk_embeddings'::regclass AND attname = 'embedding'"
        )
        row = cur.fetchone()

    return row[0] if row and row[0] > 0 else None


# ----------------------------------------------------------------
# Row builders
# ----------------------------------------------------------------


def element_row(element: dict, doc_id: str, position: int) -> tuple:
    chapter = element.get("chapter") or {}

    return (
        element["id"],
        doc_id,
        position,
        element.get("type", "section"),
        element.get("number"),
        element.get("title"),
        chapter.get("number"),
        chapter.get("title"),
        element.get("path"),
        json.dumps(element, ensure_ascii=False),
    )


def chunk_row(chunk: dict, pipeline: str, position: int) -> tuple:
    chapter = chunk.get("chapter") or {}

    return (
        chunk["chunk_id"],
        chunk["doc_id"],
        chunk.get("element_id"),
        pipeline,
        position,
        chunk.get("element_type"),
        chunk.get("element_number"),
        chunk.get("element_title"),
        chapter.get("number"),
        chapter.get("title"),
        chunk.get("section_path"),
        chunk.get("block_ids"),
        chunk["text"],
        text_sha1(chunk["text"]),
    )


# ----------------------------------------------------------------
# Loading one document
# ----------------------------------------------------------------


def load_stem(
    stem: str,
    pipelines: list[str],
    with_embeddings: bool = True,
    extracted_dir: Path = EXTRACTED_DIR,
) -> bool:
    metadata = load_metadata(stem)
    doc_id = metadata.doc_id

    structure_path = extracted_dir / f"{stem}.structure.json"
    structure = (
        json.loads(structure_path.read_text(encoding="utf-8"))
        if structure_path.exists()
        else None
    )

    # Which pipelines actually have a chunks file for this document.
    to_load = []

    for pipeline in pipelines:
        chunks_path = extracted_dir / f"{stem}{PIPELINE_FILES[pipeline]}.chunks.jsonl"

        if chunks_path.exists():
            to_load.append((pipeline, chunks_path))
        elif len(pipelines) == 1:
            print(f"SKIP {stem}: no {pipeline} chunks file at {chunks_path}.")

    if not to_load:
        if len(pipelines) > 1:
            print(f"SKIP {stem}: no chunks files found (run the pipeline first).")
        return False

    if any(p == "native" for p, _ in to_load) and structure is None:
        raise RuntimeError(
            f"{stem}: native chunks exist but {structure_path} is missing. "
            "Run: python -m src.processing.structure --stem " + stem
        )

    print(f"\n=== {stem}  (doc_id: {doc_id}) ===")

    with connect() as conn:
        missing = [t for t in RAG_TABLES if t not in existing_tables(conn)]

        if missing:
            raise RuntimeError(
                "These tables don't exist yet: " + ", ".join(missing)
                + ". Create them first: python -m src.storage.init_db"
            )

        dimensions = embedding_column_dimensions(conn)

        with conn.transaction(), conn.cursor() as cur:
            # ---- documents ------------------------------------------
            # If this file was loaded before under another doc_id (the
            # .meta.json changed), drop the old copy first.
            cur.execute(
                "DELETE FROM documents WHERE source_stem = %s AND doc_id <> %s "
                "RETURNING doc_id",
                (stem, doc_id),
            )

            for (old_id,) in cur.fetchall():
                print(f"Removed an older copy loaded as doc_id '{old_id}'.")

            cur.execute(
                """
                INSERT INTO documents (doc_id, source_stem, title, celex, eli,
                    language, publication_date, source, source_url, source_type,
                    structure_type, metadata, loaded_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())
                ON CONFLICT (doc_id) DO UPDATE SET
                    source_stem = EXCLUDED.source_stem,
                    title = EXCLUDED.title,
                    celex = EXCLUDED.celex,
                    eli = EXCLUDED.eli,
                    language = EXCLUDED.language,
                    publication_date = EXCLUDED.publication_date,
                    source = EXCLUDED.source,
                    source_url = EXCLUDED.source_url,
                    source_type = EXCLUDED.source_type,
                    structure_type = COALESCE(EXCLUDED.structure_type, documents.structure_type),
                    metadata = EXCLUDED.metadata,
                    loaded_at = now()
                """,
                (
                    doc_id,
                    stem,
                    metadata.title,
                    metadata.celex,
                    metadata.eli,
                    metadata.language,
                    metadata.publication_date,
                    metadata.source,
                    metadata.source_url,
                    metadata.source_type,
                    structure.get("structure_type") if structure else None,
                    json.dumps(metadata.extra, ensure_ascii=False),
                ),
            )

            # ---- elements (with the native pipeline only) -----------
            if any(p == "native" for p, _ in to_load):
                # Cascades to this document's native chunks + embeddings.
                cur.execute("DELETE FROM elements WHERE doc_id = %s", (doc_id,))
                cur.executemany(
                    """
                    INSERT INTO elements (element_id, doc_id, position, element_type,
                        number, title, chapter_number, chapter_title, section_path, data)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    [
                        element_row(e, doc_id, i)
                        for i, e in enumerate(structure.get("elements", []), start=1)
                    ],
                )
                print(f"elements:          {len(structure.get('elements', []))}")

            # ---- chunks + embeddings, per pipeline ------------------
            for pipeline, chunks_path in to_load:
                chunks = read_jsonl(chunks_path)

                wrong_doc = {c.get("doc_id") for c in chunks} - {doc_id}

                if wrong_doc:
                    raise RuntimeError(
                        f"{chunks_path.name} has chunks for doc_id "
                        f"{sorted(map(str, wrong_doc))}, but {stem}.meta.json "
                        f"says '{doc_id}'. Re-run the pipeline for this document."
                    )

                cur.execute(
                    "DELETE FROM chunks WHERE doc_id = %s AND pipeline = %s",
                    (doc_id, pipeline),
                )
                cur.executemany(
                    """
                    INSERT INTO chunks (chunk_id, doc_id, element_id, pipeline, position,
                        element_type, element_number, element_title, chapter_number,
                        chapter_title, section_path, block_ids, text, text_sha1)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    [chunk_row(c, pipeline, i) for i, c in enumerate(chunks, start=1)],
                )
                print(f"chunks ({pipeline}):{' ' * max(1, 9 - len(pipeline))}{len(chunks)}")

                if with_embeddings:
                    load_embeddings(
                        cur, stem, pipeline, chunks, dimensions, extracted_dir
                    )

    return True


def load_embeddings(cur, stem, pipeline, chunks, dimensions, extracted_dir) -> None:
    path = extracted_dir / f"{stem}{PIPELINE_FILES[pipeline]}.embeddings.jsonl"

    if not path.exists() or path.stat().st_size == 0:
        print(
            f"embeddings ({pipeline}): none — no {path.name} yet. Create it with: "
            f"python -m src.embeddings.embedder --stem {stem}{PIPELINE_FILES[pipeline]} "
            "--provider ollama   (then load again)"
        )
        return

    current = {c["chunk_id"]: text_sha1(c["text"]) for c in chunks}
    rows, unknown, stale = [], 0, 0
    models = set()

    for record in read_jsonl(path):
        chunk_id = record["chunk_id"]

        if chunk_id not in current:
            unknown += 1
            continue

        if record.get("text_sha1") and record["text_sha1"] != current[chunk_id]:
            stale += 1
            continue

        vector = record["embedding"]

        if dimensions and len(vector) != dimensions:
            raise RuntimeError(
                f"{path.name}: model '{record.get('model')}' produced "
                f"{len(vector)}-number vectors, but the database column holds "
                f"{dimensions}. Use a {dimensions}-dimension model (bge-m3 is "
                "1024), or change vector(...) in src/storage/schema.sql and run "
                "python -m src.storage.init_db --reset."
            )

        models.add(record.get("model") or "unknown")
        rows.append(
            (
                chunk_id,
                record.get("model") or "unknown",
                record.get("provider") or "unknown",
                vector_literal(vector),
            )
        )

    cur.executemany(
        """
        INSERT INTO chunk_embeddings (chunk_id, model, provider, embedding)
        VALUES (%s, %s, %s, %s::vector)
        ON CONFLICT (chunk_id, model) DO UPDATE SET
            provider = EXCLUDED.provider,
            embedding = EXCLUDED.embedding,
            created_at = now()
        """,
        rows,
    )

    model_names = ", ".join(sorted(models)) or "-"
    print(f"embeddings ({pipeline}): {len(rows)} of {len(chunks)} chunks (model: {model_names})")

    if stale:
        print(
            f"  SKIPPED {stale} embeddings made from older chunk text. Re-run: "
            f"python -m src.embeddings.embedder --stem {stem}{PIPELINE_FILES[pipeline]} "
            "--provider ollama"
        )

    if unknown:
        print(f"  SKIPPED {unknown} embeddings for chunk ids that no longer exist.")

    if len(rows) < len(chunks) and not stale:
        print(f"  {len(chunks) - len(rows)} chunks have no embedding yet.")


# ----------------------------------------------------------------
# CLI
# ----------------------------------------------------------------


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Load documents, chunks and embeddings into PostgreSQL."
    )
    parser.add_argument("--stem", help="Document stem (file name without extension).")
    parser.add_argument(
        "--all",
        action="store_true",
        help="Load every document found in data/source/.",
    )
    parser.add_argument(
        "--pipeline",
        choices=["all", *PIPELINE_FILES],
        default="all",
        help="Which pipeline's chunks to load (default: every one that has a file).",
    )
    parser.add_argument(
        "--no-embeddings",
        action="store_true",
        help="Load documents and chunks only.",
    )
    parser.add_argument("--extracted-dir", default=str(EXTRACTED_DIR))
    return parser


def main() -> None:
    parser = build_arg_parser()
    args = parser.parse_args()

    if not args.stem and not args.all:
        parser.error("Provide --stem <name> or --all.")

    pipelines = list(PIPELINE_FILES) if args.pipeline == "all" else [args.pipeline]
    stems = list_source_stems() if args.all else [args.stem]
    loaded = 0

    try:
        for stem in stems:
            if load_stem(
                stem,
                pipelines,
                with_embeddings=not args.no_embeddings,
                extracted_dir=Path(args.extracted_dir),
            ):
                loaded += 1
    except RuntimeError as exc:
        print(f"ERROR: {exc}")
        print("Nothing was changed for that document (the load was rolled back).")
        sys.exit(1)

    print(f"\nLoaded {loaded} document(s). See what's in the database: python -m src.storage.status")


if __name__ == "__main__":
    main()
