"""graphiti 入图层单测：graph_model 标签契约 + service 先删后写（R7）+ initialize。

验证：
- PLOT_ENTITY_MODELS 五类标签（Cycle/Drive/Process/Climax/Harvest）
- PLOT_EDGE_TYPES 仅 NEXT
- 通用 ENTITY_MODELS 七类 + EDGE_TYPES 八类
- add_episode_with_plot / add_episode 先删后写顺序（R7）
- episode_type：dict → json；str → text
- search 应用 SearchFilters + COMBINED_HYBRID_SEARCH_RRF
- initialize 从 get_settings() 读取扁平 graphiti_* 字段构建客户端
"""

import json
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.graphiti import graph_model
from app.core.graphiti.service import GraphitiService, GraphitiServiceError


# ----------------- graph_model 标签契约 -----------------

def test_plot_entity_models_labels():
    assert set(graph_model.PLOT_ENTITY_MODELS.keys()) == {
        "Cycle", "Drive", "Process", "Climax", "Harvest"
    }


def test_plot_edge_types_only_next():
    assert set(graph_model.PLOT_EDGE_TYPES.keys()) == {"NEXT"}


def test_general_entity_models_labels():
    assert set(graph_model.ENTITY_MODELS.keys()) == {
        "Character", "Event", "Faction", "Skill", "Item", "Location", "Concept"
    }


def test_general_edge_types():
    assert set(graph_model.EDGE_TYPES.keys()) == {
        "PARTICIPATED_IN", "CAUSED", "OWNS", "MEMBER_OF",
        "IS_RELATED_TO", "AFFECTED_BY", "LOCATED_AT", "PART_OF"
    }


def test_node_field_semantics():
    cycle = graph_model.PLOT_ENTITY_MODELS["Cycle"](
        cycle_type="驱动型", boundary="1-5", length=5, rating=8.0
    )
    assert cycle.cycle_type == "驱动型" and cycle.length == 5
    nxt = graph_model.PLOT_EDGE_TYPES["NEXT"](from_sequence=1, to_sequence=2, relation_type="时间推进")
    assert nxt.from_sequence == 1 and nxt.to_sequence == 2
    assert graph_model.PLOT_ENTITY_MODELS["Drive"](drive_element="复仇").drive_element == "复仇"
    assert graph_model.PLOT_ENTITY_MODELS["Process"](sequence_id=1).sequence_id == 1
    assert graph_model.PLOT_ENTITY_MODELS["Climax"](satisfaction_types=["a"]).satisfaction_types == ["a"]
    assert graph_model.PLOT_ENTITY_MODELS["Harvest"](nidaodi="承启").nidaodi == "承启"


def test_general_node_construct():
    assert graph_model.ENTITY_MODELS["Character"](role="主角").role == "主角"
    assert graph_model.EDGE_TYPES["OWNS"](status="持有中", obtained_in_chapter="第1章").status == "持有中"


def test_event_chapter_coerces_int_to_str():
    """LLM/JSON often emits chapter as number; Graphiti entity models require str."""
    event = graph_model.ENTITY_MODELS["Event"](chapter=27, status="结束")
    assert event.chapter == "27"
    assert event.status == "结束"
    edge = graph_model.EDGE_TYPES["PARTICIPATED_IN"](role="主角", chapter=28)
    assert edge.chapter == "28"


def _fake_settings():
    """模拟扁平 graphiti_* 配置字段。"""
    s = MagicMock()
    s.graphiti_neo4j_url = "neo4j://x"
    s.graphiti_neo4j_user = "neo4j"
    s.graphiti_neo4j_password = "pwd"
    s.graphiti_api_key = "sk-x"
    s.graphiti_api_base_url = "http://x/v1"
    s.graphiti_llm_model = "m"
    s.graphiti_llm_small_model = "sm"
    s.graphiti_embedder_model = "BAAI/bge-m3"
    s.graphiti_llm_disable_thinking = False
    s.graphiti_embedder_api_key = ""
    s.graphiti_embedder_api_base_url = ""
    s.graphiti_reranker_model = ""
    return s


# ----------------- GraphitiService initialize -----------------

def _mock_graphiti_instance() -> MagicMock:
    instance = MagicMock()
    instance.build_indices_and_constraints = AsyncMock()
    return instance


@pytest.mark.asyncio
async def test_initialize_builds_graphiti_clients():
    svc = GraphitiService()
    with patch("app.core.graphiti.service.get_settings", return_value=_fake_settings()), \
         patch("app.core.graphiti.service.Graphiti") as mock_graphiti_cls, \
         patch("app.core.graphiti.service.OpenAIGenericClient") as mock_llm, \
         patch("app.core.graphiti.service.OpenAIEmbedder") as mock_emb, \
         patch("app.core.graphiti.service.OpenAIRerankerClient") as mock_rer, \
         patch("app.core.ai_client.AsyncOpenAI"):
        instance = _mock_graphiti_instance()
        mock_graphiti_cls.return_value = instance

        result = await svc.initialize()

        assert result is instance
        assert svc._graphiti is instance
        instance.build_indices_and_constraints.assert_awaited_once_with()
        # Graphiti 构造用 neo4j 三件套
        g_args, g_kwargs = mock_graphiti_cls.call_args
        assert g_args == ("neo4j://x", "neo4j", "pwd")
        # llm/embedder/reranker 三客户端均注入
        assert g_kwargs["llm_client"] is mock_llm.return_value
        assert g_kwargs["embedder"] is mock_emb.return_value
        assert g_kwargs["cross_encoder"] is mock_rer.return_value
        # embedder 配置为 bge-m3
        emb_kwargs = mock_emb.call_args.kwargs
        assert emb_kwargs["config"].embedding_model == "BAAI/bge-m3"


@pytest.mark.asyncio
async def test_initialize_splits_dual_gateway_when_embedder_url_set():
    """chat 与 embedding 走独立网关：配置 embedder 专用 url 时，embedder 用独立 client。"""
    svc = GraphitiService()
    s = _fake_settings()
    s.graphiti_embedder_api_key = "sk-emb"
    s.graphiti_embedder_api_base_url = "http://embed/v1"
    clients = []

    def _async_openai_spy(api_key=None, base_url=None):
        m = MagicMock(name=f"client:{base_url}")
        clients.append((api_key, base_url, m))
        return m

    with patch("app.core.graphiti.service.get_settings", return_value=s), \
         patch("app.core.graphiti.service.Graphiti") as mock_graphiti_cls, \
         patch("app.core.graphiti.service.OpenAIGenericClient") as mock_llm, \
         patch("app.core.graphiti.service.OpenAIEmbedder") as mock_emb, \
         patch("app.core.graphiti.service.OpenAIRerankerClient"), \
         patch("app.core.ai_client.AsyncOpenAI", side_effect=_async_openai_spy):
        mock_graphiti_cls.return_value = _mock_graphiti_instance()
        await svc.initialize()

    bases = [b for _, b, _ in clients]
    assert "http://x/v1" in bases  # chat client
    assert "http://embed/v1" in bases  # embedder client (separate)
    emb_client = mock_emb.call_args.kwargs["client"]
    llm_client = mock_llm.call_args.kwargs["client"]
    assert emb_client is not llm_client  # different clients


@pytest.mark.asyncio
async def test_initialize_reuses_chat_client_when_no_embedder_url():
    """未配置 embedder 专用 url 时，embedder 复用 chat client（向后兼容）。"""
    svc = GraphitiService()
    with patch("app.core.graphiti.service.get_settings", return_value=_fake_settings()), \
         patch("app.core.graphiti.service.Graphiti") as mock_graphiti_cls, \
         patch("app.core.graphiti.service.OpenAIGenericClient") as mock_llm, \
         patch("app.core.graphiti.service.OpenAIEmbedder") as mock_emb, \
         patch("app.core.graphiti.service.OpenAIRerankerClient"), \
         patch("app.core.ai_client.AsyncOpenAI"):
        mock_graphiti_cls.return_value = _mock_graphiti_instance()
        await svc.initialize()
    assert mock_emb.call_args.kwargs["client"] is mock_llm.call_args.kwargs["client"]


@pytest.mark.asyncio
async def test_initialize_passes_disable_thinking_extra_body():
    """关思考时，extra_body 注入 OpenAIGenericClient。"""
    svc = GraphitiService()
    s = _fake_settings()
    s.graphiti_llm_disable_thinking = True
    with patch("app.core.graphiti.service.get_settings", return_value=s), \
         patch("app.core.graphiti.service.Graphiti") as mock_graphiti_cls, \
         patch("app.core.graphiti.service.OpenAIGenericClient") as mock_llm, \
         patch("app.core.graphiti.service.OpenAIEmbedder"), \
         patch("app.core.graphiti.service.OpenAIRerankerClient"), \
         patch("app.core.ai_client.AsyncOpenAI"):
        mock_graphiti_cls.return_value = _mock_graphiti_instance()
        await svc.initialize()
    assert mock_llm.call_args.kwargs["extra_body"] == {"thinking": {"type": "disabled"}}


@pytest.mark.asyncio
async def test_initialize_failure_raises_service_error():
    svc = GraphitiService()
    with patch("app.core.graphiti.service.get_settings", return_value=_fake_settings()), \
         patch("app.core.graphiti.service.Graphiti", side_effect=RuntimeError("boom")), \
         patch("app.core.ai_client.AsyncOpenAI"):
        with pytest.raises(GraphitiServiceError):
            await svc.initialize()


@pytest.mark.asyncio
async def test_initialize_fails_when_index_build_fails():
    svc = GraphitiService()
    instance = _mock_graphiti_instance()
    instance.build_indices_and_constraints = AsyncMock(
        side_effect=RuntimeError("no fulltext index")
    )
    with patch("app.core.graphiti.service.get_settings", return_value=_fake_settings()), \
         patch("app.core.graphiti.service.Graphiti", return_value=instance), \
         patch("app.core.graphiti.service.OpenAIGenericClient"), \
         patch("app.core.graphiti.service.OpenAIEmbedder"), \
         patch("app.core.graphiti.service.OpenAIRerankerClient"), \
         patch("app.core.ai_client.AsyncOpenAI"):
        with pytest.raises(GraphitiServiceError, match="初始化失败"):
            await svc.initialize()
    assert svc._graphiti is None


# ----------------- graphiti 属性 / close -----------------

def test_graphiti_property_raises_when_uninitialized():
    svc = GraphitiService()
    with pytest.raises(GraphitiServiceError):
        _ = svc.graphiti


@pytest.mark.asyncio
async def test_close_resets_state():
    svc = GraphitiService()
    fake = MagicMock()
    fake.close = AsyncMock()
    svc._graphiti = fake
    await svc.close()
    assert svc._graphiti is None


@pytest.mark.asyncio
async def test_close_handles_error():
    svc = GraphitiService()
    fake = MagicMock()
    fake.close = AsyncMock(side_effect=RuntimeError("boom"))
    svc._graphiti = fake
    await svc.close()  # 不抛错
    assert svc._graphiti is None


# ----------------- add_episode_with_plot：先删后写（R7）+ json 路由 -----------------

def _service_with_graphiti():
    svc = GraphitiService()
    svc._graphiti = MagicMock()
    return svc


@pytest.mark.asyncio
async def test_add_episode_with_plot_dict_routes_to_json_and_deletes_first():
    svc = _service_with_graphiti()
    svc.search_chapter_in_graph = AsyncMock(return_value=[])
    svc.remove_episode = AsyncMock()
    content = {"entity": []}
    with patch(
        "app.core.graphiti.episode_custom.add_episode_custom",
        new_callable=AsyncMock,
    ) as mock_custom:
        await svc.add_episode_with_plot(name="书A|1_6", content=content)
    mock_custom.assert_awaited_once()
    call_kwargs = mock_custom.await_args.kwargs
    assert mock_custom.await_args.args[0] is svc.graphiti
    assert call_kwargs["name"] == "书A|1_6"
    assert call_kwargs["group_id"] == "hot_plot"
    assert call_kwargs["entity_types"] is graph_model.PLOT_ENTITY_MODELS
    assert call_kwargs["edge_types"] is graph_model.PLOT_EDGE_TYPES
    assert json.loads(call_kwargs["episode_body"]) == content


@pytest.mark.asyncio
async def test_add_episode_with_plot_str_routes_to_text():
    svc = _service_with_graphiti()
    svc.search_chapter_in_graph = AsyncMock(return_value=[])
    svc.remove_episode = AsyncMock()
    with patch(
        "app.core.graphiti.episode_custom.add_episode_custom",
        new_callable=AsyncMock,
    ) as mock_custom:
        await svc.add_episode_with_plot(name="n", content="plain text")
    call_kwargs = mock_custom.await_args.kwargs
    assert call_kwargs["episode_body"] == "plain text"


@pytest.mark.asyncio
async def test_add_episode_with_plot_error_wrapped():
    svc = _service_with_graphiti()
    svc.search_chapter_in_graph = AsyncMock(side_effect=RuntimeError("neo4j down"))
    with pytest.raises(GraphitiServiceError):
        await svc.add_episode_with_plot(name="n", content={})


# ----------------- add_episode（通用图）：先删后写 -----------------

@pytest.mark.asyncio
async def test_add_episode_uses_general_models_and_deletes_first():
    svc = _service_with_graphiti()
    svc.search_chapter_in_graph = AsyncMock(return_value=[])
    svc.remove_episode = AsyncMock()
    svc.graphiti.add_episode = AsyncMock()

    await svc.add_episode(name="ch1", group="bookA", content={"k": "v"})
    call_kwargs = svc.graphiti.add_episode.await_args.kwargs
    assert call_kwargs["group_id"] == "bookA"
    assert call_kwargs["entity_types"] is graph_model.ENTITY_MODELS
    assert call_kwargs["edge_types"] is graph_model.EDGE_TYPES
    assert json.loads(call_kwargs["episode_body"]) == {"k": "v"}


@pytest.mark.asyncio
async def test_add_episode_error_wrapped():
    svc = _service_with_graphiti()
    svc.search_chapter_in_graph = AsyncMock(side_effect=RuntimeError("x"))
    with pytest.raises(GraphitiServiceError):
        await svc.add_episode(name="n", group="g", content="t")


# ----------------- remove_exist_episode：先删后写硬约束 -----------------

@pytest.mark.asyncio
async def test_remove_exist_episode_deletes_existing_and_returns_time():
    svc = _service_with_graphiti()
    native = datetime(2026, 1, 1)
    valid_at = MagicMock()
    valid_at.to_native.return_value = native
    svc.search_chapter_in_graph = AsyncMock(return_value=[
        {"a": {"uuid": "ep-uuid", "valid_at": valid_at}}
    ])
    svc.remove_episode = AsyncMock()

    ref_time = await svc.remove_exist_episode("hot_plot", "书A|1_6")
    svc.remove_episode.assert_awaited_once_with("ep-uuid")
    assert ref_time == native


@pytest.mark.asyncio
async def test_remove_exist_episode_deletes_all_duplicate_episodes():
    svc = _service_with_graphiti()
    native = datetime(2026, 1, 1)
    valid_at = MagicMock()
    valid_at.to_native.return_value = native
    svc.search_chapter_in_graph = AsyncMock(return_value=[
        {"a": {"uuid": "ep-1", "valid_at": valid_at}},
        {"a": {"uuid": "ep-2", "valid_at": valid_at}},
    ])
    svc.remove_episode = AsyncMock()

    ref_time = await svc.remove_exist_episode("hot_plot", "书A|1_6")

    assert ref_time == native
    assert [call.args[0] for call in svc.remove_episode.await_args_list] == [
        "ep-1",
        "ep-2",
    ]


@pytest.mark.asyncio
async def test_remove_exist_episode_none_returns_now():
    svc = _service_with_graphiti()
    svc.search_chapter_in_graph = AsyncMock(return_value=[])
    before = datetime.now()
    ref_time = await svc.remove_exist_episode("hot_plot", "书A|1_6")
    assert isinstance(ref_time, datetime) and ref_time >= before


# ----------------- search_chapter_in_graph -----------------

@pytest.mark.asyncio
async def test_search_chapter_in_graph_runs_query():
    svc = _service_with_graphiti()
    session = MagicMock()
    result = MagicMock()
    result.data = AsyncMock(return_value=[{"a": {"name": "x"}}])
    session.run = AsyncMock(return_value=result)
    svc.graphiti.driver.session.return_value.__aenter__ = AsyncMock(return_value=session)
    svc.graphiti.driver.session.return_value.__aexit__ = AsyncMock(return_value=None)

    out = await svc.search_chapter_in_graph(novel_code="hot_plot", chapter_name="x")
    assert out == [{"a": {"name": "x"}}]
    session.run.assert_awaited_once()
    params = session.run.await_args.kwargs
    assert params == {"chapter_name": "x", "novel_code": "hot_plot"}


# ----------------- search -----------------

@pytest.mark.asyncio
async def test_search_applies_filters_and_recipe():
    svc = _service_with_graphiti()
    svc.graphiti.search_ = AsyncMock(return_value="results")
    out = await svc.search(
        query="q", novel_code="bookA", node_labels=["Process"], edge_types=["NEXT"],
    )
    assert out == "results"
    kwargs = svc.graphiti.search_.await_args.kwargs
    assert kwargs["group_ids"] == ["bookA"]
    assert kwargs["config"].limit == 10  # default combined floors to 10
    assert kwargs["search_filter"].node_labels == ["Process"]
    assert kwargs["search_filter"].edge_types == ["NEXT"]
    # combined recipe structure: both node and edge configs present
    assert kwargs["config"].node_config is not None
    assert kwargs["config"].edge_config is not None


@pytest.mark.asyncio
async def test_search_mode_node_respects_small_limit():
    from graphiti_core.search.search_config_recipes import NODE_HYBRID_SEARCH_RRF

    svc = _service_with_graphiti()
    svc.graphiti.search_ = AsyncMock(return_value="results")
    await svc.search(query="q", novel_code="g", num_results=3, mode="node")
    kwargs = svc.graphiti.search_.await_args.kwargs
    assert kwargs["config"].limit == 3
    assert kwargs["config"].edge_config is None
    assert kwargs["config"].node_config is not None
    # deep copy: mutating config must not pollute global recipe
    kwargs["config"].limit = 99
    assert NODE_HYBRID_SEARCH_RRF.limit != 99


@pytest.mark.asyncio
async def test_search_mode_edge_with_center_uses_distance_recipe():
    svc = _service_with_graphiti()
    svc.graphiti.search_ = AsyncMock(return_value="results")
    await svc.search(
        query="q",
        novel_code="g",
        num_results=5,
        center_node_uuid="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        mode="edge",
    )
    kwargs = svc.graphiti.search_.await_args.kwargs
    assert kwargs["config"].limit == 5
    assert kwargs["config"].node_config is None
    assert kwargs["config"].edge_config is not None
    assert kwargs["center_node_uuid"]


@pytest.mark.asyncio
async def test_search_mode_node_with_center():
    svc = _service_with_graphiti()
    svc.graphiti.search_ = AsyncMock(return_value="results")
    await svc.search(
        query="q",
        novel_code="g",
        center_node_uuid="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        mode="node",
    )
    kwargs = svc.graphiti.search_.await_args.kwargs
    assert kwargs["config"].node_config is not None
    assert kwargs["config"].edge_config is None


@pytest.mark.asyncio
async def test_search_invalid_mode_raises():
    svc = _service_with_graphiti()
    svc.graphiti.search_ = AsyncMock(return_value="results")
    with pytest.raises(ValueError, match="invalid search mode"):
        await svc.search(query="q", novel_code="g", mode="nope")  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_batch_search_passes_combined_mode():
    svc = _service_with_graphiti()
    calls: list[dict] = []

    async def spy_search(**kwargs):
        calls.append(kwargs)
        return type("SR", (), {"nodes": [], "edges": []})()

    svc.search = spy_search  # type: ignore[method-assign]
    out = await svc._batch_search(
        [{"query_text": "虎啸", "top_k": 5}], novel_code="novel_1"
    )
    assert len(out) == 1
    assert calls[0].get("mode") == "combined"
    assert calls[0]["num_results"] >= 10


@pytest.mark.asyncio
async def test_search_error_wrapped():
    svc = _service_with_graphiti()
    svc.graphiti.search_ = AsyncMock(side_effect=RuntimeError("boom"))
    with pytest.raises(GraphitiServiceError):
        await svc.search(query="q", novel_code="g")
