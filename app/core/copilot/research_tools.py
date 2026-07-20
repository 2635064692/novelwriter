# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""Deterministic research-tool surface for copilot tool-loop runs."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from app.core.indexing import WINDOW_INDEX_STATUS_FRESH
from app.core.copilot.graph_read import CopilotGraphReadGateway, normalize_graph_uuid
from app.core.copilot.messages import CopilotTextKey, get_copilot_text
from app.core.copilot.scope import ScopeSnapshot
from app.core.copilot.workspace import EvidencePack, Workspace, make_pack_id
from app.language_policy import get_language_policy
from app.models import Chapter, Novel, WorldSystem

logger = logging.getLogger(__name__)

MAX_EVIDENCE_PACKS = 12
MAX_GRAPH_ENTITY_PACKS = 5
MAX_GRAPH_REL_PACKS = 5
MAX_SEMANTIC_FALLBACK_ENTITIES = 2
MAX_SEMANTIC_FALLBACK_RELS = 2
MAX_EDGE_ENDPOINT_HYDRATE = 20
_QUERY_TERM_SPLIT_RE = re.compile(r"[\s,，、；;|/]+")


def _tool_text(
    interaction_locale: str,
    text_key: CopilotTextKey,
    **params: object,
) -> str:
    return get_copilot_text(text_key, locale=interaction_locale, **params)


def _append_tool_labeled_line(
    text: str,
    *,
    interaction_locale: str,
    label_key: CopilotTextKey,
    value: str,
) -> str:
    label = _tool_text(interaction_locale, label_key)
    return f"{text}\n{label}: {value}"

_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "load_scope_snapshot",
            "description": "Re-load world-model state: entities, relationships, systems, drafts. Use when you need a fresh view.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find",
            "description": (
                "Search evidence packs. Returns pack_id/preview/anchor_terms only (no graph uuids). "
                "Next step is open(pack_id) to get source_refs, then read with those uuids. "
                "For world_rows: short Graphiti queries (1-4 proper names or relation cues). "
                "For outline: volume/chapter refs. Prefer world_rows for entity/relationship facts."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": (
                            "Graph (world_rows/all graph path): short hybrid-search string — "
                            "entity names, item/location/event names, or brief relation phrases "
                            "(e.g. \"虎啸\", \"虎啸 禅杖\", \"萧炎 小医仙\"). "
                            "2-24 Chinese chars or 1-4 high-signal tokens; no pronouns, no long questions, "
                            "no chapter numbers. "
                            "Outline scope only: volume/chapter refs (e.g. \"第一卷 第2章\", \"2\", \"2-30\")."
                        ),
                    },
                    "scope": {
                        "type": "string",
                        "enum": ["world_rows", "outline", "all"],
                        "description": (
                            "world_rows: Graphiti entity/relationship (+ systems keyword). "
                            "outline: outline systems by volume/chapter ref. "
                            "all: world_rows plus chapter text fallback when few packs. "
                            "Default: all."
                        ),
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open",
            "description": (
                "Expand a find pack. Returns source_refs with graph entity/relationship uuids "
                "required by read. Always open before read for graph targets."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "pack_id": {"type": "string", "description": "Pack ID from a find result (pk_*)"},
                    "expand_chars": {"type": "integer", "description": "Max chars to expand (default 2000)"},
                },
                "required": ["pack_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read",
            "description": (
                "Read live world state. entity/relationship ids must be source_refs[].id from open "
                "(canonical graph uuid). Never pass pack_id (pk_ent_*/pk_rel_*) as id."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "target_refs": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "type": {"type": "string", "enum": ["entity", "relationship", "system"]},
                                "id": {
                                    "type": "string",
                                    "description": (
                                        "From open.source_refs[].id for entity/relationship (uuid). "
                                        "System: numeric id as string. Not pack_id."
                                    ),
                                },
                            },
                            "required": ["type", "id"],
                        },
                        "description": "Targets to read",
                    },
                },
                "required": ["target_refs"],
            },
        },
    },
]


async def dispatch_tool(
    tool_name: str,
    tool_args: dict[str, Any],
    db: Session,
    novel_id: int,
    snapshot: ScopeSnapshot,
    workspace: Workspace,
    interaction_locale: str = "zh",
) -> str:
    """Dispatch a single research tool call."""
    if tool_name == "find":
        return await _tool_find(
            tool_args.get("query", ""),
            tool_args.get("scope", "all"),
            db,
            novel_id,
            snapshot.novel,
            snapshot,
            workspace,
            interaction_locale,
        )
    if tool_name == "open":
        return _tool_open(
            tool_args.get("pack_id", ""),
            tool_args.get("expand_chars", 2000),
            db,
            snapshot.novel,
            workspace,
            interaction_locale,
        )
    if tool_name == "read":
        return await _tool_read(tool_args.get("target_refs", []), db, novel_id, snapshot)
    return json.dumps(
        {
            "error": _tool_text(
                interaction_locale,
                CopilotTextKey.TOOL_UNKNOWN_TOOL,
                tool_name=tool_name,
            ),
        },
        ensure_ascii=False,
    )


def tool_load_scope_snapshot(snapshot: ScopeSnapshot) -> str:
    """Render a structured summary for the live scope snapshot tool."""
    entity_names = [
        f"{entity.name}({entity.entity_type})" + (" [draft]" if entity.status == "draft" else "")
        for entity in snapshot.entities[:40]
    ]
    draft_count = (
        len(snapshot.draft_entities)
        + len(snapshot.draft_relationships)
        + len(snapshot.draft_systems)
    )
    chapter_summaries = list(getattr(snapshot, "chapter_summaries", None) or [])
    summary_lines = [
        {
            "chapter_number": record.chapter_number,
            "chapter_title": record.chapter_title,
            "summary": (record.summary or "")[:200],
            "uuid": record.uuid,
            "source": record.source,
        }
        for record in chapter_summaries[:10]
    ]
    return json.dumps({
        "profile": snapshot.profile,
        "focus_variant": snapshot.focus_variant,
        "focus_entity_id": snapshot.focus_entity_id,
        "entities": entity_names,
        "entity_count": len(snapshot.entities),
        "relationship_count": len(snapshot.relationships),
        "systems": [system.name for system in snapshot.systems],
        "draft_count": draft_count,
        "chapter_summary_count": len(chapter_summaries),
        "chapter_summaries": summary_lines,
    }, ensure_ascii=False)


@dataclass(frozen=True, slots=True)
class QueryTerm:
    raw: str
    normalized: str


def _extract_query_terms(query: str, language: str | None) -> list[QueryTerm]:
    raw_query = (query or "").strip()
    if not raw_query:
        return []

    policy = get_language_policy(language, sample_text=raw_query)
    raw_chunks = [chunk.strip() for chunk in _QUERY_TERM_SPLIT_RE.split(raw_query) if chunk.strip()]
    candidate_terms: list[str] = []

    if len(raw_chunks) > 1:
        candidate_terms.extend(raw_chunks)
    else:
        candidate_terms.append(raw_query)
        try:
            from app.core.indexing.builder import get_tokenizer

            tokenizer = get_tokenizer(policy.language)
            candidate_terms.extend(tokenizer.tokenize(raw_query))
        except Exception:
            logger.debug("Copilot query tokenization fallback engaged", exc_info=True)

    extracted: list[QueryTerm] = []
    seen: set[str] = set()
    for raw_term in candidate_terms:
        cleaned = policy.normalize_token(raw_term)
        normalized = policy.normalize_for_matching(cleaned)
        if len(normalized) < 2 or normalized in seen:
            continue
        seen.add(normalized)
        extracted.append(QueryTerm(raw=cleaned, normalized=normalized))

    return extracted[:12]


def _find_term_matches(
    text: str,
    query_terms: list[QueryTerm],
    *,
    language: str | None,
) -> list[tuple[int, int, QueryTerm]]:
    if not text or not query_terms:
        return []

    policy = get_language_policy(language, sample_text=text)
    normalized_text = policy.normalize_for_matching(text)
    matches: list[tuple[int, int, QueryTerm]] = []

    for term in query_terms:
        search_from = 0
        while search_from < len(normalized_text):
            pos = normalized_text.find(term.normalized, search_from)
            if pos == -1:
                break
            end = pos + len(term.normalized)
            if policy.match_has_word_boundaries(normalized_text, pos, end):
                matches.append((pos, end, term))
            search_from = max(pos + 1, end)

    matches.sort(key=lambda item: item[0])
    return matches


def _resolve_excerpt_window(
    text: str,
    matches: list[tuple[int, int, QueryTerm]],
) -> tuple[int, int]:
    if not text:
        return 0, 0
    if not matches:
        return 0, min(len(text), 500)

    cluster_start = matches[0][0]
    cluster_end = matches[0][1]
    for start, end, _ in matches[1:4]:
        if start - cluster_end > 220:
            break
        cluster_end = end

    start = max(0, cluster_start - 200)
    end = min(len(text), cluster_end + 320)
    if end <= start:
        end = min(len(text), start + 500)
    return start, end


def _summarize_matched_terms(matches: list[tuple[int, int, QueryTerm]]) -> list[str]:
    terms: list[str] = []
    seen: set[str] = set()
    for _, _, term in matches:
        if term.normalized in seen:
            continue
        seen.add(term.normalized)
        terms.append(term.raw)
    return terms


async def _tool_find(
    query: str,
    scope_filter: str,
    db: Session,
    _novel_id: int,
    novel: Novel,
    snapshot: ScopeSnapshot,
    workspace: Workspace,
    interaction_locale: str = "zh",
) -> str:
    packs: list[EvidencePack] = []

    if scope_filter in ("world_rows", "all"):
        packs += await _find_from_world_rows(query, _novel_id, snapshot, interaction_locale)

    if scope_filter in ("story_text", "all"):
        packs += _find_from_window_index(query, db, _novel_id, novel, snapshot)

    if scope_filter == "drafts":
        packs += _find_from_draft_auditors(snapshot, interaction_locale)

    if scope_filter == "outline":
        packs += _find_from_outline(query, snapshot, interaction_locale)

    if len(packs) < 3 and scope_filter in ("story_text", "all"):
        packs += _find_from_chapters(query, db, novel)

    deduped = _deduplicate_packs(packs)[:MAX_EVIDENCE_PACKS]
    for pack in deduped:
        workspace.evidence_packs[pack.pack_id] = pack

    return json.dumps({
        "packs": [
            {
                "pack_id": pack.pack_id,
                "preview": pack.preview_excerpt[:300],
                "anchor_terms": pack.anchor_terms,
                "support_count": pack.support_count,
            }
            for pack in deduped
        ],
        "total_found": len(deduped),
    }, ensure_ascii=False)


def _entity_match_blob(view) -> str:
    return "\n".join(
        [
            view.name or "",
            *(view.aliases or []),
            view.description or "",
            view.summary or "",
        ]
    )


def _normalize_name(name: str) -> str:
    return (name or "").strip().casefold()


def _rank_entity_views(views: list, query: str, query_terms: list, language: str) -> list:
    qn = _normalize_name(query)
    scored: list[tuple[tuple[int, int, int], object]] = []
    for idx, view in enumerate(views):
        name_n = _normalize_name(view.name)
        exact = 0 if qn and name_n == qn else 1
        blob = _entity_match_blob(view)
        lexical = 0
        if query_terms:
            hits = _find_term_matches(blob, query_terms, language=language)
            lexical = 0 if hits else 1
        elif qn and qn in name_n:
            lexical = 0
        else:
            lexical = 1
        scored.append(((exact, lexical, idx), view))
    scored.sort(key=lambda item: item[0])
    return [v for _, v in scored]


def _rank_rel_views(
    views: list,
    query_terms: list,
    language: str,
    names: dict[str, str],
) -> list:
    scored: list[tuple[tuple[int, int], object]] = []
    for idx, view in enumerate(views):
        src = names.get(view.source_id, "")
        tgt = names.get(view.target_id, "")
        text = f"{src}\n{tgt}\n{view.label or ''}\n{view.description or ''}"
        lexical = 1
        if query_terms:
            hits = _find_term_matches(text, query_terms, language=language)
            lexical = 0 if hits else 1
        scored.append(((lexical, idx), view))
    scored.sort(key=lambda item: item[0])
    return [v for _, v in scored]


def _take_with_recall_guard(
    ranked: list,
    *,
    is_lexical: Callable[[Any], bool],
    cap: int,
    fallback: int,
    query_terms: list,
) -> list:
    """Prefer lexical hits; keep up to `fallback` non-hits for semantic recall."""
    if not ranked:
        return []
    if not query_terms:
        return ranked[:cap]
    kept: list = []
    fallback_used = 0
    for item in ranked:
        if len(kept) >= cap:
            break
        if is_lexical(item):
            kept.append(item)
        elif fallback_used < fallback:
            kept.append(item)
            fallback_used += 1
    return kept


async def _hydrate_edge_endpoint_names(
    gateway: CopilotGraphReadGateway,
    entity_views: list,
    rel_views: list,
) -> dict[str, str]:
    names = {v.id: v.name for v in entity_views if v.id}
    missing: list[str] = []
    seen: set[str] = set(names)
    for rel in rel_views:
        for uid in (rel.source_id, rel.target_id):
            if uid and uid not in seen:
                seen.add(uid)
                missing.append(uid)
    missing = missing[:MAX_EDGE_ENDPOINT_HYDRATE]
    if not missing:
        return names

    import asyncio

    async def _one(uid: str) -> tuple[str, str | None]:
        try:
            view = await gateway.get_entity(uid)
            return uid, (view.name if view else None)
        except Exception:
            return uid, None

    results = await asyncio.gather(*(_one(u) for u in missing))
    for uid, name in results:
        if name:
            names[uid] = name
    return names


async def _find_from_world_rows(
    query: str,
    novel_id: int,
    snapshot: ScopeSnapshot,
    interaction_locale: str = "zh",
) -> list[EvidencePack]:
    """entity/rel 走 Gateway dual search；hydrate 边端点；recall_guard 打包。systems 仍 RDB。"""
    packs: list[EvidencePack] = []
    gateway = CopilotGraphReadGateway(novel_id)
    entity_views, rel_views = await gateway.search(query, MAX_EVIDENCE_PACKS)
    language = snapshot.novel_language
    query_terms = _extract_query_terms(query, language)
    names = await _hydrate_edge_endpoint_names(gateway, entity_views, rel_views)

    ranked_ents = _rank_entity_views(entity_views, query, query_terms, language)
    ranked_rels = _rank_rel_views(rel_views, query_terms, language, names)

    def _ent_lexical(view) -> bool:
        if not query_terms:
            return True
        return bool(
            _find_term_matches(
                _entity_match_blob(view),
                query_terms,
                language=language,
            )
        )

    def _rel_lexical(view) -> bool:
        if not query_terms:
            return True
        src = names.get(view.source_id, "")
        tgt = names.get(view.target_id, "")
        text = f"{src}\n{tgt}\n{view.label or ''}\n{view.description or ''}"
        return bool(_find_term_matches(text, query_terms, language=language))

    kept_ents = _take_with_recall_guard(
        ranked_ents,
        is_lexical=_ent_lexical,
        cap=MAX_GRAPH_ENTITY_PACKS,
        fallback=MAX_SEMANTIC_FALLBACK_ENTITIES,
        query_terms=query_terms,
    )
    kept_rels = _take_with_recall_guard(
        ranked_rels,
        is_lexical=_rel_lexical,
        cap=MAX_GRAPH_REL_PACKS,
        fallback=MAX_SEMANTIC_FALLBACK_RELS,
        query_terms=query_terms,
    )

    for view in kept_ents:
        entity = gateway.project_entity(view)
        match_terms = (
            _summarize_matched_terms(
                _find_term_matches(
                    _entity_match_blob(view),
                    query_terms,
                    language=language,
                )
            )
            if query_terms
            else ([entity.name] if entity.name else [])
        )
        if not match_terms and entity.name:
            match_terms = [entity.name]
        excerpt = f"{entity.name} ({entity.entity_type}): {(entity.description or '')[:300]}"
        packs.append(
            EvidencePack(
                pack_id=make_pack_id(f"pk_ent_{entity.id}", excerpt[:100]),
                source_refs=[{"type": "entity", "id": entity.id}],
                preview_excerpt=excerpt[:500],
                anchor_terms=(match_terms or [entity.name])[:5],
                support_count=max(1, len(match_terms or [entity.name])),
                related_targets=[{"type": "entity", "id": entity.id, "name": entity.name}],
            )
        )

    for view in kept_rels:
        relationship = gateway.project_relationship(view)
        src_name = names.get(relationship.source_id) or f"#{relationship.source_id}"
        tgt_name = names.get(relationship.target_id) or f"#{relationship.target_id}"
        text = (
            f"{src_name} --[{relationship.label}]--> {tgt_name}: "
            f"{(relationship.description or '')[:200]}"
        )
        match_terms = (
            _summarize_matched_terms(
                _find_term_matches(text, query_terms, language=language)
            )
            if query_terms
            else ([relationship.label] if relationship.label else [])
        )
        if not match_terms:
            match_terms = [relationship.label] if relationship.label else ["relationship"]
        packs.append(
            EvidencePack(
                pack_id=make_pack_id(f"pk_rel_{relationship.id}", text[:100]),
                source_refs=[{"type": "relationship", "id": relationship.id}],
                preview_excerpt=text[:500],
                anchor_terms=(match_terms or [relationship.label or "rel"])[:5],
                support_count=max(1, len(match_terms or [1])),
                related_targets=[
                    {"type": "entity", "id": relationship.source_id, "name": src_name},
                    {"type": "entity", "id": relationship.target_id, "name": tgt_name},
                ],
            )
        )

    if query_terms:
        for system in snapshot.systems:
            text = f"{system.name} ({system.display_type}): {(system.description or '')[:300]}"
            if system.constraints:
                text = _append_tool_labeled_line(
                    text,
                    interaction_locale=interaction_locale,
                    label_key=CopilotTextKey.TEXT_CONSTRAINTS_LABEL,
                    value="; ".join(str(item)[:80] for item in system.constraints[:6]),
                )
            match_terms = _summarize_matched_terms(
                _find_term_matches(text, query_terms, language=language)
            )
            if not match_terms:
                continue
            packs.append(
                EvidencePack(
                    pack_id=make_pack_id(f"pk_sys_{system.id}", text[:100]),
                    source_refs=[{"type": "system", "id": system.id}],
                    preview_excerpt=text[:500],
                    anchor_terms=match_terms[:5],
                    support_count=len(match_terms),
                    related_targets=[{"type": "system", "id": system.id, "name": system.name}],
                )
            )

    return packs


def _find_from_window_index(
    query: str,
    db: Session,
    _novel_id: int,
    novel: Novel,
    snapshot: ScopeSnapshot,
) -> list[EvidencePack]:
    from app.core.indexing.window_index import NovelIndex

    lifecycle = snapshot.window_index_state
    if not (
        lifecycle
        and lifecycle.status == WINDOW_INDEX_STATUS_FRESH
        and lifecycle.has_payload
        and novel.window_index
    ):
        return []

    query_terms = _extract_query_terms(query, novel.language or snapshot.novel_language)
    if not query_terms:
        return []

    candidate_name_rows: list[tuple[str, list[str]]] = []
    for entity in snapshot.entities:
        match_terms = _summarize_matched_terms(
            _find_term_matches(
                "\n".join([entity.name, *(entity.aliases or [])]),
                query_terms,
                language=novel.language or snapshot.novel_language,
            )
        )
        if match_terms:
            candidate_name_rows.append((entity.name, match_terms))

    candidate_name_rows.sort(key=lambda item: (-len(item[1]), item[0]))
    if not candidate_name_rows:
        candidate_name_rows = [(query.strip(), [query.strip()])]

    packs: list[EvidencePack] = []
    try:
        index = NovelIndex.from_msgpack(novel.window_index)
    except Exception:
        logger.debug("Window index load failed in find", exc_info=True)
        return []

    seen_windows: set[tuple[int, int]] = set()
    for name, anchor_terms in candidate_name_rows[:5]:
        windows = index.find_entity_passages(name, limit=4)
        for window in windows:
            key = (window.chapter_id, window.start_pos)
            if key in seen_windows:
                continue
            seen_windows.add(key)

            chapter = db.get(Chapter, window.chapter_id)
            if not chapter or not chapter.content:
                continue
            start = max(0, window.start_pos)
            end = min(len(chapter.content), window.end_pos)
            text = chapter.content[start:end]
            if not text.strip():
                continue

            packs.append(EvidencePack(
                pack_id=make_pack_id(f"pk_ch_{chapter.id}_{start}_{end}", text[:100]),
                source_refs=[{
                    "type": "chapter",
                    "chapter_id": chapter.id,
                    "chapter_number": chapter.chapter_number,
                    "start_pos": start,
                    "end_pos": end,
                }],
                preview_excerpt=text[:500],
                anchor_terms=anchor_terms[:5] or [name],
                support_count=max(window.entity_count, len(anchor_terms)),
                related_targets=[{"type": "chapter", "chapter_id": chapter.id}],
            ))

    return packs


def _find_from_draft_auditors(
    snapshot: ScopeSnapshot,
    interaction_locale: str = "zh",
) -> list[EvidencePack]:
    packs: list[EvidencePack] = []

    for entity in snapshot.draft_entities:
        issues: list[str] = []
        if not entity.description or not entity.description.strip():
            issues.append(_tool_text(interaction_locale, CopilotTextKey.TOOL_ISSUE_MISSING_DESCRIPTION))
        if not entity.aliases:
            issues.append(_tool_text(interaction_locale, CopilotTextKey.TOOL_ISSUE_NO_ALIASES))
        attrs = snapshot.attributes_by_entity.get(entity.id, [])
        if not attrs:
            issues.append(_tool_text(interaction_locale, CopilotTextKey.TOOL_ISSUE_NO_ATTRIBUTES))
        if issues:
            excerpt = _tool_text(
                interaction_locale,
                CopilotTextKey.TOOL_DRAFT_ENTITY_ISSUES_EXCERPT,
                entity_name=entity.name,
                entity_type=entity.entity_type,
                issues=", ".join(issues),
            )
            packs.append(EvidencePack(
                pack_id=make_pack_id(f"pk_draft_ent_{entity.id}", excerpt),
                source_refs=[{"type": "entity", "id": entity.id}],
                preview_excerpt=excerpt,
                anchor_terms=[entity.name],
                support_count=len(issues),
                related_targets=[{"type": "entity", "id": entity.id, "name": entity.name}],
                conflict_group="draft_quality",
            ))

    for relationship in snapshot.draft_relationships:
        if not relationship.description or not relationship.description.strip():
            src = snapshot.entities_by_id.get(relationship.source_id)
            tgt = snapshot.entities_by_id.get(relationship.target_id)
            excerpt = _tool_text(
                interaction_locale,
                CopilotTextKey.TOOL_DRAFT_RELATIONSHIP_MISSING_DESCRIPTION_EXCERPT,
                source_name=src.name if src else "?",
                label=relationship.label,
                target_name=tgt.name if tgt else "?",
            )
            packs.append(EvidencePack(
                pack_id=make_pack_id(f"pk_draft_rel_{relationship.id}", excerpt),
                source_refs=[{"type": "relationship", "id": relationship.id}],
                preview_excerpt=excerpt,
                anchor_terms=[relationship.label],
                support_count=1,
                related_targets=[],
                conflict_group="draft_quality",
            ))

    for system in snapshot.draft_systems:
        issues: list[str] = []
        if not system.description or not system.description.strip():
            issues.append(_tool_text(interaction_locale, CopilotTextKey.TOOL_ISSUE_MISSING_DESCRIPTION))
        if not system.constraints:
            issues.append(_tool_text(interaction_locale, CopilotTextKey.TOOL_ISSUE_NO_CONSTRAINTS))
        if issues:
            excerpt = _tool_text(
                interaction_locale,
                CopilotTextKey.TOOL_DRAFT_SYSTEM_ISSUES_EXCERPT,
                system_name=system.name,
                issues=", ".join(issues),
            )
            packs.append(EvidencePack(
                pack_id=make_pack_id(f"pk_draft_sys_{system.id}", excerpt),
                source_refs=[{"type": "system", "id": system.id}],
                preview_excerpt=excerpt,
                anchor_terms=[system.name],
                support_count=len(issues),
                related_targets=[{"type": "system", "id": system.id, "name": system.name}],
                conflict_group="draft_quality",
            ))

    return packs


_CN_DIGIT_MAP: dict[str, int] = {
    "零": 0, "一": 1, "二": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
    "十": 10, "百": 100, "千": 1000,
}

_CN_GROUP_RE = re.compile(r"第([\u4e00-\u9fff\d]+)(卷|章)")


def _chinese_to_int(s: str) -> int | None:
    s = s.strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    total = 0
    unit = 1
    prev_digit = 0
    has_valid = False
    for ch in reversed(s):
        val = _CN_DIGIT_MAP.get(ch)
        if val is None:
            return None
        has_valid = True
        if val >= 10:
            unit = val if val > unit else unit * val
            prev_digit = 0
        else:
            total += val * unit
            prev_digit = val
    if prev_digit == 0 and unit > 1:
        total += unit
    if unit == 1 and len(s) > 1:
        return None
    return total if has_valid else None


def _parse_outline_query(query: str) -> list[tuple[int, int | None]]:
    raw = (query or "").strip()
    if not raw:
        return []

    targets: list[tuple[int, int | None]] = []
    seen: set[tuple[int, int | None]] = set()
    current_vol: int | None = None
    last_end = 0

    for m in _CN_GROUP_RE.finditer(raw):
        prefix = raw[last_end:m.start()].strip()
        last_end = m.end()
        if prefix:
            current_vol = None

        num_str = m.group(1)
        category = m.group(2)

        if category == "卷":
            vol = _chinese_to_int(num_str)
            if vol is not None:
                current_vol = vol
                key = (vol, None)
                if key not in seen:
                    seen.add(key)
                    targets.append(key)
        else:
            if current_vol is not None:
                chapters = _resolve_chapter_numbers(num_str)
                for ch in chapters:
                    key = (current_vol, ch)
                    if key not in seen:
                        seen.add(key)
                        targets.append(key)
            else:
                ch = _chinese_to_int(num_str)
                if ch is not None:
                    key = (None, ch)
                    if key not in seen:
                        seen.add(key)
                        targets.append(key)

    if not targets:
        return _parse_outline_query_legacy(raw)

    return targets


def _resolve_chapter_numbers(num_str: str) -> list[int]:
    full = _chinese_to_int(num_str)
    if full is not None:
        return [full]
    chapters: list[int] = []
    for ch_char in num_str:
        val = _CN_DIGIT_MAP.get(ch_char)
        if val is not None and 1 <= val <= 9:
            if val not in chapters:
                chapters.append(val)
    return chapters


def _parse_outline_query_legacy(raw: str) -> list[tuple[int, int | None]]:
    tokens = re.split(r"[,，\s]+", raw)
    targets: list[tuple[int, int | None]] = []
    seen: set[tuple[int, int | None]] = set()
    for token in tokens:
        token = token.strip()
        if not token:
            continue
        match = re.fullmatch(r"(\d+)-(\d+)", token)
        if match:
            vol = int(match.group(1))
            ch = int(match.group(2))
            key = (vol, ch)
            if key not in seen:
                seen.add(key)
                targets.append(key)
            continue
        match = re.fullmatch(r"(\d+)", token)
        if match:
            vol = int(match.group(1))
            key = (vol, None)
            if key not in seen:
                seen.add(key)
                targets.append(key)
    return targets


def _find_from_outline(
    query: str,
    snapshot: ScopeSnapshot,
    interaction_locale: str = "zh",
) -> list[EvidencePack]:
    outline_systems = [s for s in snapshot.systems if s.display_type == "outline"]
    if not outline_systems:
        return []

    targets = _parse_outline_query(query)
    if not targets:
        return []

    packs: list[EvidencePack] = []
    for system in outline_systems:
        data = dict(system.data or {})
        volume_number = data.get("volume_number")
        if not isinstance(volume_number, int):
            continue

        chapters: list[dict[str, Any]] = data.get("chapters") or []

        for target_vol, target_ch in targets:
            if target_vol is not None and volume_number != target_vol:
                continue

            if target_ch is None:
                outline_text = str(data.get("outline_text") or "")
                volume_title = str(data.get("volume_title") or "")
                label = _tool_text(interaction_locale, CopilotTextKey.TEXT_RESOURCE_SYSTEM)
                preview = f"[{label}] {volume_title}\n{outline_text}"[:500]
                packs.append(EvidencePack(
                    pack_id=make_pack_id(f"pk_vol_{system.id}_{volume_number}", preview[:100]),
                    source_refs=[{"type": "system", "id": system.id}],
                    preview_excerpt=preview,
                    anchor_terms=[f"volume_{volume_number}"],
                    support_count=1,
                    related_targets=[{"type": "system", "id": system.id, "name": system.name, "volume_number": volume_number}],
                ))
            else:
                for ch in chapters:
                    chapter_number = ch.get("chapter_number")
                    if not isinstance(chapter_number, int) or chapter_number != target_ch:
                        continue
                    brief_text = str(ch.get("brief_text") or "")
                    chapter_title = str(ch.get("chapter_title") or "")
                    preview = f"Ch.{chapter_number} {chapter_title}\n{brief_text}"[:500]
                    packs.append(EvidencePack(
                        pack_id=make_pack_id(f"pk_ch_{system.id}_{volume_number}_{chapter_number}", preview[:100]),
                        source_refs=[{"type": "system", "id": system.id}],
                        preview_excerpt=preview,
                        anchor_terms=[f"volume_{volume_number}", f"chapter_{chapter_number}"],
                        support_count=1,
                        related_targets=[{"type": "system", "id": system.id, "name": system.name, "volume_number": volume_number, "chapter_number": chapter_number}],
                    ))
                    break

    return packs


def _find_from_chapters(query: str, db: Session, novel: Novel) -> list[EvidencePack]:
    query_terms = _extract_query_terms(query, novel.language)
    if not query_terms:
        return []

    scored: list[tuple[int, int, int, EvidencePack]] = []
    chapters = (
        db.query(Chapter)
        .filter(Chapter.novel_id == novel.id)
        .order_by(Chapter.chapter_number.asc())
        .all()
    )
    for chapter in chapters:
        if not chapter.content:
            continue
        matches = _find_term_matches(chapter.content, query_terms, language=novel.language)
        if not matches:
            continue
        matched_terms = _summarize_matched_terms(matches)
        start, end = _resolve_excerpt_window(chapter.content, matches)
        text = chapter.content[start:end]
        pack = EvidencePack(
            pack_id=make_pack_id(f"pk_ch_{chapter.id}_{start}_{end}", text[:100]),
            source_refs=[{
                "type": "chapter",
                "chapter_id": chapter.id,
                "chapter_number": chapter.chapter_number,
                "start_pos": start,
                "end_pos": end,
            }],
            preview_excerpt=text[:500],
            anchor_terms=matched_terms[:5],
            support_count=len(matched_terms),
            related_targets=[{"type": "chapter", "chapter_id": chapter.id}],
        )
        scored.append((len(matched_terms), len(matches), chapter.chapter_number, pack))

    scored.sort(key=lambda item: (-item[0], -item[1], item[2]))
    return [item[3] for item in scored[:MAX_EVIDENCE_PACKS]]


def _deduplicate_packs(packs: list[EvidencePack]) -> list[EvidencePack]:
    seen: dict[str, EvidencePack] = {}
    for pack in packs:
        if pack.pack_id not in seen or pack.support_count > seen[pack.pack_id].support_count:
            seen[pack.pack_id] = pack
    return sorted(
        seen.values(),
        key=lambda pack: (-(pack.support_count or 0), pack.pack_id),
    )


def _tool_open(
    pack_id: str,
    expand_chars: int,
    db: Session,
    _novel: Novel,
    workspace: Workspace,
    interaction_locale: str = "zh",
) -> str:
    pack = workspace.evidence_packs.get(pack_id)
    if not pack:
        return json.dumps(
            {
                "error": _tool_text(
                    interaction_locale,
                    CopilotTextKey.TOOL_UNKNOWN_PACK,
                    pack_id=pack_id,
                ),
            },
            ensure_ascii=False,
        )

    expand_chars = min(expand_chars or 2000, 4000)
    for ref in pack.source_refs:
        if ref.get("type") == "chapter" and ref.get("chapter_id"):
            chapter = db.get(Chapter, ref["chapter_id"])
            if chapter and chapter.content:
                start = max(0, ref.get("start_pos", 0) - 200)
                end = min(len(chapter.content), ref.get("end_pos", 0) + expand_chars)
                pack.expanded_text = chapter.content[start:end]

    if pack_id not in workspace.opened_pack_ids:
        workspace.opened_pack_ids.append(pack_id)

    return json.dumps({
        "pack_id": pack_id,
        "expanded_text": pack.expanded_text or pack.preview_excerpt,
        "source_refs": pack.source_refs,
    }, ensure_ascii=False)


def _is_legacy_rdb_id(ref_id: Any) -> bool:
    """entity/relationship id 为 int 或纯数字串时视为 legacy RDB id（图谱用 uuid）。"""
    if isinstance(ref_id, bool):
        return False
    if isinstance(ref_id, int):
        return True
    if isinstance(ref_id, str) and ref_id.strip().isdigit():
        return True
    return False


def _graph_ref_error(ref_type: str, ref_id: Any, error: str) -> dict[str, Any]:
    message = (
        "entity/relationship ids are now graph uuids; integer ids are no longer supported"
        if error == "legacy_ref_unsupported"
        else "entity/relationship id must be a valid graph uuid"
    )
    return {
        "type": ref_type,
        "id": ref_id,
        "error": error,
        "message": message,
    }


async def _tool_read(
    target_refs: list[dict[str, Any]],
    db: Session,
    novel_id: int,
    snapshot: ScopeSnapshot,
) -> str:
    gateway = CopilotGraphReadGateway(novel_id)
    results: list[dict[str, Any]] = []
    for ref in target_refs[:10]:
        ref_type = ref.get("type", "")
        ref_id = ref.get("id")
        if ref_type in ("entity", "relationship"):
            if _is_legacy_rdb_id(ref_id):
                results.append(_graph_ref_error(ref_type, ref_id, "legacy_ref_unsupported"))
                continue
            graph_uuid = normalize_graph_uuid(ref_id)
            if graph_uuid is None:
                results.append(_graph_ref_error(ref_type, ref_id, "invalid_ref"))
                continue
            ref_id = graph_uuid
        elif not ref_id:
            continue
        if ref_type == "entity":
            entity = snapshot.entities_by_id.get(ref_id)
            if not entity:
                view = await gateway.get_entity(ref_id)
                entity = gateway.project_entity(view) if view else None
            if entity:
                results.append({
                    "type": "entity",
                    "id": entity.id,
                    "name": entity.name,
                    "entity_type": entity.entity_type,
                    "description": (entity.description or "")[:500],
                    "aliases": entity.aliases or [],
                    "status": entity.status,
                    "attributes": [],
                })
        elif ref_type == "relationship":
            relationship = next(
                (rel for rel in snapshot.relationships if rel.id == ref_id),
                None,
            )
            if not relationship:
                view = await gateway.get_relationship(ref_id)
                relationship = gateway.project_relationship(view) if view else None
            if relationship:
                src = snapshot.entities_by_id.get(relationship.source_id)
                tgt = snapshot.entities_by_id.get(relationship.target_id)
                results.append({
                    "type": "relationship",
                    "id": relationship.id,
                    "label": relationship.label,
                    "source": {"id": relationship.source_id, "name": src.name if src else "?"},
                    "target": {"id": relationship.target_id, "name": tgt.name if tgt else "?"},
                    "description": (relationship.description or "")[:300],
                    "status": relationship.status,
                })
        elif ref_type == "system":
            try:
                sys_id = int(ref_id) if isinstance(ref_id, str) else ref_id
            except (TypeError, ValueError):
                results.append({
                    "type": "system",
                    "id": ref_id,
                    "error": "invalid_ref",
                    "message": "system id must be an integer",
                })
                continue
            system = next((item for item in snapshot.systems if item.id == sys_id), None)
            if not system:
                system = (
                    db.query(WorldSystem)
                    .filter(WorldSystem.id == sys_id, WorldSystem.novel_id == novel_id)
                    .first()
                )
            if system:
                results.append({
                    "type": "system",
                    "id": system.id,
                    "name": system.name,
                    "display_type": system.display_type,
                    "description": (system.description or "")[:300],
                    "status": system.status,
                })

    return json.dumps({"results": results}, ensure_ascii=False)
