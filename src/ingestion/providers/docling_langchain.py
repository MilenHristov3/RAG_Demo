"""
Option 3: Docling, through LangChain's DoclingLoader.

Runs locally — no API key, nothing leaves the machine. Docling parses
PDF, DOCX, PPTX and HTML (among others) into one unified document
model with layout and tables, and DoclingLoader's MARKDOWN export hands
back the whole document as Markdown, which is what the rest of the
pipeline (cleaner.py, structure.py) consumes.

Install (both are needed for PDFs — `langchain-docling` alone installs
only the LangChain wrapper, not the PDF parsing/layout models):
    pip install langchain-docling docling

No .env variables are required.

Expect the first PDF run to download Docling's layout models and to be
noticeably slower than option 1 (PyMuPDF); it needs PyTorch.

Missing packages are raised as RuntimeError, same convention as the
other providers, so converter.py shows a message instead of a traceback.
"""

from __future__ import annotations

import json
from pathlib import Path

from src.ingestion.base import ConversionProvider

INSTALL_HINT = (
    "Install them with: pip install langchain-docling docling "
    "(PDF conversion also needs PyTorch, which `docling` installs)."
)


class DoclingConversionProvider(ConversionProvider):
    id = "docling"
    label = "Docling via LangChain (local, open source, many formats)"
    supported_types = frozenset({"pdf", "docx", "pptx", "html"})

    def __init__(self) -> None:
        try:
            from langchain_docling import DoclingLoader
            from langchain_docling.loader import ExportType
        except ImportError as exc:
            raise RuntimeError(
                "The 'langchain-docling' package is required for this "
                f"provider. {INSTALL_HINT}"
            ) from exc

        self._loader_cls = DoclingLoader
        self._export_type = ExportType.MARKDOWN

    def convert(
        self,
        input_path: Path,
        markdown_path: Path,
        json_path: Path,
        links_path: Path,
    ) -> None:
        print(f"Reading {input_path.suffix.lstrip('.').upper()} via Docling: {input_path}")

        loader = self._loader_cls(
            file_path=str(input_path),
            export_type=self._export_type,
        )

        try:
            documents = loader.load()
        except ImportError as exc:
            # Docling imports its per-format parsers and the PDF
            # layout model lazily, so a missing extra only shows up
            # here, on the first file of that type.
            raise RuntimeError(
                f"Docling is installed but a component needed for "
                f"{input_path.suffix} files is missing ({exc}). {INSTALL_HINT}"
            ) from exc
        except Exception as exc:  # noqa: BLE001 — any parse/model-download
            # failure becomes a clean message, like the other providers.
            raise RuntimeError(f"Docling conversion failed for {input_path}: {exc}") from exc

        markdown = "\n\n".join(
            doc.page_content for doc in documents if doc.page_content.strip()
        )

        if not markdown.strip():
            raise RuntimeError(f"Docling returned no content for {input_path}.")

        markdown_path.parent.mkdir(parents=True, exist_ok=True)
        markdown_path.write_text(markdown, encoding="utf-8")

        # Inspection/debugging only, same role as the other providers'
        # json_path: whatever metadata Docling attached to each document.
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(
            json.dumps(
                [{"metadata": doc.metadata} for doc in documents],
                ensure_ascii=False,
                indent=2,
                default=str,
            ),
            encoding="utf-8",
        )

        # Markdown export doesn't carry link coordinates the way
        # PyMuPDF's extract_links does — write a labelled, empty file
        # rather than silently omitting it.
        links_path.parent.mkdir(parents=True, exist_ok=True)
        links_path.write_text(
            json.dumps(
                {
                    "note": (
                        "Link extraction is not available via the "
                        "Docling conversion method."
                    ),
                    "links": [],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        print(f"Markdown:  {markdown_path}")
        print(f"JSON:      {json_path}")
        print("Conversion completed (Docling).")
