"""
Pipeline "native": the project's own end-to-end route, in one command.

    convert (chosen provider) -> clean -> structure -> chunk

Each step is the same module you can still run on its own
(converter.py, cleaner.py, structure.py, chunker.py); this just chains
them for one file and stops with a clear message if a step produced
nothing. The chunks keep their legal identity (aiact:art5.b2, chapter,
article, annex, table rows) because structure.py does the structuring.

Output: data/extracted/<stem>.chunks.jsonl
"""

from __future__ import annotations

from pathlib import Path

EXTRACTED_DIR = Path("data/extracted")


def _require(path: Path, step: str) -> bool:
    if path.exists():
        return True

    print(f"\nStopped: {step} did not produce {path}.")
    return False


def run(input_path: Path, provider_id: str | None = None, **_unused) -> bool:
    from src.ingestion import converter
    from src.processing import chunker, cleaner, structure

    stem = input_path.stem
    file_type = input_path.suffix.lstrip(".").lower()

    print(f"\n[1/4] Converting {input_path.name} to Markdown")

    if not converter.convert_file_by_type(
        input_path, file_type, provider_id=provider_id
    ):
        return False

    if not _require(EXTRACTED_DIR / f"{stem}.md", "conversion"):
        return False

    print("\n[2/4] Cleaning")
    cleaner.run_for_stem(stem)

    if not _require(EXTRACTED_DIR / f"{stem}.clean.md", "cleaning"):
        return False

    print("\n[3/4] Extracting structure")
    structure.run_for_stem(stem)

    if not _require(EXTRACTED_DIR / f"{stem}.structure.json", "structure extraction"):
        return False

    print("\n[4/4] Chunking")
    chunker.run_for_stem(stem)

    return _require(EXTRACTED_DIR / f"{stem}.chunks.jsonl", "chunking")
