"""
Book ingestion — parse a book (text file or PDF) into passages,
then extract and merge each passage into the graph.
"""
from __future__ import annotations
import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional
from chronicle.graph.model import UniverseGraph, SourceRef
from chronicle.extract.extractor import extract_passage, merge_into_graph


@dataclass
class BookMeta:
    book_number: int
    author: str
    title: str
    path: str | Path
    default_pov: Optional[str] = None  # dominant POV character if known


@dataclass
class IngestionReport:
    book_number: int
    title: str
    passages_processed: int
    nodes_added: int
    nodes_updated: int
    edges_added: int
    contradictions_found: int
    errors: list[str]


def _chunk_text(text: str, max_chars: int = 3000, overlap: int = 200) -> list[str]:
    """
    Chunk on paragraph boundaries, respecting max_chars.
    Overlaps slightly so entity mentions at chunk boundaries aren't split.
    """
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks = []
    current = []
    current_len = 0

    for para in paragraphs:
        if len(para) > max_chars:
            # Single paragraph too large: force-add as its own chunk
            if current:
                chunks.append("\n\n".join(current))
                current = []
                current_len = 0
            chunks.append(para[:max_chars])
        elif current_len + len(para) > max_chars and current:
            chunks.append("\n\n".join(current))
            current = current[-1:] + [para]
            current_len = sum(len(p) for p in current)
        else:
            current.append(para)
            current_len += len(para)

    if current:
        chunks.append("\n\n".join(current))

    return chunks


def _read_book(path: str | Path) -> str:
    """Read a book from a text or markdown file."""
    p = Path(path)
    if p.suffix in (".txt", ".md"):
        return p.read_text(encoding="utf-8")
    raise ValueError(f"Unsupported format: {p.suffix}. Convert to .txt first.")


async def ingest_book(
    meta: BookMeta,
    graph: UniverseGraph,
    llm_client: Any = None,
    max_passages: Optional[int] = None,  # limit for testing
    passage_delay: float = 0.5,          # rate limiting between LLM calls
) -> IngestionReport:
    """
    Ingest a single book into the universe graph.
    Processes chunk by chunk, merging entities and detecting contradictions.
    """
    text = _read_book(meta.path)
    chunks = _chunk_text(text)
    if max_passages:
        chunks = chunks[:max_passages]

    report = IngestionReport(
        book_number=meta.book_number,
        title=meta.title,
        passages_processed=0,
        nodes_added=0,
        nodes_updated=0,
        edges_added=0,
        contradictions_found=0,
        errors=[],
    )

    for i, chunk in enumerate(chunks):
        try:
            source = SourceRef(
                book_number=meta.book_number,
                author=meta.author,
                chapter=f"passage_{i+1}",
                pov_character=meta.default_pov,
            )

            result = await extract_passage(chunk, source, llm_client)
            summary = merge_into_graph(result, source, graph)

            report.passages_processed += 1
            report.nodes_added += len(summary["added_nodes"])
            report.nodes_updated += len(summary["updated_nodes"])
            report.edges_added += len(summary["added_edges"])
            report.contradictions_found += len(summary["contradictions_found"])

            if passage_delay > 0:
                await asyncio.sleep(passage_delay)

        except Exception as e:
            report.errors.append(f"passage {i+1}: {e}")

    return report


async def ingest_books(
    books: list[BookMeta],
    graph: UniverseGraph,
    llm_client: Any = None,
    save_path: Optional[str] = None,
) -> list[IngestionReport]:
    """
    Ingest multiple books sequentially.
    Saves the graph after each book so progress is not lost.
    """
    reports = []
    for book in books:
        print(f"Ingesting book {book.book_number}: {book.title}...")
        report = await ingest_book(book, graph, llm_client)
        reports.append(report)
        print(f"  → {report.nodes_added} new, {report.nodes_updated} updated, "
              f"{report.contradictions_found} contradictions")
        if save_path:
            graph.save(save_path)
    return reports
