# User Guide — EU AI Act RAG

How to run the app: the one-time setup, the ways to process a document, every command with its options, and fixes for common errors.

All commands run from the project folder (`F:\RAG\RAG_Demo`) with the virtual environment active.

---

## 1. What the app does

```
PDF / DOCX / HTML        Markdown        cleaned text      structure        chunks        vectors        database        answers
data/source/   ──────▶  convert  ──────▶  clean  ──────▶  structure ──▶  chunk  ──────▶  embed  ──────▶  load  ──────▶  search
                         (step 3)         (step 4)         (step 5)       (step 6)        (step 8)        (step 7)       (step 9)
```

- **Steps 3–6** turn a document into retrieval chunks. Each AI Act chunk knows its article, annex and chapter.
- **Step 8** turns each chunk into a vector with a local model (`bge-m3` in Ollama).
- **Step 7** stores documents, chunks and vectors in PostgreSQL.
- **Step 9** finds the chunks that best answer a question, each with a citation.

Step 10 (writing an answer with Mistral) is not built yet.

---

## 2. One-time setup

```sh
:: 1. Activate the virtual environment
::    CMD:        venv\Scripts\activate
::    PowerShell: .\venv\Scripts\Activate.ps1

:: 2. Install the packages
pip install -r requirements.txt

:: 3. Pull the embedding model into Ollama (about 1.2 GB)
ollama pull bge-m3

:: 4. Check that everything is ready
python -m src.check

:: 5. Create the database tables
python -m src.storage.init_db
```

**`.env`** needs the five `POSTGRES_*` settings. The Ollama settings are optional; these are the defaults:

```env
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=eu_rag
POSTGRES_USER=postgres
POSTGRES_PASSWORD=<your password>
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_EMBEDDING_MODEL=bge-m3
```

`python -m src.check` should print `[OK  ]` six times. Each `[FAIL]` line says what to run to fix it.

---

## 3. Adding a document

1. Put the file in `data/source/`, for example `data/source/gdpr.pdf`.
2. Create `data/source/gdpr.meta.json` next to it:

```json
{
  "doc_id": "gdpr",
  "title": "Regulation (EU) 2016/679 (GDPR)",
  "celex": "32016R0679",
  "language": "EN",
  "source": "EUR-Lex",
  "source_url": "https://eur-lex.europa.eu/eli/reg/2016/679/oj",
  "source_type": "regulation"
}
```

- **`doc_id`** is the short, permanent prefix of every ID (`gdpr:art5`). Pick it once and don't change it.
- **`source_type`** of `regulation`, `directive`, `decision`, `legal`, `law` or `act` selects the legal parser (articles, annexes). Anything else, such as `manual`, selects the generic parser (sections, lists, tables).
- **To force a parser,** add `"structure_type": "legal"` or `"generic"`. Without `source_type` or `structure_type`, a document with three or more "Article N" headings is parsed as legal.
- **Leave out `celex`/`eli`** for non-legal documents.

Without a `.meta.json` the app still runs, but warns and invents an ID from the file name.

**The stem** is the file name without its extension (`gdpr`, `eli_reg_2024_1689_oj_EN_TXT`). Most commands take `--stem <stem>`.

---

## 4. Ways to run the app

### Way A — quickest: four commands per document (recommended)

```sh
python -m src.pipeline --file data/source/<file>.pdf --pipeline native
python -m src.embeddings.embedder --stem <stem> --provider ollama
python -m src.storage.loader --stem <stem>
python -m src.retrieval.search "your question"
```

The first command runs convert, clean, structure and chunk in one go, and stops with a message if a step fails.

### Way B — step by step

Useful when you change one step's code and only want to re-run from there.

```sh
python -m src.ingestion.converter --file data/source/<file>.pdf
python -m src.processing.cleaner --stem <stem>
python -m src.processing.structure --stem <stem>
python -m src.processing.chunker --stem <stem>
python -m src.embeddings.embedder --stem <stem> --provider ollama
python -m src.storage.loader --stem <stem>
python -m src.retrieval.search "your question"
```

Each step reads the previous step's file. If you re-run a step, re-run every step after it too, or later files go stale. The loader notices stale embeddings and skips them, with a message.

### Way C — interactive menus

Run these with no options and they ask what to do:

```sh
python -m src.ingestion.converter     :: file type -> file -> conversion method
python -m src.pipeline                :: pipeline -> file -> conversion method
python -m src.embeddings.embedder --stem <stem>     :: embedding model menu
python -m src.retrieval.search        :: asks questions one by one; empty line quits
```

### Way D — all documents at once

```sh
python -m src.pipeline --all --pipeline native
python -m src.embeddings.embedder --all --provider ollama
python -m src.storage.loader --all
```

`--all` processes every document in `data/source/`. It also works for `cleaner`, `structure` and `chunker`.

---

## 5. Choosing options

### Conversion method (step 3) — `--provider` on the converter and the native pipeline

| Option | What it is | Formats | Needs |
|---|---|---|---|
| `pymupdf` | **Default.** Local PyMuPDF / PyMuPDF4LLM | PDF | nothing extra |
| `docling` | Docling through LangChain; strong on tables | PDF, DOCX, PPTX, HTML | `pip install langchain-docling docling` (PyTorch for PDFs) |
| `langchain` | LangChain loader calling the hosted Unstructured API | PDF | `UNSTRUCTURED_API_KEY` in `.env` |
| `option4`, `option5` | Reserved, not implemented | — | — |

Without `--provider`, PDFs use `pymupdf` and DOCX/PPTX/HTML use `docling`. TXT and XML have no converter yet.

### Pipeline — `--pipeline` on `src.pipeline`

| Option | Steps | Chunks | Output |
|---|---|---|---|
| `native` | **Default.** convert → clean → structure → chunk | Legal-aware: article, annex, chapter; one chunk per table row | `<stem>.chunks.jsonl` |
| `langchain` | Docling loader → LangChain splitters | Heading path only; tables stay inside a chunk | `<stem>.langchain.chunks.jsonl` |

Use `native` for legal documents. `langchain` is a comparison baseline. It needs `pip install langchain-docling docling langchain-text-splitters`.

### Embedding model (step 8) — `--provider` on the embedder

| Option | Model | Needs |
|---|---|---|
| `ollama` | `bge-m3` (local, 1024 dims) | Ollama running, `ollama pull bge-m3` |
| `openai` | OpenAI embeddings | `OPENAI_API_KEY` |
| `langchain` | OpenAI embeddings through LangChain | `OPENAI_API_KEY` |
| `option4`, `option5` | Reserved | — |

Use `ollama`. The database expects 1024-number vectors, which is what `bge-m3` produces.

### Search mode (step 9) — `--mode` on search

| Option | How it finds chunks | Best for | Needs Ollama |
|---|---|---|---|
| `hybrid` | **Default.** Vector and keyword results merged | General questions | Yes |
| `vector` | By meaning (bge-m3) | Questions in your own words ("face scanning") | Yes |
| `keyword` | By words, BM25 ranking | Questions using the law's terms ("emotion recognition") | No |

---

## 6. Command reference

Every command also accepts `--help`.

### Processing (steps 3–6)

| Command | Options |
|---|---|
| `python -m src.pipeline` | `--file <path>` or `--all`; `--pipeline native\|langchain`; `--provider <id>` (native only); `--chunk-size <n>` and `--chunk-overlap <n>` (langchain only; defaults 1200 and 100); `--list-pipelines` |
| `python -m src.ingestion.converter` | `--file <path>` or `--all`; `--provider <id>`; `--list-providers`; no options = menus |
| `python -m src.processing.cleaner` | `--stem <stem>` or `--all`; `--extracted-dir <dir>` |
| `python -m src.processing.structure` | `--stem <stem>` or `--all`; `--extracted-dir <dir>`. Picks legal or generic parsing itself |
| `python -m src.processing.legal_structure` | Same options; forces the legal parser |
| `python -m src.processing.generic_structure` | Same options; forces the generic parser |
| `python -m src.processing.chunker` | `--stem <stem>` or `--all`; `--extracted-dir <dir>` |

### Embeddings and database (steps 8 and 7)

| Command | Options |
|---|---|
| `python -m src.check` | None. Read-only readiness check |
| `python -m src.storage.init_db` | `--reset` drops and recreates the tables empty (asks you to type `yes`); `--yes` skips that question |
| `python -m src.embeddings.embedder` | `--stem <stem>` or `--all`; `--provider <id>`; `--list-providers`; `--extracted-dir <dir>`. For LangChain chunks use `--stem <stem>.langchain` |
| `python -m src.storage.loader` | `--stem <stem>` or `--all`; `--pipeline all\|native\|langchain` (default all); `--no-embeddings`; `--extracted-dir <dir>` |
| `python -m src.storage.status` | None. Shows documents, chunks and embedded chunks |

### Search (step 9)

```sh
python -m src.retrieval.search "<question>" [options]
```

| Option | Meaning | Default |
|---|---|---|
| `--mode hybrid\|vector\|keyword` | How to search | `hybrid` |
| `--k <n>` | Number of results | 5 |
| `--doc <doc_id>` | Only this document; repeat for several | all documents |
| `--pipeline native\|langchain\|all` | Whose chunks to search | `native` |
| `--provider <id>` | Embedding model for the question; must match the chunks | `ollama` |
| `--full` | Print each chunk's whole text | first ~320 characters |
| `--json` | Machine-readable output | text |

Example output:

```
1. [0.0328] Regulation (EU) 2024/1689 (AI Act), Article 5 — Prohibited AI practices (Chapter II)   (vector #1, keyword #1)
   chunk: aiact:art5#1   pipeline: native
   1. The following AI practices shall be prohibited: (a) the placing on the market ...
```

The score in `[ ]` is only for comparing results within one search. In hybrid mode, the brackets at the end show the result's rank in each list.

### Utilities

| Command | What it does |
|---|---|
| `python -m src.db` | Prints the PostgreSQL version (connection test) |
| `python -m src.ingestion.test_url_loader` | Asks for a URL, prints the response, saves `data/source/debug_response.html` |

---

## 7. Common tasks

**Process and search a new document:** see Way A in section 4.

**Re-process after changing the parser:**
```sh
python -m src.processing.structure --stem <stem>
python -m src.processing.chunker --stem <stem>
python -m src.embeddings.embedder --stem <stem> --provider ollama
python -m src.storage.loader --stem <stem>
```

**Compare conversion methods:** run the native pipeline with `--provider pymupdf`, then `--provider docling`. Both write the same file names, so copy the first result aside before running the second.

**Compare pipelines:**
```sh
python -m src.pipeline --file data/source/<file>.pdf --pipeline native
python -m src.pipeline --file data/source/<file>.pdf --pipeline langchain
python -m src.embeddings.embedder --stem <stem> --provider ollama
python -m src.embeddings.embedder --stem <stem>.langchain --provider ollama
python -m src.storage.loader --stem <stem>
python -m src.retrieval.search "your question" --pipeline native
python -m src.retrieval.search "your question" --pipeline langchain
```

**Compare search modes:** run the same question with `--mode vector`, `--mode keyword` and `--mode hybrid`.

**Search without Ollama:** `--mode keyword`.

**Empty the database and start over:** `python -m src.storage.init_db --reset`, then load again. Your files in `data/` are not touched.

---

## 8. Files the app produces (`data/extracted/`)

| File | Made by | Contents |
|---|---|---|
| `<stem>.md` | converter | Markdown of the document |
| `<stem>.json` | converter | Layout data (inspection only) |
| `<stem>.links.json` | converter | Links in the PDF (pymupdf only; empty note for other methods) |
| `<stem>.clean.md` | cleaner | Normalized Markdown |
| `<stem>.structure.json` | structure | Chapters, articles, annexes or sections, with blocks |
| `<stem>.chunks.jsonl` | chunker | One retrieval chunk per line |
| `<stem>.embeddings.jsonl` | embedder | One vector per chunk |
| `<stem>.langchain.md`, `<stem>.langchain.chunks.jsonl` | langchain pipeline | Its Markdown and chunks |

All of these can be rebuilt from `data/source/` at any time. The source files are never changed.

---

## 9. Troubleshooting

| Message | Fix |
|---|---|
| `Cannot connect to PostgreSQL ...` | Start PostgreSQL; check the `POSTGRES_*` values in `.env` |
| `pgvector extension — not installed` | In that database, as a superuser: `CREATE EXTENSION vector;` |
| `These tables don't exist yet` / `Tables missing` | `python -m src.storage.init_db` |
| `Cannot reach Ollama at ...` | Open the Ollama app or run `ollama serve`; or use `--mode keyword` |
| `Ollama model 'bge-m3' is not installed` | `ollama pull bge-m3` |
| `No chunk embeddings for model ...` | Run the embedder, then the loader, for the document |
| `embeddings (native): none — no ... yet` | Run the embedder for that stem, then load again |
| `SKIPPED n embeddings made from older chunk text` | Chunks changed since embedding: re-run the embedder, then the loader |
| `... produced 768-number vectors, but the database column holds 1024` | Use `bge-m3`, or change `vector(1024)` in `src/storage/schema.sql` and run `init_db --reset` |
| `no metadata file at data/source/<stem>.meta.json` | Create it (section 3) |
| `provider 'pymupdf' does not support .html files` | Use `--provider docling`, or leave `--provider` out |
| `Docling is installed but a component needed for .pdf files is missing` | `pip install docling` (installs PyTorch) |
| `UNSTRUCTURED_API_KEY is not set` | Add the key to `.env`, or use another conversion method |
| Search finds nothing useful | Check `python -m src.storage.status`; try another `--mode`; use the law's own wording |

---

## 10. Not available yet

- **Answers with citations (step 10):** search returns the passages, but nothing writes an answer from them yet.
- **Evaluation and experiments (steps 11–12).**
- **TXT and XML converters.**
- **Paragraph-level citations:** results cite the article ("Article 5"), not the paragraph ("Article 5(1)(h)").
