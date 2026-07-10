"""Query engine tests — stub LLM, no API calls."""
import asyncio
import pytest
from chronicle.data.sample_universe import build_sample_graph
from chronicle.query.engine import answer


def stub_llm(response: str = "Synthesised answer."):
    def client(system, prompt):
        return response
    return client


def test_character_query_kael():
    g = build_sample_graph()
    result = asyncio.run(answer(
        "Who is Kael Dunmore?", g, query_type="character",
        entity_name="Kael Dunmore", llm_client=stub_llm("Kael is a warrior.")
    ))
    assert result.query_type == "character"
    assert "Kael" in result.raw_context
    assert len(result.sources) > 0


def test_character_query_by_alias():
    g = build_sample_graph()
    result = asyncio.run(answer(
        "Tell me about the Wanderer.", g, query_type="character",
        entity_name="the Wanderer", llm_client=stub_llm()
    ))
    assert "Kael" in result.raw_context


def test_character_query_surfaces_contradictions():
    g = build_sample_graph()
    result = asyncio.run(answer(
        "What colour are Kael's eyes?", g, query_type="character",
        entity_name="Kael Dunmore", llm_client=stub_llm()
    ))
    # The context should include the contradiction
    assert "Contradiction" in result.raw_context or len(result.contradictions) > 0


def test_relationship_query_direct():
    g = build_sample_graph()
    result = asyncio.run(answer(
        "How are Kael and Sera connected?", g, query_type="relationship",
        entity_name="Kael Dunmore", entity_b_name="Sera Nighthollow",
        llm_client=stub_llm("They met at the tavern.")
    ))
    assert result.query_type == "relationship"
    assert len(result.graph_path) >= 2


def test_relationship_query_multi_hop():
    g = build_sample_graph()
    result = asyncio.run(answer(
        "How is Kael connected to the Queen?", g, query_type="relationship",
        entity_name="Kael Dunmore", entity_b_name="Queen Mira Valdstone",
        llm_client=stub_llm()
    ))
    assert result.query_type == "relationship"
    # Should traverse Kael → Daris → Queen
    assert len(result.graph_path) >= 2


def test_contradiction_query_specific():
    g = build_sample_graph()
    result = asyncio.run(answer(
        "Are there contradictions about Kael?", g, query_type="contradictions",
        entity_name="Kael Dunmore", llm_client=stub_llm()
    ))
    assert result.query_type == "contradictions"
    assert len(result.contradictions) >= 1
    # Eye colour contradiction
    eye = next((c for c in result.contradictions if "eye" in c["claim_a"].lower()), None)
    assert eye is not None
    assert eye["book_a"] == 1
    assert eye["book_b"] == 23


def test_contradiction_query_all():
    g = build_sample_graph()
    result = asyncio.run(answer(
        "What are all the contradictions?", g, query_type="contradictions",
        llm_client=stub_llm()
    ))
    assert len(result.contradictions) >= 2


def test_timeline_query():
    g = build_sample_graph()
    result = asyncio.run(answer(
        "What is the timeline of events?", g, query_type="timeline",
        llm_client=stub_llm()
    ))
    assert result.query_type == "timeline"
    assert "Battle of Thornwall" in result.raw_context
    assert "CHRONOLOGICAL" in result.raw_context


def test_free_query():
    g = build_sample_graph()
    result = asyncio.run(answer(
        "What do we know about Thornwall?", g, query_type="free",
        llm_client=stub_llm("The Battle of Thornwall was decisive.")
    ))
    assert result.query_type == "free"
    assert len(result.sources) > 0


def test_unknown_character_graceful():
    g = build_sample_graph()
    result = asyncio.run(answer(
        "Who is Zorphax the Destroyer?", g, query_type="character",
        entity_name="Zorphax the Destroyer", llm_client=stub_llm()
    ))
    assert "not found" in result.answer.lower() or "No character" in result.answer
