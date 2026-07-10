# chronicle

A knowledge graph system for multi-author fiction universes. Ingest 50 books from different authors, then ask: how are two characters connected across books, what contradictions exist about a character, what is the in-universe timeline of events, or what does every book say about a specific event from their different perspectives.

Naive RAG fails here because the answer to most interesting questions lives in relationships and contradictions across books, not in any single passage. `chronicle` builds a typed knowledge graph with two time axes, contradiction as a first-class edge type, and five query modes that route to the right graph operation.

---

## The five query types

| Query | What it does |
|---|---|
| `character` | Everything the universe knows about a character — all aliases, properties, relationships, contradictions, and which books they appear in |
| `relationship` | How two entities are connected, via BFS shortest path across the graph |
| `contradictions` | All detected conflicts about an entity or across the whole universe, with the source book and author for each side |
| `timeline` | Events in in-universe chronological order (separate from publication order) |
| `free` | Any question — keyword-matched entities, graph context assembled, LLM synthesises |

---

## Why this is hard (and what chronicle does about it)

**Five problems naive RAG cannot solve:**

1. **Aliases.** Kael in book 1 is "the Wanderer" in book 12 and "Lord Kael Dunmore" in book 34. Chronicle resolves all aliases to one canonical entity with a name index.

2. **Two time axes.** Book 23 describes events that happened before book 1. Chronicle tracks `universe_time` (when it happened in the story world) separately from `publication_seq` (which book introduced it).

3. **Contradictions need surfacing, not averaging.** Books 1 and 23 disagree about the colour of Kael's eyes. Chronicle records this as a `ContradictionRecord` with both claims and both sources — not silently overwriting one with the other.

4. **Relationships are graph problems.** "How is Kael connected to the Queen?" is answered by traversing: Kael served under Commander Daris, who is the Queen's cousin. That's a 2-hop graph path, not a nearest-neighbour search.

5. **Multiple author perspectives on the same event.** The Battle of Thornwall appears in books 2 and 15 from different POVs. Chronicle tags each assertion with its source and POV character.

---

## Quickstart

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # add ANTHROPIC_API_KEY

# Run all tests (no API key needed)
pytest tests/ -v

# Ingest books
python -c "
import asyncio
from chronicle.graph.model import UniverseGraph
from chronicle.ingest.book import BookMeta, ingest_books

graph = UniverseGraph()
books = [
    BookMeta(book_number=1, author='Aria Voss', title='The Ruins of Valdenmoor', path='books/book01.txt'),
    BookMeta(book_number=2, author='Aria Voss', title='The Crown at Thornwall',  path='books/book02.txt'),
    # ... add all 50
]
asyncio.run(ingest_books(books, graph, save_path='universe.json'))
"

# Query
python -c "
import asyncio
from chronicle.graph.model import UniverseGraph
from chronicle.query.engine import answer

graph = UniverseGraph.load('universe.json')

# Who is Kael?
result = asyncio.run(answer('Who is Kael Dunmore?', graph, query_type='character', entity_name='Kael Dunmore'))
print(result.answer)

# Contradictions
result = asyncio.run(answer('What contradictions exist about Kael?', graph, query_type='contradictions', entity_name='Kael Dunmore'))
for c in result.contradictions:
    print(f'  Book {c[\"book_a\"]} says: {c[\"claim_a\"]}')
    print(f'  Book {c[\"book_b\"]} says: {c[\"claim_b\"]}')

# Relationship
result = asyncio.run(answer('How is Kael connected to the Queen?', graph, query_type='relationship', entity_name='Kael Dunmore', entity_b_name='Queen Mira Valdstone'))
print(result.graph_path)  # ['Kael Dunmore', 'Commander Daris', 'Queen Mira Valdstone']
"
```

---

## Architecture

```
chronicle/
  graph/
    model.py          UniverseGraph, UniverseNode, UniverseEdge, ContradictionRecord
                      Two time axes: universe_time and publication_seq
                      Five node types: Character, Location, Event, Faction, Artefact
                      CONTRADICTS edges are first-class, not silent overwrites
  extract/
    extractor.py      LLM extraction: entities, aliases, relationships, timeline hints
                      Merges into the graph and detects property contradictions on merge
  ingest/
    book.py           Parse a book file → chunks → extract each → merge into graph
                      Handles incremental: add book 51 any time, graph updates in place
  query/
    engine.py         Five query types routed to the right graph operation
                      BFS shortest path for relationships
                      Contradiction records surfaced by entity
                      In-universe timeline sorted by universe_time
  data/
    sample_universe.py  Pre-built sample graph (4 characters, 2 contradictions, no API needed)
  tests/              27 tests, all passing, no API calls required
```

---

## The graph model

Every node and edge carries two time values:

```python
universe_time_earliest: float | None   # when it happened in the story world
publication_seq: int                   # which book number introduced it
```

Contradictions are stored as `ContradictionRecord` objects, not overwritten:

```python
ContradictionRecord(
    node_or_edge_id="char_kael",
    claim_a="eye_colour: blue",     # book 1, author Aria Voss
    source_a=SourceRef(book_number=1, author="Aria Voss"),
    claim_b="eye_colour: grey",     # book 23, author Petra Lang
    source_b=SourceRef(book_number=23, author="Petra Lang"),
)
```

---

## Adding a new book

```python
from chronicle.graph.model import UniverseGraph
from chronicle.ingest.book import BookMeta, ingest_book
import asyncio

graph = UniverseGraph.load("universe.json")
meta = BookMeta(book_number=51, author="New Author", title="The Final Age", path="books/book51.txt")
report = asyncio.run(ingest_book(meta, graph))
print(f"{report.nodes_added} new entities, {report.contradictions_found} new contradictions")
graph.save("universe.json")
```

The graph updates incrementally — no rebuild needed.

---

## Test results

```
27 passed in 0.05s  (no API calls)
```

Tests cover: canonical name lookup, alias lookup, case-insensitive alias, fuzzy matching, direct path, multi-hop path (Kael→Daris→Queen), contradiction detection on merge, save/load round-trip, timeline filtering, incremental ingestion, all five query types.

---

## Relationship to the portfolio

`chronicle` is the hardest flavour of RAG: temporal, relational, multi-source, and contradiction-aware. It builds on the patterns from `lattice` (GraphRAG, multi-hop traversal) and `palimpsest` (temporal, evolving corpus), adding the domain-specific layers those projects don't cover: alias resolution, dual time axes, contradiction as a first-class graph edge, multi-author perspective tagging, and incremental book ingestion.
