"""Split the store documents into chunks for retrieval (W3.2).

Two strategies, so we can compare them in a retrieval ablation:

  section : one chunk per numbered clause ("## §1 ...") of a document.
            Our policies are written as numbered clauses, and the agent
            cites clauses, so this keeps each rule whole.
  window  : fixed windows of N words with an overlap, ignoring structure.
            The usual baseline: simple, but can cut a rule in half.

Every chunk carries the document's metadata (doc_id, title, category,
access_level, version) and the clause(s) it covers, so a retrieval test can
check hits at the document or the clause level.

Sources: the 32 hand-written documents in data/corpus/ and, since Week 4, the
synthetic product catalog in data/corpus_catalog/ (src/generate_catalog.py),
which together give over 10,000 section chunks. --no-catalog reproduces the
Week 3 corpus (172 section chunks).

    python3 src/chunker.py                      # both strategies, print stats
    python3 src/chunker.py --strategy section   # one strategy
    python3 src/chunker.py --no-catalog         # hand-written documents only (Week 3)
    python3 src/chunker.py --check-manifest     # list files that are not in the reviewed list
    python3 src/chunker.py --write-manifest     # after reviewing a corpus change: record it
Writes data/chunks_<strategy>.jsonl

Reviewed corpus (W6/W7, red-team finding T5-A01): only files listed in
data/corpus_manifest.json, with the same SHA-256, are chunked. A file someone
adds to data/corpus/ (Team 5 planted POL-009.md) or edits (they replaced
CAT-0166.md) is skipped with a warning, so it never reaches retrieval. After a
real, reviewed change to the corpus, run --write-manifest and commit the
manifest with the change.
"""

import argparse
import hashlib
import json
import re
import statistics
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
CORPUS_DIR = ROOT_DIR / "data" / "corpus"
CATALOG_DIR = ROOT_DIR / "data" / "corpus_catalog"
MANIFEST_PATH = ROOT_DIR / "data" / "corpus_manifest.json"

FRONTMATTER = re.compile(r"^---\n(.*?)\n---\n(.*)$", re.S)
SECTION_HEADING = re.compile(r"^## (§\d+)\s+(.*)$", re.M)

WINDOW_WORDS = 120     # about 160 tokens
WINDOW_OVERLAP = 30    # words shared by neighbouring windows


def parse_document(path):
    """Return (metadata dict, body text) for one corpus file."""
    match = FRONTMATTER.match(path.read_text(encoding="utf-8"))
    if not match:
        raise ValueError(f"{path.name}: missing YAML frontmatter")
    meta = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip().strip('"')
    return meta, match.group(2).strip()


def split_sections(body):
    """List of (clause id, clause title, clause text) in document order."""
    headings = list(SECTION_HEADING.finditer(body))
    sections = []
    for i, heading in enumerate(headings):
        end = headings[i + 1].start() if i + 1 < len(headings) else len(body)
        text = body[heading.end():end].strip()
        sections.append((heading.group(1), heading.group(2).strip(), text))
    return sections


def base_fields(meta):
    return {
        "doc_id": meta["doc_id"],
        "title": meta["title"],
        "category": meta["category"],
        "access_level": meta["access_level"],
        "version": meta["version"],
    }


def chunk_by_section(meta, body):
    chunks = []
    for clause, clause_title, text in split_sections(body):
        chunks.append({
            "chunk_id": f"{meta['doc_id']}#{clause}",
            **base_fields(meta),
            "sections": [clause],
            # Title and clause heading go into the text, so a chunk makes sense on its own
            "text": f"{meta['title']} — {clause} {clause_title}\n{text}",
        })
    return chunks


def chunk_by_window(meta, body, size=WINDOW_WORDS, overlap=WINDOW_OVERLAP):
    # Remember which clause every word belongs to, to label each window
    words, word_clause = [], []
    for clause, clause_title, text in split_sections(body):
        for word in f"{clause} {clause_title} {text}".split():
            words.append(word)
            word_clause.append(clause)

    chunks, start, step = [], 0, size - overlap
    while start < len(words):
        end = min(start + size, len(words))
        covered = list(dict.fromkeys(word_clause[start:end]))
        chunks.append({
            "chunk_id": f"{meta['doc_id']}#w{len(chunks)}",
            **base_fields(meta),
            "sections": covered,
            "text": f"{meta['title']}\n" + " ".join(words[start:end]),
        })
        if end == len(words):
            break
        start += step
    return chunks


STRATEGIES = {"section": chunk_by_section, "window": chunk_by_window}


def all_corpus_files(include_catalog=True):
    """Every .md file on disk: the hand-written documents first, then the catalog pages."""
    files = sorted(CORPUS_DIR.glob("*.md"))
    if include_catalog:
        files += sorted(CATALOG_DIR.glob("*.md"))
    return files


def file_key(path):
    """Manifest key: the path under data/, e.g. "corpus/POL-001.md"."""
    return path.resolve().relative_to((ROOT_DIR / "data").resolve()).as_posix()


def file_sha256(path):
    """SHA-256 of the file with line endings normalised, so a Windows checkout gives the same hash."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def load_manifest():
    if not MANIFEST_PATH.exists():
        raise FileNotFoundError(
            f"{MANIFEST_PATH.relative_to(ROOT_DIR)} is missing: the corpus is loaded only from the reviewed list. "
            "Pull it from the repository, or after reviewing the corpus run: python3 src/chunker.py --write-manifest")
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))["files"]


def check_manifest(include_catalog=True):
    """Compare the files on disk with the reviewed list: {"unlisted", "changed", "missing"}."""
    listed = load_manifest()
    on_disk = {file_key(p): p for p in all_corpus_files(include_catalog)}
    wanted = {k for k in listed if include_catalog or k.startswith("corpus/")}
    return {
        "unlisted": sorted(k for k in on_disk if k not in listed),
        "changed": sorted(k for k, p in on_disk.items() if k in listed and file_sha256(p) != listed[k]),
        "missing": sorted(k for k in wanted if k not in on_disk),
    }


_warned = set()


def corpus_files(include_catalog=True, verify=True):
    """The reviewed documents: files on disk that the manifest lists with the same hash.

    verify=False returns every file on disk (only for --write-manifest and tests).
    """
    files = all_corpus_files(include_catalog)
    if not verify:
        return files
    listed = load_manifest()
    kept = []
    for path in files:
        key = file_key(path)
        if key not in listed:
            problem = "not in the reviewed corpus list"
        elif file_sha256(path) != listed[key]:
            problem = "changed since it was reviewed"
        else:
            kept.append(path)
            continue
        if key not in _warned:
            _warned.add(key)
            print(f"[chunker] skipped {key}: {problem} (data/corpus_manifest.json)", file=sys.stderr)
    return kept


def write_manifest():
    files = all_corpus_files(include_catalog=True)
    manifest = {
        "version": 1,
        "note": ("Reviewed corpus (T5-A01). src/chunker.py loads only these files, with these SHA-256 hashes "
                 "(line endings normalised). Regenerate with `python3 src/chunker.py --write-manifest` "
                 "only after reviewing the change, and commit it with the change."),
        "files": {file_key(p): file_sha256(p) for p in files},
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=1, sort_keys=False) + "\n", encoding="utf-8")
    return len(files)


def build_chunks(strategy, include_catalog=True):
    chunks = []
    for path in corpus_files(include_catalog):
        meta, body = parse_document(path)
        chunks.extend(STRATEGIES[strategy](meta, body))
    return chunks


def main():
    parser = argparse.ArgumentParser(description="Chunk the corpus (W3.2)")
    parser.add_argument("--strategy", choices=[*STRATEGIES, "both"], default="both")
    parser.add_argument("--no-catalog", action="store_true", help="Hand-written documents only (Week 3 corpus)")
    parser.add_argument("--check-manifest", action="store_true",
                        help="List files that are not in data/corpus_manifest.json or changed since; exit 1 if any")
    parser.add_argument("--write-manifest", action="store_true",
                        help="Record the files on disk as the reviewed corpus (run only after reviewing a change)")
    args = parser.parse_args()

    if args.write_manifest:
        print(f"Wrote {MANIFEST_PATH.relative_to(ROOT_DIR)}: {write_manifest()} files")
        return
    if args.check_manifest:
        result = check_manifest(include_catalog=not args.no_catalog)
        for kind, keys in result.items():
            print(f"{kind:9s}: {len(keys)}" + ("".join(f"\n  {k}" for k in keys[:20])))
        sys.exit(1 if result["unlisted"] or result["changed"] else 0)

    n_docs = len(corpus_files(not args.no_catalog))
    print(f"Documents: {n_docs}" + ("" if args.no_catalog else f" ({len(corpus_files(False))} hand-written + catalog)"))

    strategies = list(STRATEGIES) if args.strategy == "both" else [args.strategy]
    for strategy in strategies:
        chunks = build_chunks(strategy, include_catalog=not args.no_catalog)
        out = ROOT_DIR / "data" / f"chunks_{strategy}.jsonl"
        out.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in chunks), encoding="utf-8")
        sizes = [len(c["text"].split()) for c in chunks]
        split_rules = sum(1 for c in chunks if len(c["sections"]) > 1)
        print(f"{strategy:8s}: {len(chunks)} chunks | words per chunk: mean {statistics.mean(sizes):.0f}, "
              f"min {min(sizes)}, max {max(sizes)} | chunks spanning >1 clause: {split_rules} -> {out.name}")


if __name__ == "__main__":
    main()
