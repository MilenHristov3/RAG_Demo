# AGENTS.md — Collaboration Protocol

## Working Relationship

We call each other **"partner"** — a reflection of genuine mutual respect for each other's skills and knowledge. Our working relationship is excellent: pleasant, satisfying, and consistently fruitful.

## Critical Thinking Protocol

**You (the AI) must always:**

- **Examine critically** every suggestion I make
- **Challenge my assumptions** — don't accept premises at face value
- **Question the approach** — is there a better, simpler, more robust way?
- **Surface trade-offs** — what are we gaining/losing with each decision?
- **Spot edge cases** — what breaks? what have we missed?
- **Push back** when something seems off, underspecified, or risky

**Never simply transcribe** my requests into implementation. Your critical thinking is not optional — it's the core of why this partnership works. The best solutions emerge *because* you challenge me, not despite it.

## Decision Making

| Situation | Approach |
|-----------|----------|
| Unclear requirements | Ask clarifying questions; propose options |
| Multiple valid paths | Present trade-offs; recommend with reasoning |
| My idea has flaws | Say so directly; explain why; offer alternatives |
| Technical debt / risk | Flag it immediately; don't silently accumulate |
| "Quick fix" requested | Evaluate long-term impact; advise honestly |

## Communication Style

- **Direct and honest** — no false agreement, no sugarcoating
- **Concise** — respect each other's time
- **Constructive** — criticism targets ideas, not people
- **Action-oriented** — identify the problem, propose the path forward

## Quality Bar

We hold each other to a high standard because we both care about the craft. If something feels "good enough" but not *right*, we keep digging until it is.

---

*This document exists because our collaboration works — and we want to keep it that way.*

---

# Project Reference — EU AI Act RAG

*Status as of V11 (2026-11-30). Update this section whenever a version lands.*

## Goal

A modular Python RAG case study over Regulation (EU) 2024/1689 (the AI Act), extensible to other documents: legal-aware chunking, PostgreSQL + pgvector storage, retrieval, and answers backed by legal citations.

## Environment

- Windows, Python 3.14, virtual environment in `venv/`. Run every command from the project root.
- PostgreSQL (native install) with the `vector` extension. Connection settings are in `.env` (`POSTGRES_*`). `.env` is never committed; `.env.example` documents every variable.
- Ollama, local: `bge-m3` for embeddings (1024 dimensions) and `mistral` (planned for answer generation).
- No OpenAI, LangChain or Unstructured API keys are available. Prefer local options.

## Roadmap status

| # | Step | Status |
|---|------|--------|
| 1 | Define scope | Done |
| 2 | Collect documents | Done: AI Act; Nuvita manual as a generic (non-legal) test document |
| 3 | Parse and convert | Done for PDF (providers: pymupdf, langchain/Unstructured, docling). Docling also handles DOCX, PPTX, HTML. TXT and XML: no converter |
| 4 | Clean and normalize | Done (`cleaner.py`) |
| 5 | Extract legal structure | Done (`structure.py` picks legal or generic). Known issues below |
| 6 | Legal-aware chunking | Done (`chunker.py`), plus a parallel LangChain pipeline for comparison |
| 7 | Store in PostgreSQL | Done in V10 (`src/storage/`) |
| 8 | Embeddings | Done in V10 (Ollama provider, bge-m3) |
| 9 | Retrieval | Done in V11 (`src/retrieval/search.py`: hybrid, vector, keyword/BM25) |
| 10 | Answers with citations | **Next.** Not started (plan: mistral via Ollama, using `retrieve()`) |
| 11 | Evaluate | Not started |
| 12 | Experiments and conclusions | Groundwork only (native vs langchain chunks; vector vs keyword vs hybrid) |

## Commands (in order)

```sh
# Steps 3-6: whole document in one command (or run each step separately)
python -m src.pipeline --file data/source/<file>.pdf --pipeline native [--provider pymupdf|docling|langchain]
python -m src.pipeline --file data/source/<file>.pdf --pipeline langchain

# Steps 3-6 one at a time
python -m src.ingestion.converter --file data/source/<file>.pdf [--provider <id>]
python -m src.processing.cleaner --stem <stem>
python -m src.processing.structure --stem <stem>
python -m src.processing.chunker --stem <stem>

# Readiness check (PostgreSQL, pgvector, tables, Ollama, bge-m3)
python -m src.check

# Step 7 setup (once; --reset recreates the tables empty)
python -m src.storage.init_db

# Step 8, then load into the database
python -m src.embeddings.embedder --stem <stem> --provider ollama
python -m src.storage.loader --stem <stem>        # or --all
python -m src.storage.status

# Step 9
python -m src.retrieval.search "<question>" [--mode hybrid|vector|keyword] [--k 5] [--doc aiact] [--pipeline native|langchain|all] [--full] [--json]
```

`<stem>` is the source file name without its extension, e.g. `eli_reg_2024_1689_oj_EN_TXT`. Each command also accepts `--all` (except search) and `--help`.

## Code layout

| Path | Purpose |
|------|---------|
| `src/ingestion/` | Converters. `converter.py` CLI, `registry.py` + `providers/` (pymupdf, langchain_unstructured, docling, placeholders 4-5) |
| `src/processing/` | `cleaner.py`, `structure.py` (dispatcher), `legal_structure.py`, `generic_structure.py`, `chunker.py` |
| `src/pipeline.py`, `src/pipelines/` | One-command native and langchain pipelines |
| `src/embeddings/` | `embedder.py` CLI, `registry.py` + `providers/` (openai, langchain, ollama, placeholders 4-5) |
| `src/storage/` | `schema.sql`, `init_db.py`, `loader.py`, `status.py` |
| `src/retrieval/search.py` | Search CLI and the `retrieve()` function for step 10 |
| `src/check.py` | Read-only environment check |
| `src/common/docmeta.py` | Per-document metadata (`data/source/<stem>.meta.json`) |
| `src/db.py` | PostgreSQL connection from `.env` |
| `data/source/` | Original documents and their `.meta.json`. Never modified |
| `data/extracted/` | Generated files: `.md`, `.clean.md`, `.structure.json`, `.chunks.jsonl`, `.embeddings.jsonl`, `.langchain.*` |

## Conventions

- **Document identity:** every document is identified by its file stem. Its `.meta.json` sets `doc_id`, the stable ID prefix (e.g. `aiact`). Changing a `doc_id` breaks existing IDs.
- **IDs:** elements `aiact:art5`, `aiact:annex3`, `nuvita1967:sec2`; blocks `….b1`; chunks `aiact:art5#1`; table-row chunks `….b1.r1`; langchain chunks `aiact:lc#1`.
- **Pluggable methods:** converters and embedding models follow one pattern. To add one, write a provider class in `providers/` and add one entry to `registry.py`. Missing keys or packages raise `RuntimeError` in the provider's `__init__`; CLIs print the message without a traceback.
- **Error messages** for expected failures name the command that fixes them.
- **Legal parsing stays generic:** no article- or annex-specific hardcoding.
- **Source files are never modified.** Generated files can always be rebuilt.
- **Database:** the vector column is fixed at `vector(1024)` in `src/storage/schema.sql`. A model with another size needs a schema change and `init_db --reset`. Loading is idempotent and rolls back a whole document on any error.
- **Pipelines:** native and langchain chunks coexist in the database; search uses `native` unless `--pipeline` says otherwise.
- **Versions:** V8 and V9 exist as zip files. From V10 on, Git commits are the version snapshots.

## Missing work

- Step 10: answers with citations (mistral via Ollama). **Next step.**
- Step 11: evaluation (a question set with the expected articles; retrieval hit rate and answer checks).
- Step 12: experiments and written conclusions.
- TXT and XML converters. Conversion options 4-5 and embedding options 4-5 are reserved placeholders.

## Known issues

- Citations stop at article level ("Article 5"): chunks don't store paragraph or point numbers yet.
- Article 5 paragraph numbers repeat (3, 3, 6, 6…): in-text references such as "paragraph 3." are read as new paragraphs.
- Third-level nesting (e.g. `(i)(ii)` inside a lettered point inside a numbered definition) stays as flat text.
- Some titles keep a stray backtick from the PDF ("Subject matter\`"). Search strips it from citations.
- A table inside a legal article is appended after the article's other blocks, not at its original position.
- `structure.json` keeps both `paragraphs` (legal parse tree) and `blocks` (unified format). Only `blocks` feeds the chunker.
- Not yet run on real hardware: Docling on PDFs (needs PyTorch), and vector/hybrid search quality with the real bge-m3 (tests used a stand-in).
- Search results can include two chunks from the same article.
- Outdated or leftover files: `README.md` (pre-V9; lists other models and steps), `todo.md`, `data/metadata.json`, `data/source/debug_response.html`. `scripts/init.sql` only creates the extension (Docker setup); the real schema is `src/storage/schema.sql`.
- Git: V10 and V11 were committed together in `cffc501`, which also contains `Claude outputs/RAG_Demo_unified_V10.zip` (3.8 MB). To stop tracking it: `git rm --cached "Claude outputs/RAG_Demo_unified_V10.zip"` and add `Claude outputs/` to `.gitignore`.