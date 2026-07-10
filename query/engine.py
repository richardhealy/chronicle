"""
Query engine — answers questions about the universe graph.

Five query types, each routed to the right graph operation:
  1. Character profile     — everything we know about a character
  2. Relationship          — how two entities are connected
  3. Contradictions        — all conflicts about an entity or in general
  4. Timeline              — events in chronological order
  5. Free question         — synthesise from graph context + LLM
"""
from __future__ import annotations
import asyncio
import os
from dataclasses import dataclass, field
from typing import Any, Literal, Optional
from chronicle.graph.model import UniverseGraph, UniverseNode, UniverseEdge, ContradictionRecord

QueryType = Literal["character", "relationship", "contradictions", "timeline", "free"]


@dataclass
class QueryResult:
    query_type: QueryType
    question: str
    answer: str
    sources: list[dict] = field(default_factory=list)   # book refs used
    graph_path: list[str] = field(default_factory=list)  # nodes traversed
    contradictions: list[dict] = field(default_factory=list)
    raw_context: str = ""


def _format_node(node: UniverseNode) -> str:
    lines = [f"**{node.canonical_name}** ({node.node_type})"]
    if node.aliases:
        lines.append(f"Also known as: {', '.join(node.aliases)}")
    for k, v in node.properties.items():
        lines.append(f"  {k}: {v}")
    books = sorted(set(s.book_number for s in node.sources))
    lines.append(f"  Appears in books: {books}")
    return "\n".join(lines)


def _format_edge(edge: UniverseEdge, graph: UniverseGraph) -> str:
    from_node = graph.nodes.get(edge.from_id)
    to_node = graph.nodes.get(edge.to_id)
    from_name = from_node.canonical_name if from_node else edge.from_id
    to_name = to_node.canonical_name if to_node else edge.to_id
    return f"{from_name} → [{edge.label}] → {to_name} (book {edge.publication_seq})"


def _format_contradiction(c: ContradictionRecord) -> dict:
    return {
        "about": c.node_or_edge_id,
        "claim_a": c.claim_a,
        "book_a": c.source_a.book_number,
        "author_a": c.source_a.author,
        "claim_b": c.claim_b,
        "book_b": c.source_b.book_number,
        "author_b": c.source_b.author,
        "resolved": c.resolved,
        "resolution": c.resolution,
    }


async def answer(
    question: str,
    graph: UniverseGraph,
    query_type: QueryType = "free",
    entity_name: Optional[str] = None,
    entity_b_name: Optional[str] = None,
    llm_client: Any = None,
) -> QueryResult:
    """Main entry point. Routes to the right query handler."""

    if query_type == "character":
        return await _character_query(question, entity_name or "", graph, llm_client)
    if query_type == "relationship":
        return await _relationship_query(question, entity_name or "", entity_b_name or "", graph, llm_client)
    if query_type == "contradictions":
        return await _contradiction_query(question, entity_name, graph, llm_client)
    if query_type == "timeline":
        return await _timeline_query(question, graph, llm_client)
    return await _free_query(question, graph, llm_client)


async def _character_query(
    question: str, name: str, graph: UniverseGraph, llm_client: Any
) -> QueryResult:
    node = graph.find_by_name(name)
    if not node:
        # Try fuzzy
        candidates = graph.find_by_name_fuzzy(name)
        if candidates:
            node = candidates[0]
        else:
            return QueryResult(
                query_type="character", question=question,
                answer=f"No character named '{name}' found in the universe graph.",
            )

    # Gather everything about this character
    node_text = _format_node(node)
    edges = graph.edges_involving(node.id)
    edge_texts = [_format_edge(e, graph) for e in edges if e.edge_type != "CONTRADICTS"]
    contradictions = graph.contradictions_for(node.id)
    contra_dicts = [_format_contradiction(c) for c in contradictions]

    context = f"{node_text}\n\nRelationships:\n" + "\n".join(edge_texts)
    if contradictions:
        context += f"\n\nContradictions ({len(contradictions)}):\n"
        for c in contradictions:
            context += f"  Book {c.source_a.book_number}: {c.claim_a}\n"
            context += f"  Book {c.source_b.book_number}: {c.claim_b}\n"

    answer_text = await _synthesise(question, context, llm_client)

    return QueryResult(
        query_type="character",
        question=question,
        answer=answer_text,
        sources=[{"book": s.book_number, "author": s.author} for s in node.sources],
        graph_path=[node.canonical_name],
        contradictions=contra_dicts,
        raw_context=context,
    )


async def _relationship_query(
    question: str, name_a: str, name_b: str,
    graph: UniverseGraph, llm_client: Any
) -> QueryResult:
    node_a = graph.find_by_name(name_a) or (graph.find_by_name_fuzzy(name_a) or [None])[0]
    node_b = graph.find_by_name(name_b) or (graph.find_by_name_fuzzy(name_b) or [None])[0]

    if not node_a or not node_b:
        missing = name_a if not node_a else name_b
        return QueryResult(
            query_type="relationship", question=question,
            answer=f"Could not find '{missing}' in the universe graph.",
        )

    path_edges = graph.shortest_path(node_a.id, node_b.id)
    path_nodes: list[str] = []

    if not path_edges:
        context = (
            f"No direct connection found between {node_a.canonical_name} "
            f"and {node_b.canonical_name} within 5 hops.\n\n"
            f"Known about {node_a.canonical_name}:\n{_format_node(node_a)}\n\n"
            f"Known about {node_b.canonical_name}:\n{_format_node(node_b)}"
        )
    else:
        path_nodes = [node_a.canonical_name]
        path_text = f"{node_a.canonical_name}"
        for edge in path_edges:
            next_node = graph.nodes.get(edge.to_id) or graph.nodes.get(edge.from_id)
            next_name = next_node.canonical_name if next_node else "?"
            path_text += f" → [{edge.label}] → {next_name}"
            path_nodes.append(next_name)
        context = (
            f"Connection path:\n{path_text}\n\n"
            f"Path length: {len(path_edges)} hop(s)\n"
            f"Sources: books {sorted(set(e.publication_seq for e in path_edges))}"
        )

    answer_text = await _synthesise(question, context, llm_client)
    return QueryResult(
        query_type="relationship", question=question,
        answer=answer_text, graph_path=path_nodes, raw_context=context,
    )


async def _contradiction_query(
    question: str, entity_name: Optional[str],
    graph: UniverseGraph, llm_client: Any
) -> QueryResult:
    if entity_name:
        node = graph.find_by_name(entity_name)
        if node:
            contradictions = graph.contradictions_for(node.id)
        else:
            contradictions = list(graph.contradictions.values())
    else:
        contradictions = list(graph.contradictions.values())

    if not contradictions:
        target = f"about '{entity_name}'" if entity_name else "in the universe"
        return QueryResult(
            query_type="contradictions", question=question,
            answer=f"No contradictions found {target}.",
        )

    contra_dicts = [_format_contradiction(c) for c in contradictions]
    context = f"Found {len(contradictions)} contradiction(s):\n\n"
    for c in contradictions:
        context += (
            f"Book {c.source_a.book_number} ({c.source_a.author}): {c.claim_a}\n"
            f"Book {c.source_b.book_number} ({c.source_b.author}): {c.claim_b}\n"
        )
        if c.resolution:
            context += f"Resolution: {c.resolution}\n"
        context += "\n"

    answer_text = await _synthesise(question, context, llm_client)
    return QueryResult(
        query_type="contradictions", question=question,
        answer=answer_text, contradictions=contra_dicts, raw_context=context,
    )


async def _timeline_query(
    question: str, graph: UniverseGraph, llm_client: Any
) -> QueryResult:
    # Get all events with universe time, sorted
    events = [
        n for n in graph.nodes.values()
        if n.node_type == "Event" and n.universe_time_earliest is not None
    ]
    events.sort(key=lambda e: e.universe_time_earliest or 0)

    # Also get events without time (order unknown)
    undated = [n for n in graph.nodes.values() if n.node_type == "Event" and n.universe_time_earliest is None]

    context = "CHRONOLOGICAL TIMELINE (in-universe order):\n\n"
    for ev in events:
        context += f"[t={ev.universe_time_earliest}] {ev.canonical_name}\n"
        context += f"  Books: {sorted(set(s.book_number for s in ev.sources))}\n"
        if ev.properties:
            for k, v in ev.properties.items():
                context += f"  {k}: {v}\n"
        context += "\n"

    if undated:
        context += f"\nUNDATED EVENTS ({len(undated)} — order unknown in-universe):\n"
        for ev in undated:
            context += f"  {ev.canonical_name} (books {sorted(set(s.book_number for s in ev.sources))})\n"

    answer_text = await _synthesise(question, context, llm_client)
    return QueryResult(
        query_type="timeline", question=question,
        answer=answer_text, raw_context=context,
    )


async def _free_query(
    question: str, graph: UniverseGraph, llm_client: Any
) -> QueryResult:
    """For free-form questions: search the name index for entities mentioned,
    then build context from those entities."""
    # Simple keyword extraction from the question
    words = set(question.lower().split())
    stop_words = {"the", "a", "an", "is", "are", "was", "were", "what", "who",
                  "how", "when", "where", "why", "which", "between", "and", "or",
                  "of", "in", "at", "to", "for", "with", "about", "any", "all"}
    keywords = {w.rstrip("?!.,;:") for w in words} - stop_words

    found_nodes = []
    seen_ids: set[str] = set()
    # Match on name index
    for name, node_id in graph._name_index.items():
        if any(kw in name.lower() for kw in keywords):
            node = graph.nodes.get(node_id)
            if node and node.id not in seen_ids:
                found_nodes.append(node)
                seen_ids.add(node.id)
    # Also match on canonical name substrings and property values
    for node in graph.nodes.values():
        if node.id in seen_ids:
            continue
        full = node.canonical_name.lower()
        if any(kw in full for kw in keywords):
            found_nodes.append(node)
            seen_ids.add(node.id)
            continue
        for prop_val in node.properties.values():
            if any(kw in str(prop_val).lower() for kw in keywords):
                found_nodes.append(node)
                seen_ids.add(node.id)
                break

    if not found_nodes:
        context = (
            f"No directly matching entities found for the question.\n"
            f"The universe graph contains {len(graph.nodes)} entities "
            f"and {len(graph.edges)} relationships."
        )
    else:
        context = f"Relevant entities ({len(found_nodes)} found):\n\n"
        for node in found_nodes[:10]:  # cap at 10
            context += _format_node(node) + "\n\n"
            edges = graph.edges_involving(node.id)[:5]
            for e in edges:
                if e.edge_type != "CONTRADICTS":
                    context += f"  {_format_edge(e, graph)}\n"
            context += "\n"

    answer_text = await _synthesise(question, context, llm_client)
    return QueryResult(
        query_type="free", question=question,
        answer=answer_text,
        sources=[{"node": n.canonical_name} for n in found_nodes],
        raw_context=context,
    )


async def _synthesise(question: str, context: str, llm_client: Any) -> str:
    """Ask the LLM to answer the question from the graph context."""
    if llm_client is None:
        llm_client = _build_client()

    system = (
        "You are a knowledgeable guide to a fictional universe. "
        "Answer the question using ONLY the provided graph context. "
        "Cite which books your information comes from. "
        "If there are contradictions, surface them explicitly. "
        "If the context is insufficient to answer, say so."
    )
    prompt = f"QUESTION: {question}\n\nGRAPH CONTEXT:\n{context}"

    if callable(llm_client):
        return llm_client(system, prompt)

    model = os.getenv("LLM_MODEL", "claude-sonnet-4-6")

    if isinstance(llm_client, dict) and llm_client.get("type") == "anthropic":
        resp = await asyncio.to_thread(
            llm_client["client"].messages.create,
            model=model, max_tokens=1024,
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
        return resp.content[0].text

    if callable(llm_client):
        return llm_client(system, prompt)

    return f"[synthesis unavailable — no LLM client]\n\nContext:\n{context}"


def _build_client() -> Any:
    provider = os.getenv("LLM_PROVIDER", "anthropic")
    if provider == "anthropic":
        from anthropic import Anthropic
        return {"type": "anthropic", "client": Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])}
    from openai import AsyncOpenAI
    return {"type": "openai", "client": AsyncOpenAI(api_key=os.environ["OPENAI_API_KEY"])}
