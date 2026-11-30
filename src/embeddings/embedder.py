"""
Turn a document's *.chunks.jsonl (see src/processing/chunker.py) into
*.embeddings.jsonl — one vector per chunk — using whichever embedding
provider the user picks (see src/embeddings/registry.py for the list).

Usage:
    # interactive — prints a numbered menu and asks you to pick one
    python -m src.embeddings.embedder --stem <name>

    # non-interactive — skips the menu
    python -m src.embeddings.embedder --stem <name> --provider openai
    python -m src.embeddings.embedder --all --provider langchain

    # just see what's available, without embedding anything
    python -m src.embeddings.embedder --list-providers
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.common.docmeta import list_source_stems  # noqa: E402
from src.embeddings.registry import PROVIDERS, get_provider_spec  # noqa: E402

EXTRACTED_DIR = Path("data/extracted")
BATCH_SIZE = 16


def print_provider_menu() -> None:
    print("Embedding providers:")

    for index, spec in enumerate(PROVIDERS, start=1):
        tag = "" if spec.implemented else "  [not yet implemented]"
        print(f"  {index}. {spec.label}  (--provider {spec.id}){tag}")


def prompt_for_provider() -> str:
    print_provider_menu()
    raw = input("Choose a provider (number): ").strip()

    try:
        index = int(raw) - 1

        if index < 0:
            raise ValueError

        return PROVIDERS[index].id
    except (ValueError, IndexError):
        print(f"'{raw}' is not one of the options above.")
        sys.exit(1)


def text_sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def embed_stem(
    stem: str,
    provider_id: str,
    extracted_dir: Path = EXTRACTED_DIR,
    batch_size: int = BATCH_SIZE,
) -> None:
    input_path = extracted_dir / f"{stem}.chunks.jsonl"

    if not input_path.exists():
        print(
            f"SKIP {stem}: no chunks file at {input_path} "
            "(run chunker.py first)."
        )
        return

    spec = get_provider_spec(provider_id)

    chunks = [
        json.loads(line)
        for line in input_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    if not chunks:
        print(f"SKIP {stem}: {input_path} has no chunks.")
        return

    # Providers do their setup (reading .env, creating an API client)
    # here, not at import time — so selecting "openai" never requires
    # langchain-openai to be installed, and vice versa, and this is
    # where a missing API key surfaces as a clear message.
    provider = spec.factory()

    output_path = extracted_dir / f"{stem}.embeddings.jsonl"

    # Write to a temporary file and swap it in only when every chunk is
    # done, so a crash mid-run (Ollama stopped, network error) never
    # leaves a half-written embeddings file behind.
    partial_path = output_path.with_name(output_path.name + ".partial")

    with partial_path.open("w", encoding="utf-8") as out:
        for start in range(0, len(chunks), batch_size):
            batch = chunks[start : start + batch_size]
            vectors = provider.embed([c["text"] for c in batch])
            done = min(start + batch_size, len(chunks))
            print(f"  embedded {done}/{len(chunks)} chunks", flush=True)

            for chunk, vector in zip(batch, vectors):
                out.write(
                    json.dumps(
                        {
                            "chunk_id": chunk["chunk_id"],
                            # Lets the database loader notice embeddings
                            # made from an older version of a chunk's text.
                            "text_sha1": text_sha1(chunk["text"]),
                            "provider": provider.id,
                            "model": provider.model,
                            "dimensions": len(vector),
                            "embedding": vector,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )

    partial_path.replace(output_path)

    print(f"Input:    {input_path}")
    print(f"Output:   {output_path}")
    print(f"Provider: {spec.label}")
    print(f"Chunks embedded: {len(chunks)}")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate vector embeddings for a document's chunks."
    )

    parser.add_argument("--stem", help="Document stem.")
    parser.add_argument(
        "--all",
        action="store_true",
        help="Process every document stem found in data/source/.",
    )
    parser.add_argument(
        "--provider",
        choices=[spec.id for spec in PROVIDERS],
        help="Skip the interactive menu and use this provider directly.",
    )
    parser.add_argument(
        "--list-providers",
        action="store_true",
        help="Print the available providers and exit.",
    )
    parser.add_argument("--extracted-dir", default=str(EXTRACTED_DIR))

    return parser


if __name__ == "__main__":
    args = build_arg_parser().parse_args()

    if args.list_providers:
        print_provider_menu()
        sys.exit(0)

    if not args.stem and not args.all:
        build_arg_parser().error("Provide --stem <name> or --all.")

    provider_id = args.provider or prompt_for_provider()
    extracted_dir = Path(args.extracted_dir)
    stems = list_source_stems() if args.all else [args.stem]

    try:
        for stem in stems:
            embed_stem(stem, provider_id, extracted_dir)
    except (RuntimeError, NotImplementedError) as exc:
        # Expected, actionable failures (missing API key, missing
        # package, unimplemented placeholder option) — show just the
        # message, not a full traceback.
        print(f"ERROR: {exc}")
        sys.exit(1)
