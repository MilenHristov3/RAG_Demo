"""
Retrieval (roadmap step 9): find the chunks that best answer a question,
with a legal citation for each.

Three modes:
    vector   meaning-based: embeds the question with the same model as the
             chunks (default bge-m3 via Ollama) and finds the nearest vectors
    keyword  word-based: PostgreSQL full-text search; needs no model and no
             Ollama — good when the question uses the law's own terms
    hybrid   both, merged with Reciprocal Rank Fusion (default)

Usage:
    python -m src.retrieval.search "What AI practices are prohibited?"
    python -m src.retrieval.search "emotion recognition" --mode keyword
    python -m src.retrieval.search "high-risk systems" --k 10 --doc aiact
    python -m src.retrieval.search "..." --pipeline langchain     (compare pipelines)
    python -m src.retrieval.search "..." --pipeline all           (mix both)
    python -m src.retrieval.search "..." --full                   (whole chunk text)
    python -m src.retrieval.search "..." --json                   (machine-readable)
    python -m src.retrieval.search                                (asks for questions)

From Python (step 10 will use this):
    from src.retrieval.search import retrieve
    results = retrieve("What AI practices are prohibited?", mode="hybrid", k=5)

Needs: the tables loaded (python -m src.storage.loader), and for vector /
hybrid mode, Ollama running with the same model the chunks were embedded with.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.storage.init_db import RAG_TABLES, connect, existing_tables  # noqa: E402

MODES = ["hybrid", "vector", "keyword"]
DEFAULT_MODE = "hybrid"
DEFAULT_K = 5
DEFAULT_PROVIDER = "ollama"

# Search the native (legal-aware) chunks unless asked otherwise: when both
# pipelines are loaded for one document, mixing them returns the same
# passage twice.
DEFAULT_PIPELINE = "native"
PIPELINES = ["native", "langchain", "all"]

# Reciprocal Rank Fusion constant (the usual value from the original paper):
# a chunk's hybrid score is the sum of 1 / (RRF_K + rank) over both lists.
RRF_K = 60

# Each list feeds this many candidates into the fusion, so a chunk ranked
# e.g. 12th by keywords but 2nd by meaning can still reach the top k.
HYBRID_CANDIDATES_PER_K = 4

SNIPPET_CHARS = 320

# BM25 parameters for keyword mode (the standard defaults): K1 sets how
# quickly repeated words stop adding score, B how much long chunks are
# penalised (0 = not at all, 1 = fully).
BM25_K1 = 1.2
BM25_B = 0.75


@dataclass
class SearchResult:
    rank: int
    score: float
    chunk_id: str
    doc_id: str
    doc_title: str | None
    pipeline: str
    citation: str
    element_id: str | None
    element_type: str | None
    element_number: str | None
    element_title: str | None
    chapter_number: str | None
    chapter_title: str | None
    section_path: list[str] | None
    text: str
    # Where the hit came from in hybrid mode: {"vector": 3, "keyword": 1}
    ranks: dict = field(default_factory=dict)


# ----------------------------------------------------------------
# Citations
# ----------------------------------------------------------------


def build_citation(row: dict) -> str:
    """'Regulation (EU) 2024/1689 (AI Act), Article 5 — Prohibited AI
    practices (Chapter II)'; for generic or langchain chunks, the heading
    path. Article-level only: chunks don't record paragraph numbers yet."""

    doc = row.get("doc_title") or row["doc_id"]
    kind = row.get("element_type")
    number = row.get("element_number")
    title = (row.get("element_title") or "").strip().rstrip("`")

    if kind in ("article", "annex") and number:
        label = f"{kind.capitalize()} {number}"

        if title:
            label += f" — {title}"

        if kind == "article" and row.get("chapter_number"):
            label += f" (Chapter {row['chapter_number']})"

        return f"{doc}, {label}"

    path = [p for p in (row.get("section_path") or []) if p]

    if path:
        return f"{doc}, " + " > ".join(path)

    if title:
        return f"{doc}, {title}"

    return doc


# ----------------------------------------------------------------
# SQL
# ----------------------------------------------------------------

CHUNK_COLUMNS = """
    c.chunk_id, c.doc_id, d.title AS doc_title, c.pipeline, c.element_id,
    c.element_type, c.element_number, c.element_title, c.chapter_number,
    c.chapter_title, c.section_path, c.text
"""


def _filters(doc_ids: list[str] | None, pipeline: str | None) -> tuple[str, list]:
    clauses, params = [], []

    if doc_ids:
        clauses.append("c.doc_id = ANY(%s)")
        params.append(doc_ids)

    if pipeline and pipeline != "all":
        clauses.append("c.pipeline = %s")
        params.append(pipeline)

    return "".join(f" AND {c}" for c in clauses), params


def _rows(cur) -> list[dict]:
    names = [d.name for d in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def vector_candidates(
    conn, query_vector: list[float], model: str, limit: int,
    doc_ids: list[str] | None, pipeline: str | None,
) -> list[dict]:
    where, params = _filters(doc_ids, pipeline)
    literal = "[" + ",".join(repr(float(x)) for x in query_vector) + "]"

    with conn.cursor() as cur:
        # A wider HNSW search when filtering, so enough rows survive the
        # filter to fill `limit` (the index searches before filtering).
        cur.execute(f"SET LOCAL hnsw.ef_search = {max(40, limit * 4)}")
        cur.execute(
            f"""
            SELECT {CHUNK_COLUMNS},
                   1 - (ce.embedding <=> %s::vector) AS score
            FROM chunk_embeddings ce
            JOIN chunks c ON c.chunk_id = ce.chunk_id
            JOIN documents d ON d.doc_id = c.doc_id
            WHERE ce.model = %s{where}
            ORDER BY ce.embedding <=> %s::vector
            LIMIT %s
            """,
            [literal, model, *params, literal, limit],
        )
        return _rows(cur)


def keyword_candidates(
    conn, question: str, limit: int,
    doc_ids: list[str] | None, pipeline: str | None,
) -> list[dict]:
    with conn.cursor() as cur:
        # Stemmed words of the question ("prohibited" -> 'prohibit'), with
        # stop words like "which"/"are" already removed by PostgreSQL.
        cur.execute(
            "SELECT array(SELECT lexeme FROM unnest(to_tsvector('english', %s)))",
            [question],
        )
        lexemes = cur.fetchone()[0] or []

        if not lexemes:
            return []

        # BM25 ranking, computed from the word counts PostgreSQL already
        # keeps in each chunk's text_search vector. PostgreSQL's built-in
        # ts_rank ignores how common a word is, so a long article that
        # repeats "AI" would beat the short one saying "prohibited AI
        # practices". BM25 weights each word by its rarity (IDF), lets
        # repeats count with diminishing returns (k1) and corrects for
        # chunk length (b). Statistics cover all chunks; filters only
        # narrow the candidates.
        cur.execute(
            """
            SELECT count(*), coalesce(avg(dl), 1)
            FROM (SELECT sum(cardinality(t.positions)) AS dl
                  FROM chunks c, unnest(c.text_search) t
                  GROUP BY c.chunk_id) s
            """
        )
        total, avg_length = cur.fetchone()
        total = total or 1
        idf = []

        for lexeme in lexemes:
            cur.execute(
                "SELECT count(*) FROM chunks WHERE text_search @@ to_tsquery('simple', %s)",
                [_quote_lexeme(lexeme)],
            )
            df = cur.fetchone()[0]
            idf.append(math.log(1 + (total - df + 0.5) / (df + 0.5)))

        any_word = " | ".join(_quote_lexeme(lx) for lx in lexemes)
        where, params = _filters(doc_ids, pipeline)

        cur.execute(
            f"""
            WITH q(lexeme, idf) AS (
                SELECT * FROM unnest(%s::text[], %s::float8[])
            ),
            candidates AS (
                SELECT c.chunk_id, c.text_search
                FROM chunks c
                WHERE c.text_search @@ to_tsquery('simple', %s){where}
            ),
            terms AS (
                SELECT cand.chunk_id, t.lexeme, cardinality(t.positions) AS tf,
                       sum(cardinality(t.positions)) OVER (PARTITION BY cand.chunk_id) AS dl
                FROM candidates cand, unnest(cand.text_search) t
            ),
            scored AS (
                SELECT terms.chunk_id,
                       sum(q.idf * terms.tf * (%s + 1)
                           / (terms.tf + %s * (1 - %s + %s * terms.dl / %s))) AS score
                FROM terms JOIN q ON q.lexeme = terms.lexeme
                GROUP BY terms.chunk_id
            )
            SELECT {CHUNK_COLUMNS}, scored.score
            FROM scored
            JOIN chunks c ON c.chunk_id = scored.chunk_id
            JOIN documents d ON d.doc_id = c.doc_id
            ORDER BY scored.score DESC, c.chunk_id
            LIMIT %s
            """,
            [
                list(lexemes), idf, any_word, *params,
                BM25_K1, BM25_K1, BM25_B, BM25_B, float(avg_length),
                limit,
            ],
        )
        return _rows(cur)


def _quote_lexeme(lexeme: str) -> str:
    """A stemmed word as a tsquery term ('simple' config: no re-stemming)."""

    return "'" + lexeme.replace("'", "''") + "'"


def models_in_database(conn) -> list[str]:
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT model FROM chunk_embeddings ORDER BY 1")
        return [r[0] for r in cur.fetchall()]


# ----------------------------------------------------------------
# Public API
# ----------------------------------------------------------------


def embed_question(question: str, provider_id: str) -> tuple[list[float], str]:
    """Embed the question with the configured provider. Returns the vector
    and the model name, which must match the model stored with the chunks."""

    from src.embeddings.registry import get_provider_spec

    provider = get_provider_spec(provider_id).factory()
    return provider.embed_one(question), provider.model


def retrieve(
    question: str,
    mode: str = DEFAULT_MODE,
    k: int = DEFAULT_K,
    doc_ids: list[str] | None = None,
    pipeline: str = DEFAULT_PIPELINE,
    provider_id: str = DEFAULT_PROVIDER,
) -> list[SearchResult]:
    """Return the top-k chunks for `question`, best first. `pipeline` is
    'native' (default), 'langchain' or 'all'."""

    question = question.strip()

    if not question:
        return []

    if mode not in MODES:
        raise ValueError(f"Unknown mode '{mode}'. Use one of: {', '.join(MODES)}")

    query_vector = model = None

    if mode in ("vector", "hybrid"):
        # Embed before opening the database transaction: a missing Ollama
        # then fails fast, with the provider's own message.
        query_vector, model = embed_question(question, provider_id)

    with connect() as conn:
        missing = [t for t in RAG_TABLES if t not in existing_tables(conn)]

        if missing:
            raise RuntimeError(
                "The database tables don't exist yet. Run: "
                "python -m src.storage.init_db, then python -m src.storage.loader --all"
            )

        if query_vector is not None:
            stored = models_in_database(conn)

            if model not in stored:
                raise RuntimeError(
                    f"No chunk embeddings for model '{model}' in the database "
                    f"(found: {', '.join(stored) or 'none'}). Embed and load first: "
                    "python -m src.embeddings.embedder --stem <stem> --provider "
                    f"{provider_id}, then python -m src.storage.loader --stem <stem>. "
                    "Or search without embeddings: --mode keyword"
                )

        if mode == "vector":
            rows = vector_candidates(conn, query_vector, model, k, doc_ids, pipeline)
            ranked = [(row, row["score"], {"vector": i}) for i, row in enumerate(rows, 1)]

        elif mode == "keyword":
            rows = keyword_candidates(conn, question, k, doc_ids, pipeline)
            ranked = [(row, row["score"], {"keyword": i}) for i, row in enumerate(rows, 1)]

        else:
            pool = k * HYBRID_CANDIDATES_PER_K
            fused: dict[str, dict] = {}

            for name, rows in (
                ("vector", vector_candidates(conn, query_vector, model, pool, doc_ids, pipeline)),
                ("keyword", keyword_candidates(conn, question, pool, doc_ids, pipeline)),
            ):
                for i, row in enumerate(rows, 1):
                    entry = fused.setdefault(row["chunk_id"], {"row": row, "score": 0.0, "ranks": {}})
                    entry["score"] += 1.0 / (RRF_K + i)
                    entry["ranks"][name] = i

            best = sorted(fused.values(), key=lambda e: (-e["score"], e["row"]["chunk_id"]))[:k]
            ranked = [(e["row"], e["score"], e["ranks"]) for e in best]

    return [
        SearchResult(
            rank=i,
            score=float(score),
            chunk_id=row["chunk_id"],
            doc_id=row["doc_id"],
            doc_title=row["doc_title"],
            pipeline=row["pipeline"],
            citation=build_citation(row),
            element_id=row["element_id"],
            element_type=row["element_type"],
            element_number=row["element_number"],
            element_title=row["element_title"],
            chapter_number=row["chapter_number"],
            chapter_title=row["chapter_title"],
            section_path=row["section_path"],
            text=row["text"],
            ranks=ranks,
        )
        for i, (row, score, ranks) in enumerate(ranked[:k], 1)
    ]


# ----------------------------------------------------------------
# CLI
# ----------------------------------------------------------------


def print_results(
    question: str, results: list[SearchResult], mode: str, pipeline: str, full: bool
) -> None:
    print(f'\nQuestion: "{question}"   mode: {mode}   pipeline: {pipeline}   results: {len(results)}')

    if not results:
        print("No matching chunks.")
        return

    for r in results:
        origin = ""

        if mode == "hybrid":
            origin = "   (" + ", ".join(
                f"{name} #{r.ranks[name]}" if name in r.ranks else f"no {name} match"
                for name in ("vector", "keyword")
            ) + ")"

        print(f"\n{r.rank}. [{r.score:.4f}] {r.citation}{origin}")
        print(f"   chunk: {r.chunk_id}   pipeline: {r.pipeline}")

        text = r.text if full else _snippet(r.text)
        print("   " + text.replace("\n", "\n   "))


def _snippet(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= SNIPPET_CHARS else text[:SNIPPET_CHARS].rsplit(" ", 1)[0] + " ..."


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Find the chunks that best answer a question (with citations)."
    )
    parser.add_argument("question", nargs="?", help="The question. Leave out to be asked interactively.")
    parser.add_argument("--mode", choices=MODES, default=DEFAULT_MODE, help=f"Default: {DEFAULT_MODE}.")
    parser.add_argument("--k", type=int, default=DEFAULT_K, help=f"Number of results (default {DEFAULT_K}).")
    parser.add_argument("--doc", action="append", dest="doc_ids", metavar="DOC_ID",
                        help="Only search this document (e.g. aiact). Repeat for several.")
    parser.add_argument("--pipeline", choices=PIPELINES, default=DEFAULT_PIPELINE,
                        help=f"Which pipeline's chunks to search (default {DEFAULT_PIPELINE}; "
                             "'all' mixes them).")
    parser.add_argument("--provider", default=DEFAULT_PROVIDER,
                        help=f"Embedding provider for the question (default {DEFAULT_PROVIDER}); "
                             "must match the one used for the chunks.")
    parser.add_argument("--full", action="store_true", help="Print each chunk's whole text.")
    parser.add_argument("--json", action="store_true", help="Print results as JSON.")
    return parser


def main() -> None:
    args = build_arg_parser().parse_args()

    if args.k < 1:
        print("ERROR: --k must be at least 1.")
        sys.exit(1)

    def run(question: str) -> None:
        results = retrieve(question, args.mode, args.k, args.doc_ids, args.pipeline, args.provider)

        if args.json:
            print(json.dumps([asdict(r) for r in results], ensure_ascii=False, indent=2))
        else:
            print_results(question, results, args.mode, args.pipeline, args.full)

    try:
        if args.question:
            run(args.question)
            return

        print(f"Mode: {args.mode}, top {args.k}. Type a question (empty line to quit).")

        while True:
            try:
                question = input("\nQuestion: ").strip()
            except EOFError:
                break

            if not question:
                break

            run(question)

    except (RuntimeError, NotImplementedError) as exc:
        print(f"ERROR: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
