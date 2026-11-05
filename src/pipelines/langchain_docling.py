"""
Pipeline "langchain": a parallel end-to-end route built from
LangChain / Docling tools instead of the project's own steps.

    Docling loader (via LangChain) -> MarkdownHeaderTextSplitter
    -> RecursiveCharacterTextSplitter -> chunks

It deliberately skips cleaner.py, structure.py and chunker.py. That is
what makes it a useful comparison against the native pipeline — and
what it costs: there is no legal structure. Chunks carry a heading
path (section_path) taken from the Markdown headings, NOT Chapter /
Article / paragraph / point / Annex identity, and a table stays inside
whichever chunk it falls in rather than being split into one record per
row. Fine for manuals and similar documents; for the AI Act, expect
weaker citations.

Output (kept apart from the native pipeline's files so both can
coexist and be compared):
    data/extracted/<stem>.langchain.md            (Docling's Markdown, for inspection)
    data/extracted/<stem>.langchain.chunks.jsonl  (same fields as native chunks)

To embed these chunks with the existing embedder, pass the suffix in the stem:
    python -m src.embeddings.embedder --stem <stem>.langchain

Needs: pip install langchain-docling docling langchain-text-splitters
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

EXTRACTED_DIR = Path("data/extracted")

DEFAULT_CHUNK_SIZE = 1200  # same budget as the native chunker's MAX_CHARS
DEFAULT_CHUNK_OVERLAP = 100

HEADERS_TO_SPLIT_ON = [
    ("#", "h1"),
    ("##", "h2"),
    ("###", "h3"),
    ("####", "h4"),
]


def run(
    input_path: Path,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
    **_unused,
) -> bool:
    try:
        from langchain_text_splitters import (
            MarkdownHeaderTextSplitter,
            RecursiveCharacterTextSplitter,
        )
    except ImportError as exc:
        raise RuntimeError(
            "The 'langchain-text-splitters' package is required for this "
            "pipeline. Install it with: pip install langchain-text-splitters"
        ) from exc

    from src.common.docmeta import load_metadata
    from src.ingestion.providers.docling_langchain import (
        DoclingConversionProvider,
    )

    stem = input_path.stem
    metadata = load_metadata(stem)

    markdown_path = EXTRACTED_DIR / f"{stem}.langchain.md"
    chunks_path = EXTRACTED_DIR / f"{stem}.langchain.chunks.jsonl"

    print(f"\n[1/2] Loading {input_path.name} with Docling (via LangChain)")

    # Reuses the Docling provider so its missing-package / missing-model
    # messages are identical. Only the Markdown is kept; the JSON and
    # links files that provider also writes are not needed here.
    with tempfile.TemporaryDirectory() as scratch:
        DoclingConversionProvider().convert(
            input_path=input_path,
            markdown_path=markdown_path,
            json_path=Path(scratch) / "unused.json",
            links_path=Path(scratch) / "unused.links.json",
        )

    markdown = markdown_path.read_text(encoding="utf-8")

    print(
        f"\n[2/2] Splitting with LangChain "
        f"(headers, then {chunk_size} chars / {chunk_overlap} overlap)"
    )

    sections = MarkdownHeaderTextSplitter(
        headers_to_split_on=HEADERS_TO_SPLIT_ON,
        strip_headers=False,  # keep headings in the text: better retrieval
    ).split_text(markdown)

    pieces = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    ).split_documents(sections)

    chunks = []

    for piece in pieces:
        text = piece.page_content.strip()

        if not text:
            continue

        path = [
            piece.metadata[key]
            for _, key in HEADERS_TO_SPLIT_ON
            if piece.metadata.get(key)
        ]

        chunks.append(
            {
                "doc_id": metadata.doc_id,
                "doc_title": metadata.title,
                "element_id": None,
                "element_type": "langchain_chunk",
                "element_number": None,
                "element_title": path[-1] if path else None,
                "section_path": path,
                "chunk_id": f"{metadata.doc_id}:lc#{len(chunks) + 1}",
                "block_ids": [],
                "text": text,
                "pipeline": "langchain",
            }
        )

    if not chunks:
        print(f"\nStopped: no chunks were produced for {input_path.name}.")
        return False

    chunks_path.write_text(
        "\n".join(json.dumps(c, ensure_ascii=False) for c in chunks),
        encoding="utf-8",
    )

    print(f"\nMarkdown: {markdown_path}")
    print(f"Chunks:   {chunks_path}")
    print(f"Chunks written: {len(chunks)}")

    return True
