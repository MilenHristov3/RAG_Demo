"""
Run a whole document through one end-to-end pipeline, in one command.

    native     convert -> clean -> structure -> chunk   (your own steps;
               chunks keep legal identity: article, annex, table rows)
    langchain  Docling loader -> LangChain splitters -> chunks
               (parallel route; heading-path citations only)

Both write a chunks .jsonl in the same format, so embeddings / database /
retrieval work with either, and the two can be compared on the same PDF.

Usage:
    python -m src.pipeline                          (interactive menus)
    python -m src.pipeline --list-pipelines
    python -m src.pipeline --file data/source/x.pdf --pipeline native
    python -m src.pipeline --file data/source/x.pdf --pipeline native --provider docling
    python -m src.pipeline --file data/source/x.pdf --pipeline langchain
    python -m src.pipeline --all --pipeline native
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.ingestion.registry import PROVIDERS  # noqa: E402

SOURCE_DIR = Path("data/source")


@dataclass
class PipelineSpec:
    id: str
    label: str
    outputs: str
    loader: Callable[[], Callable[..., bool]]
    uses_provider: bool = False


def _load_native():
    from src.pipelines.native import run

    return run


def _load_langchain():
    from src.pipelines.langchain_docling import run

    return run


PIPELINES: list[PipelineSpec] = [
    PipelineSpec(
        id="native",
        label="Native: convert -> clean -> structure -> chunk (legal-aware)",
        outputs="<stem>.chunks.jsonl",
        loader=_load_native,
        uses_provider=True,
    ),
    PipelineSpec(
        id="langchain",
        label="LangChain: Docling loader -> LangChain splitters (parallel, no legal structure)",
        outputs="<stem>.langchain.chunks.jsonl",
        loader=_load_langchain,
    ),
]

DEFAULT_PIPELINE_ID = PIPELINES[0].id


def get_pipeline_spec(pipeline_id: str) -> PipelineSpec:
    for spec in PIPELINES:
        if spec.id == pipeline_id:
            return spec

    known = ", ".join(p.id for p in PIPELINES)
    raise ValueError(f"Unknown pipeline '{pipeline_id}'. Known pipelines: {known}")


def supported_extensions() -> set[str]:
    """File types at least one implemented provider can convert."""

    return {
        ext
        for spec in PROVIDERS
        if spec.implemented
        for ext in spec.supported_types
    }


def list_source_files() -> list[Path]:
    extensions = supported_extensions()

    return sorted(
        f
        for f in SOURCE_DIR.glob("*.*")
        if f.suffix.lstrip(".").lower() in extensions
    )


def print_pipeline_menu() -> None:
    print()
    print("Pipelines:")

    for index, spec in enumerate(PIPELINES, start=1):
        print(f"  {index}. {spec.label}  (--pipeline {spec.id})")
        print(f"       output: data/extracted/{spec.outputs}")


def prompt_for_pipeline() -> str:
    print_pipeline_menu()
    raw = input(f"Choose a pipeline [1. {DEFAULT_PIPELINE_ID}]: ").strip()

    if not raw:
        return DEFAULT_PIPELINE_ID

    try:
        index = int(raw) - 1

        if index < 0:
            raise ValueError

        return PIPELINES[index].id
    except (ValueError, IndexError):
        print(f"'{raw}' is not one of the options above. Using default.")
        return DEFAULT_PIPELINE_ID


def prompt_for_file() -> Path | None:
    files = list_source_files()

    if not files:
        print(f"\nNo convertible files found in {SOURCE_DIR}/")
        return None

    print()
    print("Available files:")

    for index, file in enumerate(files, start=1):
        print(f"  {index}. {file.name}")

    print()
    raw = input("Select file: ").strip()

    try:
        index = int(raw) - 1

        if index < 0:
            raise ValueError

        return files[index]
    except (ValueError, IndexError):
        print("Invalid selection.")
        return None


def prompt_for_provider(file_type: str) -> str | None:
    from src.ingestion.converter import prompt_for_provider as ask

    return ask(file_type)


def run_one(
    input_path: Path,
    pipeline_id: str,
    provider_id: str | None,
    chunk_size: int | None,
    chunk_overlap: int | None,
) -> bool:
    spec = get_pipeline_spec(pipeline_id)

    if provider_id and not spec.uses_provider:
        print(
            f"NOTE: --provider is ignored by the '{spec.id}' pipeline "
            "(it always loads files with Docling)."
        )
        provider_id = None

    options = {}

    if chunk_size is not None:
        options["chunk_size"] = chunk_size

    if chunk_overlap is not None:
        options["chunk_overlap"] = chunk_overlap

    if options and spec.uses_provider:
        print(
            "NOTE: --chunk-size/--chunk-overlap only apply to the 'langchain' "
            "pipeline; the native chunker sizes its own chunks."
        )
        options = {}

    print()
    print(f"=== {input_path.name}  |  pipeline: {spec.id} ===")

    run = spec.loader()
    ok = run(input_path, provider_id=provider_id, **options)

    if ok:
        print(f"\nPipeline '{spec.id}' finished for {input_path.name}.")
        print(f"Output: data/extracted/{spec.outputs.replace('<stem>', input_path.stem)}")

    return ok


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run a document through one end-to-end pipeline. "
            "Runs interactively when no arguments are given."
        )
    )
    parser.add_argument("--file", help="Path to one file under data/source/.")
    parser.add_argument(
        "--all",
        action="store_true",
        help="Run every convertible file in data/source/.",
    )
    parser.add_argument(
        "--pipeline",
        choices=[spec.id for spec in PIPELINES],
        help="Which end-to-end pipeline to use. Default (non-interactive): native.",
    )
    parser.add_argument(
        "--provider",
        choices=[spec.id for spec in PROVIDERS],
        help="Native pipeline only: which converter provider to use for step 1.",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        help="LangChain pipeline only: max characters per chunk (default 1200).",
    )
    parser.add_argument(
        "--chunk-overlap",
        type=int,
        help="LangChain pipeline only: characters shared between chunks (default 100).",
    )
    parser.add_argument(
        "--list-pipelines",
        action="store_true",
        help="Print the available pipelines and exit.",
    )
    return parser


def main() -> None:
    args = build_arg_parser().parse_args()

    if args.list_pipelines:
        print_pipeline_menu()
        sys.exit(0)

    try:
        if args.all:
            files = list_source_files()

            if not files:
                print(f"No convertible files found in {SOURCE_DIR}/")
                return

            pipeline_id = args.pipeline or DEFAULT_PIPELINE_ID

            for file in files:
                run_one(file, pipeline_id, args.provider, args.chunk_size, args.chunk_overlap)

        elif args.file:
            input_path = Path(args.file)

            if not input_path.exists():
                print(f"ERROR: file not found: {input_path}")
                sys.exit(1)

            pipeline_id = args.pipeline or DEFAULT_PIPELINE_ID

            if not run_one(
                input_path, pipeline_id, args.provider, args.chunk_size, args.chunk_overlap
            ):
                sys.exit(1)

        else:
            pipeline_id = args.pipeline or prompt_for_pipeline()
            input_path = prompt_for_file()

            if input_path is None:
                return

            provider_id = args.provider

            if get_pipeline_spec(pipeline_id).uses_provider and not provider_id:
                provider_id = prompt_for_provider(
                    input_path.suffix.lstrip(".").lower()
                )

            run_one(input_path, pipeline_id, provider_id, args.chunk_size, args.chunk_overlap)

    except (RuntimeError, NotImplementedError) as exc:
        # Expected, actionable failures (missing key/package, unimplemented
        # option) — message only, same convention as converter.py/embedder.py.
        print(f"ERROR: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
