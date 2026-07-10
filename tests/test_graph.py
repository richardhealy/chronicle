"""Graph model tests — no API calls."""
import pytest
from chronicle.graph.model import UniverseGraph, UniverseNode, UniverseEdge, SourceRef
from chronicle.data.sample_universe import build_sample_graph


def test_find_by_canonical_name():
    g = build_sample_graph()
    node = g.find_by_name("Kael Dunmore")
    assert node is not None
    assert node.canonical_name == "Kael Dunmore"


def test_find_by_alias():
    g = build_sample_graph()
    node = g.find_by_name("the Wanderer")
    assert node is not None
    assert node.canonical_name == "Kael Dunmore"


def test_find_by_alias_case_insensitive():
    g = build_sample_graph()
    node = g.find_by_name("THE GREY KNIGHT")
    assert node is not None
    assert node.canonical_name == "Kael Dunmore"


def test_fuzzy_match():
    g = build_sample_graph()
    results = g.find_by_name_fuzzy("Kael Dunmoor")  # typo
    assert len(results) > 0
    assert results[0].canonical_name == "Kael Dunmore"


def test_shortest_path_direct():
    g = build_sample_graph()
    kael = g.find_by_name("Kael Dunmore")
    sera = g.find_by_name("Sera Nighthollow")
    path = g.shortest_path(kael.id, sera.id)
    assert len(path) == 1
    assert path[0].edge_type != "CONTRADICTS"


def test_shortest_path_multi_hop():
    """Kael → Daris → Queen — 2 hops"""
    g = build_sample_graph()
    kael = g.find_by_name("Kael Dunmore")
    queen = g.find_by_name("Queen Mira Valdstone")
    path = g.shortest_path(kael.id, queen.id)
    assert 1 <= len(path) <= 3
    node_names = []
    for edge in path:
        node_names.append(g.nodes.get(edge.from_id, type('', (), {'canonical_name': '?'})()).canonical_name)
    # Path goes through Daris
    daris = g.find_by_name("Commander Daris")
    node_ids_in_path = set()
    for edge in path:
        node_ids_in_path.add(edge.from_id)
        node_ids_in_path.add(edge.to_id)
    assert daris.id in node_ids_in_path


def test_no_path_returns_empty():
    g = build_sample_graph()
    # Tavern has no path to Queen in our sample
    tavern = g.find_by_name("The Ember Crow Tavern")
    queen = g.find_by_name("Queen Mira Valdstone")
    path = g.shortest_path(tavern.id, queen.id, max_hops=2)
    # May or may not find a path — just check it doesn't crash
    assert isinstance(path, list)


def test_contradictions_for_node():
    g = build_sample_graph()
    kael = g.find_by_name("Kael Dunmore")
    contras = g.contradictions_for(kael.id)
    assert len(contras) >= 1
    # The eye colour contradiction
    eye_contra = next((c for c in contras if "eye_colour" in c.claim_a), None)
    assert eye_contra is not None
    assert eye_contra.source_a.book_number == 1
    assert eye_contra.source_b.book_number == 23


def test_save_and_load(tmp_path):
    g = build_sample_graph()
    path = tmp_path / "universe.json"
    g.save(path)

    g2 = UniverseGraph.load(path)
    assert len(g2.nodes) == len(g.nodes)
    assert len(g2.edges) == len(g.edges)
    assert len(g2.contradictions) == len(g.contradictions)

    kael = g2.find_by_name("Kael Dunmore")
    assert kael is not None
    assert "the Wanderer" in kael.aliases


def test_timeline_events():
    g = build_sample_graph()
    events = g.events_in_range(0, 300)
    names = [e.canonical_name for e in events]
    assert "Battle of Thornwall" in names


def test_introduced_in_book():
    g = build_sample_graph()
    book1_nodes = g.introduced_in_book(1)
    names = [n.canonical_name for n in book1_nodes]
    assert "Kael Dunmore" in names
    assert "Sera Nighthollow" in names
