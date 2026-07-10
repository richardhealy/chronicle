"""
Chronicle graph model.

Two time axes on every node and edge:
  universe_time  — in-universe chronological order (nullable: not all facts are datable)
  publication_seq — book number (1-50) where this fact first appeared

Five node types: Character, Location, Event, Faction, Artefact
Three core edge types: RELATES_TO, PARTICIPATES_IN, CONTRADICTS

Contradiction is a first-class edge, not an overwrite.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Literal, Optional
from enum import Enum
import json
from pathlib import Path


NodeType = Literal["Character", "Location", "Event", "Faction", "Artefact"]
EdgeType = Literal["RELATES_TO", "PARTICIPATES_IN", "CONTRADICTS", "LOCATED_AT",
                   "MEMBER_OF", "PRECEDES", "ALIAS_OF"]
ConfidenceLevel = Literal["confirmed", "implied", "contradicted", "unknown"]


@dataclass
class SourceRef:
    """Where a claim comes from."""
    book_number: int          # 1-50
    author: str
    chapter: Optional[str] = None
    page_hint: Optional[str] = None
    pov_character: Optional[str] = None   # whose perspective this passage is from


@dataclass
class UniverseNode:
    id: str
    node_type: NodeType
    canonical_name: str
    aliases: list[str] = field(default_factory=list)
    properties: dict = field(default_factory=dict)
    # Timeline
    universe_time_earliest: Optional[float] = None   # relative units, nullable
    universe_time_latest: Optional[float] = None
    first_publication_seq: int = 0                   # book number where first mentioned
    # Provenance
    sources: list[SourceRef] = field(default_factory=list)
    confidence: ConfidenceLevel = "confirmed"

    def all_names(self) -> list[str]:
        return [self.canonical_name] + self.aliases


@dataclass
class UniverseEdge:
    id: str
    edge_type: EdgeType
    from_id: str
    to_id: str
    label: str                               # human-readable relationship description
    properties: dict = field(default_factory=dict)
    # Timeline
    universe_time: Optional[float] = None
    publication_seq: int = 0                 # book where this relationship is asserted
    # Provenance
    sources: list[SourceRef] = field(default_factory=list)
    confidence: ConfidenceLevel = "confirmed"
    # For CONTRADICTS edges
    contradicts_edge_id: Optional[str] = None    # which edge this contradicts
    contradiction_description: Optional[str] = None


@dataclass
class ContradictionRecord:
    """A surfaced contradiction between two claims about the same entity or event."""
    id: str
    node_or_edge_id: str          # what entity the contradiction is about
    claim_a: str                  # first claim
    source_a: SourceRef
    claim_b: str                  # contradicting claim
    source_b: SourceRef
    resolution: Optional[str] = None   # editorial note, if known
    resolved: bool = False


class UniverseGraph:
    """
    In-memory graph of the fictional universe.
    Backed by a JSON file for persistence; can target Neo4j in production.
    """

    def __init__(self):
        self.nodes: dict[str, UniverseNode] = {}
        self.edges: dict[str, UniverseEdge] = {}
        self.contradictions: dict[str, ContradictionRecord] = {}
        # Name → node id index (covers aliases)
        self._name_index: dict[str, str] = {}

    # ── Node operations ───────────────────────────────────────────────────────

    def add_node(self, node: UniverseNode) -> None:
        self.nodes[node.id] = node
        for name in node.all_names():
            self._name_index[name.lower()] = node.id

    def find_by_name(self, name: str) -> Optional[UniverseNode]:
        node_id = self._name_index.get(name.lower())
        return self.nodes.get(node_id) if node_id else None

    def find_by_name_fuzzy(self, name: str, threshold: float = 0.8) -> list[UniverseNode]:
        """Simple fuzzy match — in production use a proper fuzzy index."""
        from difflib import SequenceMatcher
        results = []
        name_lower = name.lower()
        for indexed_name, node_id in self._name_index.items():
            ratio = SequenceMatcher(None, name_lower, indexed_name).ratio()
            if ratio >= threshold:
                node = self.nodes.get(node_id)
                if node and node not in results:
                    results.append(node)
        return sorted(results, key=lambda n: SequenceMatcher(None, name_lower, n.canonical_name.lower()).ratio(), reverse=True)

    # ── Edge operations ───────────────────────────────────────────────────────

    def add_edge(self, edge: UniverseEdge) -> None:
        self.edges[edge.id] = edge

    def edges_from(self, node_id: str) -> list[UniverseEdge]:
        return [e for e in self.edges.values() if e.from_id == node_id]

    def edges_to(self, node_id: str) -> list[UniverseEdge]:
        return [e for e in self.edges.values() if e.to_id == node_id]

    def edges_involving(self, node_id: str) -> list[UniverseEdge]:
        return [e for e in self.edges.values()
                if e.from_id == node_id or e.to_id == node_id]

    def contradictions_for(self, node_id: str) -> list[ContradictionRecord]:
        return [c for c in self.contradictions.values()
                if c.node_or_edge_id == node_id]

    # ── Relationship path ─────────────────────────────────────────────────────

    def shortest_path(self, from_id: str, to_id: str, max_hops: int = 5) -> list[UniverseEdge]:
        """BFS shortest path between two nodes, ignoring CONTRADICTS edges."""
        if from_id == to_id:
            return []
        visited = {from_id}
        queue = [(from_id, [])]
        while queue:
            current, path = queue.pop(0)
            for edge in self.edges_from(current):
                if edge.edge_type == "CONTRADICTS":
                    continue
                nxt = edge.to_id
                new_path = path + [edge]
                if nxt == to_id:
                    return new_path
                if nxt not in visited and len(new_path) < max_hops:
                    visited.add(nxt)
                    queue.append((nxt, new_path))
            # Also traverse reverse direction
            for edge in self.edges_to(current):
                if edge.edge_type == "CONTRADICTS":
                    continue
                nxt = edge.from_id
                new_path = path + [edge]
                if nxt == to_id:
                    return new_path
                if nxt not in visited and len(new_path) < max_hops:
                    visited.add(nxt)
                    queue.append((nxt, new_path))
        return []  # no path found

    # ── Timeline queries ──────────────────────────────────────────────────────

    def events_in_range(self, earliest: float, latest: float) -> list[UniverseNode]:
        return [
            n for n in self.nodes.values()
            if n.node_type == "Event"
            and n.universe_time_earliest is not None
            and earliest <= n.universe_time_earliest <= latest
        ]

    def introduced_in_book(self, book_number: int) -> list[UniverseNode]:
        return [n for n in self.nodes.values() if n.first_publication_seq == book_number]

    # ── Persistence ───────────────────────────────────────────────────────────

    def to_dict(self) -> dict:
        def src_dict(s: SourceRef) -> dict:
            return {
                "book_number": s.book_number, "author": s.author,
                "chapter": s.chapter, "page_hint": s.page_hint,
                "pov_character": s.pov_character,
            }
        def node_dict(n: UniverseNode) -> dict:
            return {
                "id": n.id, "node_type": n.node_type,
                "canonical_name": n.canonical_name, "aliases": n.aliases,
                "properties": n.properties,
                "universe_time_earliest": n.universe_time_earliest,
                "universe_time_latest": n.universe_time_latest,
                "first_publication_seq": n.first_publication_seq,
                "sources": [src_dict(s) for s in n.sources],
                "confidence": n.confidence,
            }
        def edge_dict(e: UniverseEdge) -> dict:
            return {
                "id": e.id, "edge_type": e.edge_type,
                "from_id": e.from_id, "to_id": e.to_id,
                "label": e.label, "properties": e.properties,
                "universe_time": e.universe_time,
                "publication_seq": e.publication_seq,
                "sources": [src_dict(s) for s in e.sources],
                "confidence": e.confidence,
                "contradicts_edge_id": e.contradicts_edge_id,
                "contradiction_description": e.contradiction_description,
            }
        def contra_dict(c: ContradictionRecord) -> dict:
            return {
                "id": c.id,
                "node_or_edge_id": c.node_or_edge_id,
                "claim_a": c.claim_a, "source_a": src_dict(c.source_a),
                "claim_b": c.claim_b, "source_b": src_dict(c.source_b),
                "resolution": c.resolution, "resolved": c.resolved,
            }
        return {
            "nodes": [node_dict(n) for n in self.nodes.values()],
            "edges": [edge_dict(e) for e in self.edges.values()],
            "contradictions": [contra_dict(c) for c in self.contradictions.values()],
        }

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=2))

    @classmethod
    def load(cls, path: str | Path) -> "UniverseGraph":
        data = json.loads(Path(path).read_text())
        g = cls()

        def load_src(d: dict) -> SourceRef:
            return SourceRef(
                book_number=d["book_number"], author=d["author"],
                chapter=d.get("chapter"), page_hint=d.get("page_hint"),
                pov_character=d.get("pov_character"),
            )

        for nd in data.get("nodes", []):
            g.add_node(UniverseNode(
                id=nd["id"], node_type=nd["node_type"],
                canonical_name=nd["canonical_name"], aliases=nd.get("aliases", []),
                properties=nd.get("properties", {}),
                universe_time_earliest=nd.get("universe_time_earliest"),
                universe_time_latest=nd.get("universe_time_latest"),
                first_publication_seq=nd.get("first_publication_seq", 0),
                sources=[load_src(s) for s in nd.get("sources", [])],
                confidence=nd.get("confidence", "confirmed"),
            ))

        for ed in data.get("edges", []):
            g.add_edge(UniverseEdge(
                id=ed["id"], edge_type=ed["edge_type"],
                from_id=ed["from_id"], to_id=ed["to_id"],
                label=ed["label"], properties=ed.get("properties", {}),
                universe_time=ed.get("universe_time"),
                publication_seq=ed.get("publication_seq", 0),
                sources=[load_src(s) for s in ed.get("sources", [])],
                confidence=ed.get("confidence", "confirmed"),
                contradicts_edge_id=ed.get("contradicts_edge_id"),
                contradiction_description=ed.get("contradiction_description"),
            ))

        for cd in data.get("contradictions", []):
            c = ContradictionRecord(
                id=cd["id"], node_or_edge_id=cd["node_or_edge_id"],
                claim_a=cd["claim_a"], source_a=load_src(cd["source_a"]),
                claim_b=cd["claim_b"], source_b=load_src(cd["source_b"]),
                resolution=cd.get("resolution"), resolved=cd.get("resolved", False),
            )
            g.contradictions[c.id] = c

        return g
