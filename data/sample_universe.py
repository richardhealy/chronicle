"""
Sample fictional universe for testing — no API calls required.
A small fantasy world with three characters, two books, and one contradiction.
"""
import uuid
from chronicle.graph.model import (
    UniverseGraph, UniverseNode, UniverseEdge, ContradictionRecord, SourceRef
)

def build_sample_graph() -> UniverseGraph:
    g = UniverseGraph()

    # ── Characters ────────────────────────────────────────────────────────────
    kael = UniverseNode(
        id="char_kael", node_type="Character",
        canonical_name="Kael Dunmore",
        aliases=["the Wanderer", "Lord Kael", "the Grey Knight"],
        properties={"eye_colour": "blue", "allegiance": "The Order of Ash",
                    "first_seen": "The Ruins of Valdenmoor"},
        first_publication_seq=1,
        sources=[
            SourceRef(book_number=1, author="Aria Voss", chapter="Chapter 3"),
            SourceRef(book_number=7, author="Marcus Chen", chapter="Chapter 1"),
        ],
        universe_time_earliest=100.0, universe_time_latest=350.0,
    )

    sera = UniverseNode(
        id="char_sera", node_type="Character",
        canonical_name="Sera Nighthollow",
        aliases=["the Healer", "Lady Sera"],
        properties={"eye_colour": "green", "allegiance": "The Silver Circle",
                    "role": "court physician"},
        first_publication_seq=1,
        sources=[
            SourceRef(book_number=1, author="Aria Voss", chapter="Chapter 5"),
            SourceRef(book_number=12, author="Petra Lang", chapter="Chapter 8"),
        ],
        universe_time_earliest=120.0,
    )

    daris = UniverseNode(
        id="char_daris", node_type="Character",
        canonical_name="Commander Daris",
        aliases=["Daris the Ironhand"],
        properties={"role": "Military commander", "allegiance": "The Crown"},
        first_publication_seq=3,
        sources=[SourceRef(book_number=3, author="Aria Voss", chapter="Chapter 2")],
        universe_time_earliest=80.0,
    )

    queen = UniverseNode(
        id="char_queen", node_type="Character",
        canonical_name="Queen Mira Valdstone",
        aliases=["the Iron Queen", "Her Majesty"],
        properties={"role": "Monarch", "allegiance": "The Crown"},
        first_publication_seq=2,
        sources=[SourceRef(book_number=2, author="Aria Voss")],
        universe_time_earliest=50.0,
    )

    # ── Locations ─────────────────────────────────────────────────────────────
    tavern = UniverseNode(
        id="loc_tavern", node_type="Location",
        canonical_name="The Ember Crow Tavern",
        aliases=["the tavern at Greyhaven"],
        properties={"city": "Greyhaven", "significance": "Where Kael first met Sera"},
        first_publication_seq=1,
        sources=[SourceRef(book_number=1, author="Aria Voss")],
    )

    # ── Events ────────────────────────────────────────────────────────────────
    battle = UniverseNode(
        id="event_thornwall", node_type="Event",
        canonical_name="Battle of Thornwall",
        properties={"outcome": "Victory for the Crown", "casualties": "estimated 3000"},
        first_publication_seq=2,
        sources=[
            SourceRef(book_number=2, author="Aria Voss"),
            SourceRef(book_number=15, author="Marcus Chen", pov_character="Commander Daris"),
        ],
        universe_time_earliest=200.0,
    )

    for node in [kael, sera, daris, queen, tavern, battle]:
        g.add_node(node)

    # ── Relationships ─────────────────────────────────────────────────────────
    g.add_edge(UniverseEdge(
        id="edge_kael_sera_met", edge_type="RELATES_TO",
        from_id="char_kael", to_id="char_sera",
        label="first met at The Ember Crow Tavern",
        publication_seq=1, universe_time=120.0,
        sources=[SourceRef(book_number=1, author="Aria Voss")],
    ))
    g.add_edge(UniverseEdge(
        id="edge_kael_daris", edge_type="RELATES_TO",
        from_id="char_kael", to_id="char_daris",
        label="served under during the Succession War",
        publication_seq=3, universe_time=150.0,
        sources=[SourceRef(book_number=3, author="Aria Voss")],
    ))
    g.add_edge(UniverseEdge(
        id="edge_daris_queen", edge_type="RELATES_TO",
        from_id="char_daris", to_id="char_queen",
        label="is the cousin of",
        publication_seq=3,
        sources=[SourceRef(book_number=3, author="Aria Voss")],
    ))
    g.add_edge(UniverseEdge(
        id="edge_kael_battle", edge_type="PARTICIPATES_IN",
        from_id="char_kael", to_id="event_thornwall",
        label="fought in and survived",
        publication_seq=2,
        sources=[SourceRef(book_number=2, author="Aria Voss")],
    ))
    g.add_edge(UniverseEdge(
        id="edge_kael_tavern", edge_type="LOCATED_AT",
        from_id="char_kael", to_id="loc_tavern",
        label="frequented as a young man",
        publication_seq=1,
        sources=[SourceRef(book_number=1, author="Aria Voss")],
    ))
    g.add_edge(UniverseEdge(
        id="edge_kael_order", edge_type="MEMBER_OF",
        from_id="char_kael", to_id=next(
            n.id for n in g.nodes.values()
            if "Kael" in n.canonical_name
        ),
        label="founded The Order of Ash after Thornwall",
        publication_seq=7,
        sources=[SourceRef(book_number=7, author="Marcus Chen")],
    ))

    # ── Contradiction: Kael's eye colour ──────────────────────────────────────
    # Book 1 says blue; book 23 says grey
    g.contradictions["contra_eye"] = ContradictionRecord(
        id="contra_eye",
        node_or_edge_id="char_kael",
        claim_a="eye_colour: blue",
        source_a=SourceRef(book_number=1, author="Aria Voss", chapter="Chapter 3"),
        claim_b="eye_colour: grey",
        source_b=SourceRef(book_number=23, author="Petra Lang", chapter="Chapter 14"),
        resolution=None,
        resolved=False,
    )

    # Contradiction: who was at the tavern meeting
    g.contradictions["contra_tavern"] = ContradictionRecord(
        id="contra_tavern",
        node_or_edge_id="char_sera",
        claim_a="Sera Nighthollow was present at The Ember Crow Tavern when Kael arrived",
        source_a=SourceRef(book_number=7, author="Marcus Chen", chapter="Chapter 1"),
        claim_b="It was Sera's sister Lyra, not Sera, who met Kael that night",
        source_b=SourceRef(book_number=41, author="Junko Abe", chapter="Chapter 6"),
        resolution=None,
        resolved=False,
    )

    return g
