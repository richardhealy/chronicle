"""
LLM extraction pipeline.

For each book passage, extract:
  - Named entities (Character, Location, Event, Faction, Artefact)
  - Aliases and alternative names
  - Relationships between entities
  - Timeline hints (before/after/during other events)
  - The POV character (whose perspective the passage is from)
  - Confidence level for each claim

Returns structured data that gets merged into the UniverseGraph.
"""
from __future__ import annotations
import json
import asyncio
import os
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional
from chronicle.graph.model import (
    UniverseGraph, UniverseNode, UniverseEdge, ContradictionRecord,
    SourceRef, NodeType, EdgeType
)


EXTRACTION_SYSTEM = """\
You are a continuity editor for a multi-author fiction series. Your job is to
extract structured facts from a passage of text. Extract ONLY what is explicitly
stated or clearly implied — never invent details.

For each entity you find, note ALL names and aliases used. Flag any claim that
seems to contradict something a careful reader might know (e.g. inconsistent
descriptions). Note the POV (point-of-view character) if discernible.

Reply with a JSON object matching the schema exactly. Be conservative: it is
better to extract fewer confident facts than many uncertain ones.
"""

EXTRACTION_SCHEMA = """\
{
  "pov_character": "name or null",
  "entities": [
    {
      "type": "Character|Location|Event|Faction|Artefact",
      "canonical_name": "the most complete name used",
      "aliases": ["other names or titles used in this passage"],
      "properties": {"key": "value — e.g. eye_colour, role, allegiance"},
      "universe_time_hint": "before/after/during <event> or null",
      "confidence": "confirmed|implied|unknown"
    }
  ],
  "relationships": [
    {
      "from_entity": "canonical name",
      "to_entity": "canonical name",
      "type": "RELATES_TO|PARTICIPATES_IN|LOCATED_AT|MEMBER_OF|PRECEDES|ALIAS_OF",
      "label": "plain English description e.g. 'is the father of'",
      "confidence": "confirmed|implied|unknown"
    }
  ],
  "potential_contradictions": [
    {
      "description": "what seems inconsistent",
      "entities_involved": ["name1", "name2"]
    }
  ]
}
"""


@dataclass
class ExtractionResult:
    pov_character: Optional[str]
    entities: list[dict]
    relationships: list[dict]
    potential_contradictions: list[dict]
    raw_response: str
    tokens_used: int = 0


async def extract_passage(
    text: str,
    source: SourceRef,
    llm_client: Any = None,
) -> ExtractionResult:
    """Extract structured facts from a single passage."""
    if llm_client is None:
        llm_client = _build_client()

    prompt = f"""Extract structured facts from this passage.

SOURCE: Book {source.book_number} by {source.author}{f', chapter {source.chapter}' if source.chapter else ''}

PASSAGE:
{text}

SCHEMA TO FOLLOW:
{EXTRACTION_SCHEMA}

Reply with only the JSON object, no other text."""

    raw = await _call_llm(llm_client, EXTRACTION_SYSTEM, prompt)

    try:
        # Strip markdown code fences if present
        clean = raw.strip()
        if clean.startswith("```"):
            clean = "\n".join(clean.split("\n")[1:])
            if clean.endswith("```"):
                clean = clean[:-3]
        data = json.loads(clean)
        return ExtractionResult(
            pov_character=data.get("pov_character"),
            entities=data.get("entities", []),
            relationships=data.get("relationships", []),
            potential_contradictions=data.get("potential_contradictions", []),
            raw_response=raw,
        )
    except json.JSONDecodeError:
        return ExtractionResult(
            pov_character=None, entities=[], relationships=[],
            potential_contradictions=[], raw_response=raw,
        )


def merge_into_graph(
    result: ExtractionResult,
    source: SourceRef,
    graph: UniverseGraph,
) -> dict:
    """
    Merge extraction results into the graph.
    Returns a summary of what was added, updated, or flagged as contradictions.
    """
    added_nodes = []
    updated_nodes = []
    added_edges = []
    contradictions_found = []

    # ── Merge entities ────────────────────────────────────────────────────────
    entity_name_to_id: dict[str, str] = {}

    for ent in result.entities:
        canonical = ent.get("canonical_name", "").strip()
        if not canonical:
            continue

        node_type: NodeType = ent.get("type", "Character")
        aliases = [a for a in ent.get("aliases", []) if a and a != canonical]
        properties = ent.get("properties", {})
        confidence = ent.get("confidence", "confirmed")

        # Check if this entity already exists (by canonical name or alias)
        existing = graph.find_by_name(canonical)
        if not existing:
            for alias in aliases:
                existing = graph.find_by_name(alias)
                if existing:
                    break

        if existing:
            # Update existing node
            entity_name_to_id[canonical] = existing.id
            for alias in aliases:
                entity_name_to_id[alias] = existing.id

            # Merge aliases
            new_aliases = [a for a in aliases if a not in existing.aliases and a != existing.canonical_name]
            existing.aliases.extend(new_aliases)

            # Merge properties — detect contradictions
            for key, value in properties.items():
                if key in existing.properties and existing.properties[key] != value:
                    # Contradiction detected
                    c_id = f"contradiction_{uuid.uuid4().hex[:8]}"
                    contradiction = ContradictionRecord(
                        id=c_id,
                        node_or_edge_id=existing.id,
                        claim_a=f"{key}: {existing.properties[key]}",
                        source_a=existing.sources[0] if existing.sources else source,
                        claim_b=f"{key}: {value}",
                        source_b=source,
                    )
                    graph.contradictions[c_id] = contradiction
                    contradictions_found.append(c_id)
                else:
                    existing.properties[key] = value

            # Add source if not already present
            if not any(s.book_number == source.book_number for s in existing.sources):
                existing.sources.append(source)
            updated_nodes.append(existing.canonical_name)

        else:
            # New node
            node_id = f"{node_type.lower()}_{uuid.uuid4().hex[:8]}"
            node = UniverseNode(
                id=node_id,
                node_type=node_type,
                canonical_name=canonical,
                aliases=aliases,
                properties=properties,
                first_publication_seq=source.book_number,
                sources=[source],
                confidence=confidence,
            )
            graph.add_node(node)
            entity_name_to_id[canonical] = node_id
            for alias in aliases:
                entity_name_to_id[alias] = node_id
            added_nodes.append(canonical)

    # ── Merge relationships ───────────────────────────────────────────────────
    for rel in result.relationships:
        from_name = rel.get("from_entity", "")
        to_name = rel.get("to_entity", "")
        from_id = entity_name_to_id.get(from_name) or (graph.find_by_name(from_name) and graph.find_by_name(from_name).id)
        to_id = entity_name_to_id.get(to_name) or (graph.find_by_name(to_name) and graph.find_by_name(to_name).id)

        if not from_id or not to_id:
            continue

        edge_id = f"edge_{uuid.uuid4().hex[:8]}"
        edge = UniverseEdge(
            id=edge_id,
            edge_type=rel.get("type", "RELATES_TO"),
            from_id=from_id,
            to_id=to_id,
            label=rel.get("label", ""),
            publication_seq=source.book_number,
            sources=[source],
            confidence=rel.get("confidence", "confirmed"),
        )
        graph.add_edge(edge)
        added_edges.append(rel.get("label", edge_id))

    # ── Flag potential contradictions ─────────────────────────────────────────
    for pc in result.potential_contradictions:
        desc = pc.get("description", "")
        involved = pc.get("entities_involved", [])
        node_id = None
        for name in involved:
            n = graph.find_by_name(name)
            if n:
                node_id = n.id
                break
        c_id = f"flagged_{uuid.uuid4().hex[:8]}"
        c = ContradictionRecord(
            id=c_id,
            node_or_edge_id=node_id or "unknown",
            claim_a=desc,
            source_a=source,
            claim_b="(flagged during extraction — needs review)",
            source_b=source,
        )
        graph.contradictions[c_id] = c
        contradictions_found.append(c_id)

    return {
        "added_nodes": added_nodes,
        "updated_nodes": updated_nodes,
        "added_edges": added_edges,
        "contradictions_found": contradictions_found,
    }


def _build_client() -> Any:
    provider = os.getenv("LLM_PROVIDER", "anthropic")
    if provider == "anthropic":
        from anthropic import Anthropic
        return {"type": "anthropic", "client": Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])}
    from openai import AsyncOpenAI
    return {"type": "openai", "client": AsyncOpenAI(api_key=os.environ["OPENAI_API_KEY"])}


async def _call_llm(client: Any, system: str, user: str) -> str:
    if callable(client):
        return client(system, user)

    model = os.getenv("LLM_MODEL", "claude-sonnet-4-6")

    if isinstance(client, dict) and client.get("type") == "anthropic":
        resp = await asyncio.to_thread(
            client["client"].messages.create,
            model=model,
            max_tokens=2048,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        return resp.content[0].text

    if isinstance(client, dict) and client.get("type") == "openai":
        resp = await client["client"].chat.completions.create(
            model=model,
            max_tokens=2048,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        )
        return resp.choices[0].message.content or ""

    raise ValueError(f"Unknown client: {type(client)}")
