"""Dimension B: IO orchestration tests for triplet_write (mocked Neo4j/Graphiti)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.core.graphiti.service import GraphitiServiceError
from app.core.graphiti.triplet_ingest import ExtractedEntitySpec
from app.core.graphiti.triplet_write import (
    _ATTACH_PROVENANCE_QUERY,
    _DELETE_EDGE_QUERY,
    _LOOKUP_QUERY,
    _SET_EDGE_EPISODES_QUERY,
    _attach_triplet_provenance,
    _remove_triplet_episode,
    _select_candidate,
    add_extracted_triplets,
    lookup_existing_entity_uuids,
    remove_exist_triplet_episode,
)


# ---------------------------------------------------------------------------
# Fake Neo4j session helpers
# ---------------------------------------------------------------------------


class FakeRecord(dict):
    def get(self, key, default=None):
        return super().get(key, default)


class FakeResult:
    def __init__(self, records: list[dict] | None = None):
        self._records = [FakeRecord(r) for r in (records or [])]

    def __aiter__(self):
        async def _gen():
            for r in self._records:
                yield r

        return _gen()


class FakeSession:
    """Records every session.run call; returns scripted results in order."""

    def __init__(self, scripted: list[list[dict]] | None = None):
        self.calls: list[tuple[str, dict]] = []
        self._scripted = list(scripted or [])
        self._idx = 0

    async def run(self, query: str, **params):
        self.calls.append((query, params))
        if self._idx < len(self._scripted):
            records = self._scripted[self._idx]
            self._idx += 1
            return FakeResult(records)
        return FakeResult([])


def _driver_with_session(session: FakeSession) -> MagicMock:
    driver = MagicMock()
    driver._database = "neo4j"
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=session)
    cm.__aexit__ = AsyncMock(return_value=None)
    driver.session.return_value = cm
    return driver


def _graphiti(session: FakeSession | None = None, *, max_coroutines=2) -> MagicMock:
    g = MagicMock()
    g.max_coroutines = max_coroutines
    g.embedder = MagicMock()
    g.driver = _driver_with_session(session or FakeSession())
    g.add_triplet = AsyncMock()
    return g


def _entity(local_id: int, name: str, entity_type: str = "Character") -> ExtractedEntitySpec:
    return ExtractedEntitySpec(
        local_id=local_id,
        entity_type=entity_type,
        name=name,
        summary="",
        attributes={},
    )


def _payload_two_rels() -> dict:
    return {
        "entity": [
            {"id": 1, "type": "Character", "content": {"name": "云澈"}},
            {"id": 2, "type": "Event", "content": {"name": "事件甲"}},
            {"id": 3, "type": "Location", "content": {"name": "地点乙"}},
        ],
        "relation": [
            {
                "type": "PARTICIPATED_IN",
                "from": 1,
                "to": 2,
                "content": {"fact": "r0"},
            },
            {
                "type": "LOCATED_AT",
                "from": 1,
                "to": 3,
                "content": {"fact": "r1"},
            },
        ],
    }


def _edge(uuid: str, src: str, tgt: str, name: str = "PARTICIPATED_IN"):
    return SimpleNamespace(
        uuid=uuid,
        source_node_uuid=src,
        target_node_uuid=tgt,
        name=name,
    )


# ---------------------------------------------------------------------------
# _select_candidate / lookup
# ---------------------------------------------------------------------------


def test_select_candidate_single_hit():
    assert (
        _select_candidate(
            name="云澈",
            entity_type="Character",
            candidates=[{"uuid": "u1", "labels": ["Entity", "Character"]}],
        )
        == "u1"
    )


def test_select_candidate_unique_type_among_many():
    cands = [
        {"uuid": "u-loc", "labels": ["Entity", "Location"]},
        {"uuid": "u-char", "labels": ["Entity", "Character"]},
        {"uuid": "u-event", "labels": ["Entity", "Event"]},
    ]
    assert (
        _select_candidate(name="X", entity_type="Character", candidates=cands)
        == "u-char"
    )


def test_select_candidate_same_type_multi_fail_open():
    cands = [
        {"uuid": "u1", "labels": ["Entity", "Character"]},
        {"uuid": "u2", "labels": ["Entity", "Character"]},
    ]
    assert (
        _select_candidate(name="X", entity_type="Character", candidates=cands) is None
    )


def test_select_candidate_empty():
    assert _select_candidate(name="X", entity_type="Character", candidates=[]) is None


@pytest.mark.asyncio
async def test_lookup_exact_name_single_hit_binds_uuid():
    session = FakeSession(
        [
            [
                {
                    "name": "云澈",
                    "entity_type": "Character",
                    "uuid": "bound-uuid",
                    "labels": ["Entity", "Character"],
                    "created_at": None,
                }
            ]
        ]
    )
    g = _graphiti(session)
    out = await lookup_existing_entity_uuids(
        g, "bookA", [_entity(1, "云澈", "Character")]
    )
    assert out == {1: "bound-uuid"}
    query, params = session.calls[0]
    assert "fulltext" not in query.lower()
    assert "search" not in query.lower() or "UNWIND" in query
    assert "n.name = row.name" in query
    assert params["group_id"] == "bookA"
    assert params["rows"] == [{"name": "云澈", "entity_type": "Character"}]


@pytest.mark.asyncio
async def test_lookup_multi_candidate_unique_type_and_fail_open():
    session = FakeSession(
        [
            [
                {
                    "name": "同名",
                    "entity_type": "Character",
                    "uuid": "u-char",
                    "labels": ["Entity", "Character"],
                    "created_at": None,
                },
                {
                    "name": "同名",
                    "entity_type": "Character",
                    "uuid": "u-loc",
                    "labels": ["Entity", "Location"],
                    "created_at": None,
                },
                {
                    "name": "双角",
                    "entity_type": "Character",
                    "uuid": "d1",
                    "labels": ["Entity", "Character"],
                    "created_at": None,
                },
                {
                    "name": "双角",
                    "entity_type": "Character",
                    "uuid": "d2",
                    "labels": ["Entity", "Character"],
                    "created_at": None,
                },
            ]
        ]
    )
    g = _graphiti(session)
    out = await lookup_existing_entity_uuids(
        g,
        "g",
        [
            _entity(1, "同名", "Character"),
            _entity(2, "双角", "Character"),
        ],
    )
    assert out == {1: "u-char"}
    assert 2 not in out


@pytest.mark.asyncio
async def test_lookup_dedups_rows_same_name_type():
    session = FakeSession([[]])
    g = _graphiti(session)
    await lookup_existing_entity_uuids(
        g,
        "g",
        [
            _entity(1, "云澈", "Character"),
            _entity(2, "云澈", "Character"),
            _entity(3, "事件", "Event"),
        ],
    )
    _, params = session.calls[0]
    rows = params["rows"]
    assert len(rows) == 2
    assert {"name": "云澈", "entity_type": "Character"} in rows
    assert {"name": "事件", "entity_type": "Event"} in rows


@pytest.mark.asyncio
async def test_lookup_query_has_no_fulltext():
    session = FakeSession([[]])
    g = _graphiti(session)
    await lookup_existing_entity_uuids(g, "g", [_entity(1, "A")])
    query, _ = session.calls[0]
    assert query.strip() == _LOOKUP_QUERY.strip()
    assert "fulltext" not in query.lower()
    assert "db.index" not in query.lower()


# ---------------------------------------------------------------------------
# add_extracted_triplets orchestration
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_invalid_payload_skips_delete_shell_and_add_triplet():
    g = _graphiti()
    remove = AsyncMock()
    shell = AsyncMock()
    with (
        patch(
            "app.core.graphiti.triplet_write.remove_exist_triplet_episode",
            remove,
        ),
        patch(
            "app.core.graphiti.triplet_write._create_triplet_episode_shell",
            shell,
        ),
    ):
        with pytest.raises(GraphitiServiceError, match="invalid triplet payload"):
            await add_extracted_triplets(
                g,
                name="ch1",
                group="bookA",
                payload={"entity": [{"id": "bad"}], "relation": []},
            )
    remove.assert_not_awaited()
    shell.assert_not_awaited()
    g.add_triplet.assert_not_awaited()


@pytest.mark.asyncio
async def test_zero_relation_calls_remove_not_shell_or_add():
    g = _graphiti()
    ref = datetime(2026, 3, 1, tzinfo=timezone.utc)
    remove = AsyncMock(return_value=ref)
    shell = AsyncMock()
    with (
        patch(
            "app.core.graphiti.triplet_write.remove_exist_triplet_episode",
            remove,
        ),
        patch(
            "app.core.graphiti.triplet_write._create_triplet_episode_shell",
            shell,
        ),
    ):
        result = await add_extracted_triplets(
            g,
            name="ch1",
            group="bookA",
            payload={
                "entity": [
                    {"id": 1, "type": "Character", "content": {"name": "孤立"}}
                ],
                "relation": [],
            },
        )
    remove.assert_awaited_once_with(g, "bookA", "ch1")
    shell.assert_not_awaited()
    g.add_triplet.assert_not_awaited()
    assert result.relation_count == 0
    assert result.episode_uuid is None
    assert result.reference_time == ref
    assert result.writes == ()


@pytest.mark.asyncio
async def test_add_triplet_active_peak_respects_max_coroutines():
    g = _graphiti(max_coroutines=2)
    active = 0
    peak = 0
    lock = asyncio.Lock()

    async def slow_add(src, edge, tgt):
        nonlocal active, peak
        async with lock:
            active += 1
            peak = max(peak, active)
        await asyncio.sleep(0.05)
        async with lock:
            active -= 1
        return SimpleNamespace(
            edges=[
                _edge(
                    str(uuid4()),
                    str(src.uuid),
                    str(tgt.uuid),
                    edge.name,
                )
            ]
        )

    g.add_triplet = AsyncMock(side_effect=slow_add)
    shell = SimpleNamespace(
        uuid="ep-1",
        group_id="bookA",
        entity_edges=[],
    )
    attach = AsyncMock()
    lookup = AsyncMock(return_value={})
    prewarm = AsyncMock()

    payload = {
        "entity": [
            {"id": i, "type": "Character", "content": {"name": f"C{i}"}}
            for i in range(1, 5)
        ]
        + [{"id": 10, "type": "Event", "content": {"name": "E"}}],
        "relation": [
            {
                "type": "PARTICIPATED_IN",
                "from": i,
                "to": 10,
                "content": {"fact": f"r{i}"},
            }
            for i in range(1, 5)
        ],
    }

    with (
        patch(
            "app.core.graphiti.triplet_write.remove_exist_triplet_episode",
            AsyncMock(return_value=datetime.now(timezone.utc)),
        ),
        patch(
            "app.core.graphiti.triplet_write._create_triplet_episode_shell",
            AsyncMock(return_value=shell),
        ),
        patch(
            "app.core.graphiti.triplet_write.lookup_existing_entity_uuids",
            lookup,
        ),
        patch(
            "app.core.graphiti.triplet_write._prewarm_entity_embeddings",
            prewarm,
        ),
        patch(
            "app.core.graphiti.triplet_write._attach_triplet_provenance",
            attach,
        ),
    ):
        result = await add_extracted_triplets(
            g, name="ch1", group="bookA", payload=payload
        )

    assert result.relation_count == 4
    assert peak <= 2
    assert peak >= 1
    assert attach.await_count == 4


@pytest.mark.asyncio
async def test_max_coroutines_none_passed_to_semaphore_gather():
    g = _graphiti(max_coroutines=None)
    shell = SimpleNamespace(uuid="ep-1", group_id="g", entity_edges=[])
    seen: dict = {}

    async def fake_gather(*aws, max_coroutines=...):
        seen["max_coroutines"] = max_coroutines
        results = []
        for aw in aws:
            results.append(await aw)
        return results

    async def ok_add(src, edge, tgt):
        return SimpleNamespace(
            edges=[_edge("e1", str(src.uuid), str(tgt.uuid), edge.name)]
        )

    g.add_triplet = AsyncMock(side_effect=ok_add)

    with (
        patch(
            "app.core.graphiti.triplet_write.remove_exist_triplet_episode",
            AsyncMock(return_value=datetime.now(timezone.utc)),
        ),
        patch(
            "app.core.graphiti.triplet_write._create_triplet_episode_shell",
            AsyncMock(return_value=shell),
        ),
        patch(
            "app.core.graphiti.triplet_write.lookup_existing_entity_uuids",
            AsyncMock(return_value={}),
        ),
        patch(
            "app.core.graphiti.triplet_write._prewarm_entity_embeddings",
            AsyncMock(),
        ),
        patch(
            "app.core.graphiti.triplet_write._attach_triplet_provenance",
            AsyncMock(),
        ),
        patch(
            "app.core.graphiti.triplet_write.semaphore_gather",
            fake_gather,
        ),
    ):
        await add_extracted_triplets(
            g,
            name="ch1",
            group="g",
            payload={
                "entity": [
                    {"id": 1, "type": "Character", "content": {"name": "A"}},
                    {"id": 2, "type": "Event", "content": {"name": "B"}},
                ],
                "relation": [
                    {
                        "type": "PARTICIPATED_IN",
                        "from": 1,
                        "to": 2,
                        "content": {},
                    }
                ],
            },
        )
    assert seen["max_coroutines"] is None


@pytest.mark.asyncio
async def test_provenance_uses_resolved_primary_edge_only():
    g = _graphiti()
    shell = SimpleNamespace(uuid="ep-shell", group_id="bookA", entity_edges=[])
    primary = _edge("primary-e", "src-resolved", "tgt-resolved")
    secondary = _edge("secondary-e", "src-resolved", "tgt-other")
    g.add_triplet = AsyncMock(
        return_value=SimpleNamespace(edges=[primary, secondary])
    )
    attach_calls: list = []

    async def capture_attach(graphiti, sh, edge):
        attach_calls.append((sh.uuid, edge.uuid, edge.source_node_uuid, edge.target_node_uuid))
        if edge.uuid not in (sh.entity_edges or []):
            sh.entity_edges = list(sh.entity_edges or []) + [edge.uuid]

    with (
        patch(
            "app.core.graphiti.triplet_write.remove_exist_triplet_episode",
            AsyncMock(return_value=datetime.now(timezone.utc)),
        ),
        patch(
            "app.core.graphiti.triplet_write._create_triplet_episode_shell",
            AsyncMock(return_value=shell),
        ),
        patch(
            "app.core.graphiti.triplet_write.lookup_existing_entity_uuids",
            AsyncMock(return_value={1: "src-resolved", 2: "tgt-resolved"}),
        ),
        patch(
            "app.core.graphiti.triplet_write._prewarm_entity_embeddings",
            AsyncMock(),
        ),
        patch(
            "app.core.graphiti.triplet_write._attach_triplet_provenance",
            capture_attach,
        ),
    ):
        result = await add_extracted_triplets(
            g,
            name="ch1",
            group="bookA",
            payload={
                "entity": [
                    {"id": 1, "type": "Character", "content": {"name": "A"}},
                    {"id": 2, "type": "Event", "content": {"name": "B"}},
                ],
                "relation": [
                    {
                        "type": "PARTICIPATED_IN",
                        "from": 1,
                        "to": 2,
                        "content": {"fact": "f"},
                    }
                ],
            },
        )

    assert len(attach_calls) == 1
    assert attach_calls[0] == (
        "ep-shell",
        "primary-e",
        "src-resolved",
        "tgt-resolved",
    )
    assert result.writes[0].edge_uuid == "primary-e"
    assert result.writes[0].source_uuid == "src-resolved"
    assert result.writes[0].target_uuid == "tgt-resolved"
    assert "secondary-e" not in (shell.entity_edges or [])


@pytest.mark.asyncio
async def test_attach_provenance_query_params_use_primary_endpoints():
    session = FakeSession([[]])
    g = _graphiti(session)
    shell = SimpleNamespace(uuid="ep-1", group_id="g1", entity_edges=[])
    primary = _edge("e-uuid", "s-uuid", "t-uuid")
    await _attach_triplet_provenance(g, shell, primary)
    assert len(session.calls) == 1
    query, params = session.calls[0]
    assert query.strip() == _ATTACH_PROVENANCE_QUERY.strip()
    assert params["episode_uuid"] == "ep-1"
    assert params["edge_uuid"] == "e-uuid"
    assert params["source_uuid"] == "s-uuid"
    assert params["target_uuid"] == "t-uuid"
    assert params["group_id"] == "g1"
    assert "e-uuid" in shell.entity_edges


def _simulate_attach_episodes_filter(
    existing_episodes: list[str | None],
    shell_uuid: str,
    real_episode_uuids: set[str],
) -> list[str]:
    """Mirror _ATTACH_PROVENANCE_QUERY episode scrub + shell append semantics."""
    cand_eps = [x for x in existing_episodes if x is not None]
    real_eps: list[str] = []
    seen: set[str] = set()
    for cand in cand_eps if cand_eps else [None]:
        if cand is None:
            continue
        if cand in real_episode_uuids and cand not in seen:
            seen.add(cand)
            real_eps.append(cand)
    if shell_uuid in real_eps:
        return real_eps
    return real_eps + [shell_uuid]


def test_attach_episodes_filter_drops_phantom_keeps_real_and_shell():
    """Phantom UUID (temp EpisodicNode from add_triplet) is scrubbed; real + shell kept."""
    shell = "ep-shell"
    real = "ep-real-ch1"
    phantom = "ep-temp-from-add-triplet"
    new_eps = _simulate_attach_episodes_filter(
        [phantom, real, None],
        shell,
        real_episode_uuids={real, shell},
    )
    assert phantom not in new_eps
    assert real in new_eps
    assert shell in new_eps
    assert new_eps == [real, shell]


def test_attach_episodes_filter_idempotent_when_shell_already_present():
    shell = "ep-shell"
    real = "ep-real"
    new_eps = _simulate_attach_episodes_filter(
        [real, shell],
        shell,
        real_episode_uuids={real, shell},
    )
    assert new_eps == [real, shell]
    assert new_eps.count(shell) == 1


def test_attach_episodes_filter_empty_episodes_yields_only_shell():
    shell = "ep-shell"
    new_eps = _simulate_attach_episodes_filter(
        [],
        shell,
        real_episode_uuids={shell},
    )
    assert new_eps == [shell]


def test_attach_episodes_filter_all_phantoms_yields_only_shell():
    shell = "ep-shell"
    new_eps = _simulate_attach_episodes_filter(
        ["phantom-a", "phantom-b"],
        shell,
        real_episode_uuids={shell},
    )
    assert new_eps == [shell]


def test_attach_provenance_query_scrubs_phantoms_via_optional_match():
    """Query must OPTIONAL MATCH real Episodic and rebuild episodes (not raw append)."""
    q = _ATTACH_PROVENANCE_QUERY
    assert "OPTIONAL MATCH (real_ep:Episodic {uuid: cand})" in q
    assert "collect(DISTINCT real_ep.uuid)" in q
    assert "SET re.episodes = new_eps" in q
    # Must not do naive coalesce append without scrubbing
    assert "coalesce(re.episodes, []) + $episode_uuid" not in q


@pytest.mark.asyncio
async def test_attach_provenance_still_passes_shell_uuid_for_idempotent_merge():
    session = FakeSession([[]])
    g = _graphiti(session)
    shell = SimpleNamespace(uuid="ep-shell", group_id="g1", entity_edges=["e-uuid"])
    primary = _edge("e-uuid", "s-uuid", "t-uuid")
    await _attach_triplet_provenance(g, shell, primary)
    _, params = session.calls[0]
    assert params["episode_uuid"] == "ep-shell"
    # entity_edges already has edge → in-memory list not duplicated
    assert shell.entity_edges == ["e-uuid"]


@pytest.mark.asyncio
async def test_partial_failure_attaches_success_and_reports_index():
    g = _graphiti(max_coroutines=4)
    shell = SimpleNamespace(uuid="ep-1", group_id="bookA", entity_edges=[])
    attached: list[str] = []

    async def add_side(src, edge, tgt):
        if edge.fact == "r1":
            raise RuntimeError("boom-r1")
        return SimpleNamespace(
            edges=[_edge(f"e-{edge.fact}", str(src.uuid), str(tgt.uuid), edge.name)]
        )

    async def capture_attach(graphiti, sh, edge):
        attached.append(str(edge.uuid))
        sh.entity_edges = list(sh.entity_edges or []) + [str(edge.uuid)]

    g.add_triplet = AsyncMock(side_effect=add_side)

    with (
        patch(
            "app.core.graphiti.triplet_write.remove_exist_triplet_episode",
            AsyncMock(return_value=datetime.now(timezone.utc)),
        ),
        patch(
            "app.core.graphiti.triplet_write._create_triplet_episode_shell",
            AsyncMock(return_value=shell),
        ),
        patch(
            "app.core.graphiti.triplet_write.lookup_existing_entity_uuids",
            AsyncMock(return_value={}),
        ),
        patch(
            "app.core.graphiti.triplet_write._prewarm_entity_embeddings",
            AsyncMock(),
        ),
        patch(
            "app.core.graphiti.triplet_write._attach_triplet_provenance",
            capture_attach,
        ),
    ):
        with pytest.raises(GraphitiServiceError, match="relation_index=1") as ei:
            await add_extracted_triplets(
                g, name="ch1", group="bookA", payload=_payload_two_rels()
            )

    assert "e-r0" in attached
    assert "partial failure" in str(ei.value)
    assert "succeeded=1" in str(ei.value)
    assert "failed=1" in str(ei.value)


# ---------------------------------------------------------------------------
# safe delete / remove_exist
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_remove_triplet_episode_keeps_shared_deletes_exclusive():
    """Shared edge (other episodes remain) → SET; exclusive → DELETE."""
    session = FakeSession(
        [
            # load episode
            [
                {
                    "entity_edges": ["shared-e", "exclusive-e"],
                    "mentioned_uuids": ["ent-1", "ent-2"],
                }
            ],
            # read shared edge episodes
            [{"episodes": ["ep-this", "ep-other"]}],
            # SET remaining (no result)
            [],
            # read exclusive edge episodes
            [{"episodes": ["ep-this"]}],
            # DELETE exclusive
            [],
            # DETACH DELETE episode
            [],
            # orphan entities
            [],
        ]
    )
    g = _graphiti(session)
    await _remove_triplet_episode(g, "ep-this", group_id="bookA")

    queries = [q for q, _ in session.calls]
    params_list = [p for _, p in session.calls]

    set_calls = [
        (q, p)
        for q, p in session.calls
        if q.strip() == _SET_EDGE_EPISODES_QUERY.strip()
    ]
    del_calls = [
        (q, p)
        for q, p in session.calls
        if q.strip() == _DELETE_EDGE_QUERY.strip()
    ]
    assert len(set_calls) == 1
    assert set_calls[0][1]["edge_uuid"] == "shared-e"
    assert set_calls[0][1]["remaining"] == ["ep-other"]
    assert len(del_calls) == 1
    assert del_calls[0][1]["edge_uuid"] == "exclusive-e"
    assert any("DETACH DELETE" in q for q in queries)
    assert any("entity_uuids" in p for p in params_list)


@pytest.mark.asyncio
async def test_remove_exist_empty_returns_aware_now():
    session = FakeSession([[]])  # no episodes
    g = _graphiti(session)
    before = datetime.now(timezone.utc)
    ref = await remove_exist_triplet_episode(g, "bookA", "ch-missing")
    assert ref.tzinfo is not None
    assert ref >= before


@pytest.mark.asyncio
async def test_remove_exist_preserves_valid_at():
    fixed = datetime(2025, 6, 15, 12, 0, tzinfo=timezone.utc)
    session = FakeSession(
        [
            # find episodes
            [{"uuid": "ep-old", "valid_at": fixed}],
        ]
    )
    g = _graphiti(session)
    remove_ep = AsyncMock()
    with patch(
        "app.core.graphiti.triplet_write._remove_triplet_episode",
        remove_ep,
    ):
        ref = await remove_exist_triplet_episode(g, "bookA", "ch1")
    assert ref == fixed
    remove_ep.assert_awaited_once_with(g, "ep-old", group_id="bookA")


@pytest.mark.asyncio
async def test_remove_exist_valid_at_via_to_native():
    native = datetime(2024, 1, 2, 3, 4, 5)
    neo_time = MagicMock()
    neo_time.to_native.return_value = native
    session = FakeSession(
        [[{"uuid": "ep-1", "valid_at": neo_time}]]
    )
    g = _graphiti(session)
    with patch(
        "app.core.graphiti.triplet_write._remove_triplet_episode",
        AsyncMock(),
    ):
        ref = await remove_exist_triplet_episode(g, "g", "n")
    assert ref == native.replace(tzinfo=timezone.utc)
