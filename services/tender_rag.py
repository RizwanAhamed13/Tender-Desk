"""Lightweight, category-aware retrieval for the tender reference library.

The reference PDFs are indexed once into SQLite FTS5. Retrieval is deliberately
local and deterministic so a request only sends a handful of relevant excerpts
to Gemini instead of the complete tender corpus.
"""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

DEFAULT_REFERENCE_DIR = Path(
    os.getenv(
        "TENDER_REFERENCE_DIR",
        "/Users/rizwanahamed/Downloads/Tender_samples_classified",
    )
)
REFERENCE_DB_PATH = Path(
    os.getenv("TENDER_REFERENCE_DB", "./data/tender_references.sqlite3")
).resolve()

_SECTION_PATTERNS = [
    ("bid_details", re.compile(r"bid details", re.I)),
    ("eligibility", re.compile(r"eligibility|experience criteria|turnover criteria", re.I)),
    ("emd", re.compile(r"emd detail|earnest money", re.I)),
    ("performance_security", re.compile(r"epbg detail|performance security", re.I)),
    ("technical_specifications", re.compile(r"technical specifications|specification name", re.I)),
    ("scope_of_work", re.compile(r"scope of work|description of service", re.I)),
    ("required_documents", re.compile(r"document required from seller|required document", re.I)),
    ("commercial_terms", re.compile(r"payment terms|evaluation method|price evaluation", re.I)),
    ("consignee", re.compile(r"consignees|reporting officer|delivery schedule", re.I)),
    ("buyer_terms", re.compile(r"buyer added bid specific|additional terms", re.I)),
    ("disclaimer", re.compile(r"disclaimer", re.I)),
]

_STOP_WORDS = {
    "and", "the", "for", "with", "from", "this", "that", "into", "are", "will",
    "tender", "procurement", "require", "required", "using", "need", "bid",
}

_CATEGORY_ALIASES: dict[str, tuple[str, ...]] = {
    "Electronics and IT": (
        "computer", "desktop", "laptop", "server", "software", "printer", "scanner",
        "network", "router", "ups", "electronics", "information technology",
    ),
    "Facility Maintenance Services": (
        "housekeeping", "sanitation", "cleaning", "pest control", "facility maintenance",
        "waste management", "janitorial",
    ),
    "Manpower and Staffing Services": ("manpower", "staffing", "outsourced staff", "human resource"),
    "Transportation and Logistics Services": ("transport", "logistics", "freight", "vehicle hiring", "courier"),
    "Medical Equipment": ("medical equipment", "hospital equipment", "diagnostic equipment"),
    "Medical Consumables and Pharma": ("medicine", "pharma", "drug", "medical consumable"),
    "Lab Reagents and Diagnostics": ("reagent", "laboratory", "lab diagnostic", "test kit"),
    "Electrical and Cables": ("electrical", "cable", "wiring", "transformer"),
    "Furniture and Storage": ("furniture", "chair", "desk", "cabinet", "storage rack"),
    "Security Equipment": ("cctv", "surveillance", "security equipment", "access control"),
    "Signage and Printing": ("printing", "signage", "banner", "brochure"),
    "Catering Services": ("catering", "meal service", "food service"),
}


@dataclass(frozen=True)
class ReferenceChunk:
    document: str
    category: str
    page: int
    section: str
    text: str
    score: float


def _connect(db_path: Path = REFERENCE_DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def _create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS tender_documents (
            id INTEGER PRIMARY KEY,
            filename TEXT NOT NULL UNIQUE,
            category TEXT NOT NULL,
            page_count INTEGER NOT NULL,
            source_sha256 TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS tender_chunks (
            id INTEGER PRIMARY KEY,
            document_id INTEGER NOT NULL REFERENCES tender_documents(id) ON DELETE CASCADE,
            page INTEGER NOT NULL,
            section TEXT NOT NULL,
            text TEXT NOT NULL
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS tender_chunks_fts USING fts5(
            text,
            content='tender_chunks',
            content_rowid='id',
            tokenize='unicode61 remove_diacritics 2'
        );
        CREATE TRIGGER IF NOT EXISTS tender_chunks_ai AFTER INSERT ON tender_chunks BEGIN
            INSERT INTO tender_chunks_fts(rowid, text) VALUES (new.id, new.text);
        END;
        CREATE TRIGGER IF NOT EXISTS tender_chunks_ad AFTER DELETE ON tender_chunks BEGIN
            INSERT INTO tender_chunks_fts(tender_chunks_fts, rowid, text)
            VALUES ('delete', old.id, old.text);
        END;
        """
    )


def _normalise_text(text: str) -> str:
    text = text.replace("\x00", " ").replace("\u00ad", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _detect_section(text: str, previous: str = "general") -> str:
    sample = text[:1000]
    for name, pattern in _SECTION_PATTERNS:
        if pattern.search(sample):
            return name
    return previous


def _chunk_page(text: str, target_chars: int = 1800, overlap_chars: int = 220) -> list[str]:
    """Split on paragraph boundaries while retaining a small semantic overlap."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if not paragraphs:
        return []

    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for paragraph in paragraphs:
        if current and current_len + len(paragraph) > target_chars:
            chunk = "\n\n".join(current).strip()
            chunks.append(chunk)
            tail = chunk[-overlap_chars:]
            current = [tail, paragraph]
            current_len = len(tail) + len(paragraph)
        else:
            current.append(paragraph)
            current_len += len(paragraph) + 2
    if current:
        chunks.append("\n\n".join(current).strip())
    return [chunk for chunk in chunks if len(chunk) >= 120]


def _source_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def build_reference_index(
    reference_dir: Path | str = DEFAULT_REFERENCE_DIR,
    db_path: Path | str = REFERENCE_DB_PATH,
    rebuild: bool = False,
) -> dict[str, object]:
    """Index every PDF below ``reference_dir`` and return corpus statistics."""
    from pypdf import PdfReader

    reference_dir = Path(reference_dir).expanduser().resolve()
    db_path = Path(db_path).expanduser().resolve()
    if not reference_dir.is_dir():
        raise FileNotFoundError(f"Tender reference directory not found: {reference_dir}")
    if rebuild and db_path.exists():
        db_path.unlink()

    conn = _connect(db_path)
    _create_schema(conn)
    indexed = skipped = failed = 0
    for pdf_path in sorted(reference_dir.rglob("*.pdf")):
        relative = str(pdf_path.relative_to(reference_dir))
        category = pdf_path.parent.name.replace("_", " ")
        digest = _source_hash(pdf_path)
        existing = conn.execute(
            "SELECT id, source_sha256 FROM tender_documents WHERE filename = ?", (relative,)
        ).fetchone()
        if existing and existing["source_sha256"] == digest:
            skipped += 1
            continue
        try:
            if existing:
                conn.execute("DELETE FROM tender_chunks WHERE document_id = ?", (existing["id"],))
                conn.execute("DELETE FROM tender_documents WHERE id = ?", (existing["id"],))
            document = PdfReader(str(pdf_path))
            cursor = conn.execute(
                "INSERT INTO tender_documents(filename, category, page_count, source_sha256) VALUES (?, ?, ?, ?)",
                (relative, category, len(document.pages), digest),
            )
            document_id = cursor.lastrowid
            section = "general"
            for page_number, page in enumerate(document.pages, start=1):
                page_text = _normalise_text(page.extract_text() or "")
                if not page_text:
                    continue
                for chunk in _chunk_page(page_text):
                    section = _detect_section(chunk, section)
                    conn.execute(
                        "INSERT INTO tender_chunks(document_id, page, section, text) VALUES (?, ?, ?, ?)",
                        (document_id, page_number, section, chunk),
                    )
            indexed += 1
            conn.commit()
        except Exception:
            failed += 1
            conn.rollback()
    conn.close()
    stats = reference_stats(db_path)
    return {**stats, "indexed_now": indexed, "skipped": skipped, "failed": failed}


def _query_tokens(query: str) -> list[str]:
    tokens = re.findall(r"[a-zA-Z0-9]{3,}", query.lower())
    counts = Counter(token for token in tokens if token not in _STOP_WORDS)
    return [token for token, _ in counts.most_common(18)]


def _route_reference_category(text: str) -> str:
    """Map plain buyer language to a strong corpus category when an alias is explicit."""
    normalised = re.sub(r"\s+", " ", text.lower())
    matches: list[tuple[int, str]] = []
    for category, aliases in _CATEGORY_ALIASES.items():
        score = sum(2 if " " in alias else 1 for alias in aliases if alias in normalised)
        if score:
            matches.append((score, category))
    return max(matches)[1] if matches else ""


def retrieve_references(
    query: str,
    category: str = "",
    top_k: int = 8,
    db_path: Path | str = REFERENCE_DB_PATH,
) -> list[ReferenceChunk]:
    """Hybrid FTS/category reranking with document and section diversity."""
    db_path = Path(db_path).expanduser().resolve()
    if not db_path.exists():
        return []
    tokens = _query_tokens(f"{category} {query}")
    if not tokens:
        return []
    fts_query = " OR ".join(f'"{token}"' for token in tokens)
    routed_category = _route_reference_category(f"{category} {query}")
    conn = _connect(db_path)
    rows = conn.execute(
        """
        SELECT c.id, d.filename, d.category, c.page, c.section, c.text,
               bm25(tender_chunks_fts) AS lexical_rank
        FROM tender_chunks_fts
        JOIN tender_chunks c ON c.id = tender_chunks_fts.rowid
        JOIN tender_documents d ON d.id = c.document_id
        WHERE tender_chunks_fts MATCH ?
          AND (? = '' OR d.category = ?)
        ORDER BY lexical_rank
        LIMIT 80
        """,
        (fts_query, routed_category, routed_category),
    ).fetchall()
    if routed_category and not rows:
        rows = conn.execute(
            """
            SELECT c.id, d.filename, d.category, c.page, c.section, c.text,
                   bm25(tender_chunks_fts) AS lexical_rank
            FROM tender_chunks_fts
            JOIN tender_chunks c ON c.id = tender_chunks_fts.rowid
            JOIN tender_documents d ON d.id = c.document_id
            WHERE tender_chunks_fts MATCH ?
            ORDER BY lexical_rank
            LIMIT 80
            """,
            (fts_query,),
        ).fetchall()
    conn.close()

    category_tokens = set(_query_tokens(category))
    query_token_set = set(tokens)
    ranked: list[ReferenceChunk] = []
    for row in rows:
        text_tokens = set(_query_tokens(row["text"]))
        overlap = len(query_token_set & text_tokens) / max(1, len(query_token_set))
        reference_category_tokens = set(_query_tokens(row["category"]))
        category_overlap = len(category_tokens & reference_category_tokens) / max(1, len(category_tokens))
        section_bonus = 0.12 if row["section"] != "general" else 0
        lexical_score = 1 / (1 + abs(float(row["lexical_rank"])))
        score = lexical_score + (1.6 * overlap) + (1.2 * category_overlap) + section_bonus
        ranked.append(
            ReferenceChunk(
                document=row["filename"],
                category=row["category"],
                page=int(row["page"]),
                section=row["section"],
                text=row["text"],
                score=round(score, 4),
            )
        )
    ranked.sort(key=lambda item: item.score, reverse=True)

    selected: list[ReferenceChunk] = []
    document_counts: defaultdict[str, int] = defaultdict(int)
    section_counts: defaultdict[str, int] = defaultdict(int)
    for item in ranked:
        if document_counts[item.document] >= 2 or section_counts[item.section] >= 3:
            continue
        selected.append(item)
        document_counts[item.document] += 1
        section_counts[item.section] += 1
        if len(selected) >= top_k:
            break
    return selected


def format_reference_context(chunks: Iterable[ReferenceChunk], max_chars: int = 12000) -> str:
    """Expose retrieved structure, never source clauses or buyer-specific reference facts.

    The corpus remains fully searchable for category/section selection, but raw tender text is
    deliberately kept outside the generation prompt. This prevents reference bid conditions,
    exemptions, values, and organisation details from leaking into a new buyer's draft.
    """
    blocks: list[str] = []
    seen: set[tuple[str, str]] = set()
    for chunk in chunks:
        signal = (chunk.category, chunk.section)
        if signal in seen:
            continue
        seen.add(signal)
        blocks.append(
            f"[Structural reference | category={chunk.category} | section={chunk.section}]"
        )
    return "\n".join(blocks)[:max_chars]


def reference_stats(db_path: Path | str = REFERENCE_DB_PATH) -> dict[str, object]:
    db_path = Path(db_path).expanduser().resolve()
    if not db_path.exists():
        return {"ready": False, "documents": 0, "chunks": 0, "categories": []}
    conn = _connect(db_path)
    document_count = conn.execute("SELECT COUNT(*) FROM tender_documents").fetchone()[0]
    chunk_count = conn.execute("SELECT COUNT(*) FROM tender_chunks").fetchone()[0]
    categories = [
        row[0]
        for row in conn.execute(
            "SELECT DISTINCT category FROM tender_documents ORDER BY category"
        ).fetchall()
    ]
    conn.close()
    return {
        "ready": document_count > 0,
        "documents": document_count,
        "chunks": chunk_count,
        "categories": categories,
        "db_path": str(db_path),
    }
