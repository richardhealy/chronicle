"""Ingestion tests — stub LLM, no API calls, no real book files."""
import asyncio
import json
import pytest
from pathlib import Path
from chronicle.graph.model import UniverseGraph
from chronicle.ingest.book import BookMeta, ingest_book, _chunk_text
from chronicle.extract.extractor import ExtractionResult, merge_into_graph
from chronicle.graph.model import SourceRef


# ── Chunking ──────────────────────────────────────────────────────────────────

def test_chunking_respects_paragraphs():
    text = "\n\n".join([f"Paragraph {i}. " + "Word " * 100 for i in range(20)])
    chunks = _chunk_text(text, max_chars=500)
    assert len(chunks) > 1
    for chunk in chunks:
        assert len(chunk) <= 600  # some tolerance for last paragraph


def test_chunking_single_short_text():
    text = "Short story. Very short."
    chunks = _chunk_text(text)
    assert len(chunks) == 1


# ── Extraction merge ──────────────────────────────────────────────────────────

def test_merge_new_entity():
    g = UniverseGraph()
    source = SourceRef(book_number=1, author="Test Author")
    result = ExtractionResult(
        pov_character=None,
        entities=[{
            "type": "Character",
            "canonical_name": "Elia Darkwood",
            "aliases": ["the Shadowed One"],
            "properties": {"role": "assassin"},
            "universe_time_hint": None,
            "confidence": "confirmed",
        }],
        relationships=[],
        potential_contradictions=[],
        raw_response="",
    )
    summary = merge_into_graph(result, source, g)
    assert "Elia Darkwood" in summary["added_nodes"]
    assert g.find_by_name("Elia Darkwood") is not None
    assert g.find_by_name("the Shadowed One") is not None  # alias indexed


def test_merge_property_contradiction():
    g = UniverseGraph()
    source1 = SourceRef(book_number=1, author="Author A")
    source2 = SourceRef(book_number=5, author="Author B")

    # First extraction: eye_colour blue
    r1 = ExtractionResult(
        pov_character=None,
        entities=[{"type": "Character", "canonical_name": "Rowan",
                   "aliases": [], "properties": {"eye_colour": "blue"},
                   "universe_time_hint": None, "confidence": "confirmed"}],
        relationships=[], potential_contradictions=[], raw_response="",
    )
    merge_into_graph(r1, source1, g)

    # Second extraction: eye_colour green (contradiction)
    r2 = ExtractionResult(
        pov_character=None,
        entities=[{"type": "Character", "canonical_name": "Rowan",
                   "aliases": [], "properties": {"eye_colour": "green"},
                   "universe_time_hint": None, "confidence": "confirmed"}],
        relationships=[], potential_contradictions=[], raw_response="",
    )
    summary2 = merge_into_graph(r2, source2, g)

    # Contradiction should be recorded
    assert len(summary2["contradictions_found"]) >= 1
    assert len(g.contradictions) >= 1


def test_merge_relationship():
    g = UniverseGraph()
    source = SourceRef(book_number=1, author="Test Author")

    r = ExtractionResult(
        pov_character=None,
        entities=[
            {"type": "Character", "canonical_name": "Aldric", "aliases": [],
             "properties": {}, "universe_time_hint": None, "confidence": "confirmed"},
            {"type": "Character", "canonical_name": "Brea", "aliases": [],
             "properties": {}, "universe_time_hint": None, "confidence": "confirmed"},
        ],
        relationships=[{
            "from_entity": "Aldric", "to_entity": "Brea",
            "type": "RELATES_TO", "label": "is the mentor of",
            "confidence": "confirmed",
        }],
        potential_contradictions=[], raw_response="",
    )
    summary = merge_into_graph(r, source, g)
    assert len(summary["added_edges"]) == 1
    aldric = g.find_by_name("Aldric")
    edges = g.edges_from(aldric.id)
    assert len(edges) == 1
    assert "mentor" in edges[0].label


def test_ingest_book_stub(tmp_path):
    """Full ingest pipeline with a stub LLM and a tiny book file."""
    book_file = tmp_path / "book1.txt"
    book_file.write_text(
        "The warrior Kael entered the tavern.\n\n"
        "He had grey eyes and wore a tattered cloak.\n\n"
        "Sera was already seated in the corner, her green eyes watching him."
    )

    stub_response = json.dumps({
        "pov_character": None,
        "entities": [
            {"type": "Character", "canonical_name": "Kael",
             "aliases": [], "properties": {"eye_colour": "grey"},
             "universe_time_hint": None, "confidence": "confirmed"},
            {"type": "Character", "canonical_name": "Sera",
             "aliases": [], "properties": {"eye_colour": "green"},
             "universe_time_hint": None, "confidence": "confirmed"},
        ],
        "relationships": [{
            "from_entity": "Kael", "to_entity": "Sera",
            "type": "RELATES_TO", "label": "encountered",
            "confidence": "confirmed",
        }],
        "potential_contradictions": [],
    })

    def stub_llm(system, user):
        return stub_response

    g = UniverseGraph()
    meta = BookMeta(
        book_number=1, author="Test Author",
        title="Test Book", path=book_file
    )
    report = asyncio.run(ingest_book(
        meta, g, llm_client=stub_llm,
        max_passages=1, passage_delay=0
    ))

    assert report.passages_processed == 1
    assert report.nodes_added == 2
    assert g.find_by_name("Kael") is not None
    assert g.find_by_name("Sera") is not None
