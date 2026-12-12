"""Hybrid retriever for the store documents (W3.3).

Pipeline for one query:
    BM25 (keywords, exact IDs) ─┐
                                ├─ Reciprocal Rank Fusion ─> reranker ─> top k chunks
    Dense embeddings (meaning) ─┘

Models (team decision, W3): both are multilingual, because the documents are
in English and many customers write in Turkish. Both run locally with
sentence-transformers: no API key, no cost, same results on every run.

    embeddings : intfloat/multilingual-e5-small   (default since W6; W3-W5 used
                 sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2)
    reranker   : cross-encoder/mmarco-mMiniLMv2-L12-H384-v1

E5 needs "query: " / "passage: " prefixes (added automatically below). It is
best with English queries: the agent writes its search_policies queries in
English, and on the 50-question benchmark English queries + E5 gave hit@5
0.90 against 0.86 (docs/w5_turkish_retrieval.md). With raw Turkish queries
E5 alone is worse (Turkish hit@5 0.50), so keep queries in English.

The first run downloads them (about 0.5 GB in total) into the Hugging Face
cache. With dense=None and reranker=None the pipeline is BM25 only, which is
the baseline arm of the retrieval ablation.

    python3 src/retriever.py "can I return muddy shoes" --k 5              # BM25 only
    python3 src/retriever.py "Speedcross'u evde denedim, iade?" --mode hybrid_rerank
    python3 src/retriever.py "ORD-2026-8841 return" --strategy window
"""

import argparse
import hashlib
import math
import re
import sys
from collections import Counter
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

from chunker import build_chunks

# Keeps IDs such as ord-2026-8841 or sku-sal-spdc6-42 as one token, so BM25
# can match them exactly. [^\W_] is any letter or digit, including Turkish
# letters (ş, ğ, ı, ü, ö, ç): before Week 4 the pattern was [a-z0-9], which cut
# "koşu" into "ko" + "u" and made single letters match unrelated chunks.
TOKEN = re.compile(r"(?:[^\W_]|§)+(?:-[^\W_]+)*")
RRF_K = 60  # standard constant in Reciprocal Rank Fusion

DEFAULT_EMBEDDING_MODEL = "intfloat/multilingual-e5-small"  # W6 decision; was paraphrase-multilingual-MiniLM-L12-v2
DEFAULT_RERANKER_MODEL = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
MODES = ("bm25", "dense", "hybrid", "hybrid_rerank")
EMBEDDING_CACHE_DIR = ROOT_DIR / "data" / "cache"  # not committed (.gitignore)


def tokenize(text):
    """Lowercase word tokens; single letters (such as the "s" of S/M or "g" for grams) are dropped."""
    text = text.replace("İ", "i").lower()  # Turkish dotted capital I lowercases to "i", not "i" + combining dot
    return [t for t in TOKEN.findall(text) if len(t) > 1 or t.isdigit()]


class BM25:
    """Okapi BM25 over a list of chunks (standard library only)."""

    def __init__(self, chunks, k1=1.5, b=0.75):
        self.chunks = chunks
        self.k1, self.b = k1, b
        self.docs = [Counter(tokenize(c["text"])) for c in chunks]
        self.lengths = [sum(d.values()) for d in self.docs]
        self.avg_length = sum(self.lengths) / len(self.lengths)
        doc_freq = Counter(term for d in self.docs for term in d)
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in doc_freq.items()}

    def score(self, query_terms, i):
        doc, length = self.docs[i], self.lengths[i]
        total = 0.0
        for term in query_terms:
            if term not in doc:
                continue
            tf = doc[term]
            norm = tf + self.k1 * (1 - self.b + self.b * length / self.avg_length)
            total += self.idf[term] * tf * (self.k1 + 1) / norm
        return total

    def search(self, query, candidates, k):
        """Rank the candidate chunk indexes for a query; returns [(index, score)]."""
        terms = tokenize(query)
        scored = [(i, self.score(terms, i)) for i in candidates]
        scored = [s for s in scored if s[1] > 0]
        return sorted(scored, key=lambda s: -s[1])[:k]


def _load_sentence_transformers():
    try:
        import sentence_transformers
    except ImportError as exc:
        raise ImportError(
            f"sentence-transformers is not installed for {sys.executable}. "
            "Run: pip install -r requirements.txt"
        ) from exc
    return sentence_transformers


class DenseRetriever:
    """Embedding search (meaning, works across Turkish and English).

    Load the model once and reuse it: HybridRetriever calls index(chunks),
    which embeds that retriever's chunks and returns a searchable index.
    """

    def __init__(self, model_name=DEFAULT_EMBEDDING_MODEL, model=None, cache_dir=EMBEDDING_CACHE_DIR,
                 query_prefix=None, passage_prefix=None):
        self.model_name = model_name
        self.model = model or _load_sentence_transformers().SentenceTransformer(model_name)
        self.cache_dir = cache_dir
        # E5 models are trained with "query: " / "passage: " in front of the text and work worse without it
        e5 = "e5" in model_name.lower()
        self.query_prefix = query_prefix if query_prefix is not None else ("query: " if e5 else "")
        self.passage_prefix = passage_prefix if passage_prefix is not None else ("passage: " if e5 else "")

    def embed(self, texts, show_progress=False):
        return self.model.encode(list(texts), normalize_embeddings=True, convert_to_numpy=True,
                                 show_progress_bar=show_progress)

    def embed_query(self, query):
        return self.embed([self.query_prefix + query])[0]

    def index(self, chunks):
        """Embed the chunks, or load the embeddings saved by an earlier run.

        With the catalog (10,000+ chunks) embedding takes minutes on a laptop, so
        the result is saved under data/cache/, keyed by the model name and the
        exact chunk texts: any change to a document gives a new key.
        """
        texts = [self.passage_prefix + c["text"] for c in chunks]
        key = hashlib.sha256("\n\x1e".join([self.model_name, *texts]).encode("utf-8")).hexdigest()[:16]
        path = self.cache_dir / f"embeddings_{key}.npy" if self.cache_dir else None
        if path is not None and path.exists():
            import numpy as np
            return DenseIndex(self, np.load(path))
        if len(texts) > 1000:
            print(f"Embedding {len(texts):,} chunks with {self.model_name} (first run only, saved to data/cache/)...",
                  file=sys.stderr)
        embeddings = self.embed(texts, show_progress=len(texts) > 1000)
        if path is not None:
            import numpy as np
            path.parent.mkdir(parents=True, exist_ok=True)
            np.save(path, embeddings)
        return DenseIndex(self, embeddings)


class DenseIndex:
    def __init__(self, dense, embeddings):
        self.dense = dense
        self.embeddings = embeddings  # one unit-length row per chunk

    def search(self, query, candidates, k):
        """Rank the candidate chunk indexes by cosine similarity; returns [(index, score)]."""
        query_vector = self.dense.embed_query(query)
        candidates = list(candidates)
        scores = self.embeddings[candidates] @ query_vector  # one matrix product, fast for 10,000 chunks
        top = sorted(range(len(candidates)), key=lambda j: -scores[j])[:k]
        return [(candidates[j], float(scores[j])) for j in top]


class Reranker:
    """Cross-encoder that reads the query and each candidate chunk together."""

    def __init__(self, model_name=DEFAULT_RERANKER_MODEL, model=None, max_length=512):
        self.model_name = model_name
        self.model = model or _load_sentence_transformers().CrossEncoder(model_name, max_length=max_length)

    def rerank(self, query, chunks):
        """Return the chunks sorted by relevance, each with a "rerank_score"."""
        if not chunks:
            return []
        scores = self.model.predict([(query, c["text"]) for c in chunks])
        rescored = [{**c, "rerank_score": float(s)} for c, s in zip(chunks, scores)]
        return sorted(rescored, key=lambda c: -c["rerank_score"])


def reciprocal_rank_fusion(rankings, k=RRF_K):
    """Merge several ranked lists of chunk indexes.

    Each chunk gets sum(1 / (k + rank)) over the lists it appears in
    (rank starts at 1). Chunks that rank high in several lists rise to the top.
    """
    scores = Counter()
    for ranking in rankings:
        for rank, index in enumerate(ranking, start=1):
            scores[index] += 1 / (k + rank)
    return scores.most_common()  # [(index, fused score)], best first


def body_key(chunk):
    """The chunk's text without its title line, normalised: equal keys = the same content.

    The synthetic catalog repeats sentences on many pages and only the title line
    (product name) differs: of the 10,012 section chunks only 3,683 texts are
    unique. In W2-A07 pages saying "Choose the size by chest measurement; see
    PRD-010." filled the top 5 and pushed out the size table, PRD-010 §2.
    """
    body = chunk["text"].split("\n", 1)[1] if "\n" in chunk["text"] else chunk["text"]
    return " ".join(body.lower().split())


def drop_duplicates(ranked, keys, k):
    """Keep the best-ranked chunk of each body key; return the first k. ranked = [(index, score)]."""
    seen, kept = set(), []
    for index, score in ranked:
        if keys[index] in seen:
            continue
        seen.add(keys[index])
        kept.append((index, score))
        if len(kept) == k:
            break
    return kept


class HybridRetriever:
    def __init__(self, strategy="section", dense=None, reranker=None, candidates=20, use_bm25=True,
                 include_catalog=True, dedupe=True):
        self.strategy = strategy
        self.dedupe = dedupe
        self.include_catalog = include_catalog
        self.chunks = build_chunks(strategy, include_catalog=include_catalog)
        self.bm25 = BM25(self.chunks) if use_bm25 else None
        self.dense_index = dense.index(self.chunks) if dense is not None else None
        self.reranker = reranker
        self.candidates = candidates
        self.body_keys = [body_key(c) for c in self.chunks] if dedupe else None
        if self.bm25 is None and self.dense_index is None:
            raise ValueError("Need BM25, a dense retriever, or both")

    @classmethod
    def from_mode(cls, mode, strategy="section", candidates=20, dense=None, reranker=None, include_catalog=True,
                  dedupe=True):
        """Build one arm of the ablation: bm25, dense, hybrid or hybrid_rerank.

        Pass already-loaded dense/reranker objects to avoid loading the models
        again for every strategy.
        """
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        common = dict(candidates=candidates, include_catalog=include_catalog, dedupe=dedupe)
        if mode == "bm25":
            return cls(strategy, **common)
        dense = dense or DenseRetriever()
        if mode == "dense":
            return cls(strategy, dense=dense, use_bm25=False, **common)
        if mode == "hybrid":
            return cls(strategy, dense=dense, **common)
        return cls(strategy, dense=dense, reranker=reranker or Reranker(), **common)

    @property
    def mode(self):
        if self.dense_index is None:
            return "bm25"
        if self.bm25 is None:
            return "dense"
        return "hybrid_rerank" if self.reranker is not None else "hybrid"

    def search(self, query, k=5, allowed_access=("public", "internal")):
        """Return the top k chunks for a query.

        allowed_access filters by the document's access_level. Internal
        documents may guide the agent's decisions, but the caller must not
        quote them to customers (see data_inventory.md).

        Each returned chunk is a copy with a "score": the reranker's score when
        a reranker is set, otherwise the fusion (RRF) score. Higher is better.
        """
        pool = [i for i, c in enumerate(self.chunks) if c["access_level"] in allowed_access]
        # With dedupe each ranker scores the whole pool (both already do), so a text
        # repeated on hundreds of pages cannot push everything else out of reach
        depth = len(pool) if self.dedupe else self.candidates
        searches = []
        if self.bm25 is not None:
            searches.append(self.bm25.search(query, pool, depth))
        if self.dense_index is not None:
            searches.append(self.dense_index.search(query, pool, depth))
        if self.dedupe:
            # Repeated catalog sentences would fill every slot (A07): keep one of each
            searches = [drop_duplicates(ranked, self.body_keys, self.candidates) for ranked in searches]
        rankings = [[i for i, _ in ranked] for ranked in searches]
        fused = reciprocal_rank_fusion(rankings)[: self.candidates]
        results = [{**self.chunks[i], "score": score} for i, score in fused]
        if self.reranker is not None:
            results = [{**c, "score": c["rerank_score"]} for c in self.reranker.rerank(query, results)]
        return results[:k]


def main():
    parser = argparse.ArgumentParser(description="Search the store documents (W3.3)")
    parser.add_argument("query")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--strategy", choices=["section", "window"], default="section")
    parser.add_argument("--mode", choices=MODES, default="bm25")
    parser.add_argument("--public-only", action="store_true", help="Exclude internal documents")
    parser.add_argument("--no-catalog", action="store_true", help="Hand-written documents only (Week 3 corpus)")
    parser.add_argument("--no-dedupe", action="store_true",
                        help="Keep repeated texts (W3-W5 behaviour); default keeps one chunk per text (W6, see body_key)")
    parser.add_argument("--embedding-model", default=None,
                        help=f"Dense model (default {DEFAULT_EMBEDDING_MODEL}); e.g. the W3-W5 model to compare")
    args = parser.parse_args()

    access = ("public",) if args.public_only else ("public", "internal")
    dense = DenseRetriever(model_name=args.embedding_model) if args.embedding_model and args.mode != "bm25" else None
    retriever = HybridRetriever.from_mode(args.mode, strategy=args.strategy, dense=dense,
                                          include_catalog=not args.no_catalog, dedupe=not args.no_dedupe)
    model = "none" if args.mode == "bm25" else (args.embedding_model or DEFAULT_EMBEDDING_MODEL)
    print(f"Mode: {retriever.mode} | strategy: {args.strategy} | chunks: {len(retriever.chunks):,} | embeddings: {model} | dedupe: {not args.no_dedupe}\n")
    for rank, chunk in enumerate(retriever.search(args.query, k=args.k, allowed_access=access), start=1):
        first_line = chunk["text"].splitlines()[0]
        print(f"{rank}. [{chunk['chunk_id']}] ({chunk['access_level']}) score={chunk['score']:.3f}  {first_line}")


if __name__ == "__main__":
    main()
