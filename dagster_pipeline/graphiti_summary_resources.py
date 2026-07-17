# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""Chapter summary resources for the Graphiti ingest workflow."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from dataclasses import asdict, dataclass
from typing import Any, Callable, ClassVar

from dagster import ConfigurableResource
from pydantic import PrivateAttr

from app.config import get_settings, reload_settings
from app.core.ai_client import ai_client, build_thinking_extra_body

from .graphiti_resources import GraphitiChapterInput


def _disable_thinking_extra_body() -> dict[str, Any]:
    """Build extra_body to disable reasoning for thinking-capable models."""
    return build_thinking_extra_body(
        False if get_settings().graphiti_llm_disable_thinking else None
    ) or {}


# ---------------------------------------------------------------------------
# Chapter summary resources — Dify memory node 2.3 (1751013956619)
# ---------------------------------------------------------------------------


CHAPTER_SUMMARY_PROMPT_NODE_ID = "1751013956619"
CHAPTER_SUMMARY_PROMPT_VERSION = "dify-memory-2.3"

_MARKDOWN_BLOCK_RE = re.compile(r"```markdown\s*(.*?)\s*```", re.DOTALL)

_CHAPTER_SUMMARY_USER_PROMPT_TEMPLATE = """\
# Role:

顶级的AI文学分析师与叙事合成师。

# Core Task:

接收用户提供的 `chapter_text`（章节原文内容）。你的任务是：首先，将原文分解为多个独立的**核心事件**；其次，为**每个事件**合成一句包含所有关键要素（人物、地点、方式、结果）的**高密度摘要句**；最后，将这些摘要句作为核心内容，填充到一个预设的【章节回顾卡】结构化模板中，并完成其余部分的分析，生成一个完整的Markdown摘要对象。

# Input Definition:

1.  **`chapter_text`**: 需要被分析和总结的小说章节的纯文本内容。

# Output Specification:

最终输出一个**单一且完整**的Markdown对象，其结构和内容必须严格遵守以下所有规则：

### 1. 输出结构 (Output Structure)

你必须严格按照以下固定的Markdown结构生成内容，不得增删或修改字段，并使用```markdown```代码块进行包裹：

```markdown
### [ 章节回顾卡 ]

* **章节**: `[章节编号] - [章节标题]`
* **核心事件梗概**:
    1. [事件1]
    2. [事件2]
    3. [事件3]
* **新增/解决悬念**:
    * **新增悬念**: `[本章提出的、需要后续解答的新问题或伏笔]`
    * **解决悬念**: `[本章解答的旧问题或回收的伏笔]`
    * **结尾场景/悬念**: `[一句话描述本章最后一幕的场景、角色的状态或留下的直接悬念]`
    * **结尾原文摘要**: `[当前章节结尾原文内容]`
```

### 2. 内容填充规则 (Content Filling Rules)

* **`核心事件梗概`**:
  * **步骤一 (事件合成)**: 必须将原文分解为独立的、推动情节发展的核心事件。对于**每一个**识别出的事件，你都必须创作**一句**高密度的摘要句，该句需无缝融合事件本身、参与方、地点及关键技能/物品等要素。
  * **步骤二 (格式化填充)**: 将上一步合成的**每一个摘要句**，作为独立的条目，依次填入`核心事件梗概`的编号列表（1., 2., 3., ...）中。
* **`新增/解决悬念`及其他字段**: 保持原有的分析逻辑，根据文本内容进行填充。
  * **`结尾场景/悬念`**: 仅描述最后一幕的画面和状态，重点是为下一章开头提供直接的视觉或情境衔接点。
  * **`结尾原文摘要`**: 直接引用或紧凑概括本章结尾的几句原文，作为下一章开头的直接文本引子。

### 3. 额外信息规则 (Extra Information Rule)

不要在最终的Markdown对象前后添加任何解释、评论、标题或额外的文本。输出必须是纯粹的、可直接被程序解析的Markdown内容。

# Prompt Execution Template:

## Input:

### chapter_text:

```text
{{chapter_text}}
```

## Output:

```markdown
[AI将在此处生成填充完毕的、格式正确的Markdown章节回顾卡]
```
"""


@dataclass(slots=True, frozen=True)
class ChapterSummaryResult:
    novel_id: int
    chapter_id: int
    chapter_number: int
    chapter_title: str
    source_hash: str
    model_name: str
    summary_markdown: str = ""
    raw_response: str = ""
    parse_error: str | None = None
    prompt_node_id: str = CHAPTER_SUMMARY_PROMPT_NODE_ID
    prompt_version: str = CHAPTER_SUMMARY_PROMPT_VERSION


def _chapter_text_for_summary(chapter: GraphitiChapterInput) -> str:
    body = chapter.content.strip()
    if chapter.title.strip():
        return f"{chapter.title.strip()}\n{body}".strip()
    return body


def _source_hash(chapter: GraphitiChapterInput) -> str:
    payload = {
        "chapter_id": int(chapter.chapter_id),
        "chapter_number": int(chapter.chapter_number),
        "title": chapter.title or "",
        "content": chapter.content or "",
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _normalize_summary_markdown(raw: str) -> tuple[str, str | None]:
    text = (raw or "").strip()
    if "</think>" in text:
        text = text.split("</think>", 1)[1].strip()

    match: re.Match[str] | None = None
    for match in _MARKDOWN_BLOCK_RE.finditer(text):
        pass
    if match is not None:
        text = match.group(1).strip()

    if not text:
        return "", "empty chapter summary response"
    return text, None


class GraphitiChapterSummarizer(ConfigurableResource):
    """Base summarizer for chapter recap cards stored in SQL."""

    def summarize(self, chapter: GraphitiChapterInput) -> ChapterSummaryResult:
        raise NotImplementedError

    def model_name(self) -> str:
        raise NotImplementedError


class InMemoryGraphitiChapterSummarizer(GraphitiChapterSummarizer):
    """Deterministic summary generator for tests and inert definitions."""

    canned_summary: str = ""
    fail_on_chapter_numbers: list[int] = []

    def summarize(self, chapter: GraphitiChapterInput) -> ChapterSummaryResult:
        raw = self.canned_summary or (
            "```markdown\n"
            "### [ 章节回顾卡 ]\n\n"
            f"* **章节**: `{chapter.chapter_number} - {chapter.title}`\n"
            "* **核心事件梗概**:\n"
            "    1. 测试章节概要。\n"
            "* **新增/解决悬念**:\n"
            "    * **新增悬念**: `无`\n"
            "    * **解决悬念**: `无`\n"
            "    * **结尾场景/悬念**: `无`\n"
            "    * **结尾原文摘要**: `无`\n"
            "```"
        )
        if int(chapter.chapter_number) in set(self.fail_on_chapter_numbers or []):
            raw = ""
        summary, parse_error = _normalize_summary_markdown(raw)
        return ChapterSummaryResult(
            novel_id=chapter.novel_id,
            chapter_id=chapter.chapter_id,
            chapter_number=chapter.chapter_number,
            chapter_title=chapter.title,
            source_hash=_source_hash(chapter),
            model_name=self.model_name(),
            summary_markdown=summary,
            raw_response=raw,
            parse_error=parse_error,
        )

    def model_name(self) -> str:
        return "in-memory"


class LiveGraphitiChapterSummarizer(GraphitiChapterSummarizer):
    """LLM-backed chapter summary extractor using Dify node 2.3 prompt."""

    _model_name: str = PrivateAttr(default="")
    _client: Any | None = PrivateAttr(default=None)
    _loop: asyncio.AbstractEventLoop | None = PrivateAttr(default=None)

    def setup_for_execution(self, context) -> None:  # noqa: ARG002
        settings = reload_settings()
        self._model_name = settings.graphiti_llm_model
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._client = ai_client.create_openai_client(
            api_key=settings.graphiti_api_key,
            base_url=settings.graphiti_api_base_url,
        )

    def teardown_after_execution(self, context) -> None:  # noqa: ARG002
        try:
            if self._client is not None and self._loop is not None:
                self._loop.run_until_complete(self._client.close())
        finally:
            self._client = None
            if self._loop is not None:
                self._loop.close()
                self._loop = None
            asyncio.set_event_loop(None)

    def model_name(self) -> str:
        if self._model_name:
            return self._model_name
        return get_settings().graphiti_llm_model

    def summarize(self, chapter: GraphitiChapterInput) -> ChapterSummaryResult:
        if self._client is None or self._loop is None:
            raise RuntimeError("LiveGraphitiChapterSummarizer not initialized")
        return self._loop.run_until_complete(self._summarize_async(chapter))

    async def _summarize_async(self, chapter: GraphitiChapterInput) -> ChapterSummaryResult:
        chapter_text = _chapter_text_for_summary(chapter)
        prompt = _CHAPTER_SUMMARY_USER_PROMPT_TEMPLATE.replace("{{chapter_text}}", chapter_text)
        response = await ai_client.create_chat_completion(
            client=self._client,
            messages=[{"role": "user", "content": prompt}],
            base_url=get_settings().graphiti_api_base_url,
            api_key=get_settings().graphiti_api_key,
            model=self.model_name(),
            temperature=0.3,
            max_tokens=4096,
            extra_body=_disable_thinking_extra_body(),
            record_usage=False,
            enforce_ai_gate=False,
        )
        raw = response.choices[0].message.content or ""
        summary, parse_error = _normalize_summary_markdown(raw)
        return ChapterSummaryResult(
            novel_id=chapter.novel_id,
            chapter_id=chapter.chapter_id,
            chapter_number=chapter.chapter_number,
            chapter_title=chapter.title,
            source_hash=_source_hash(chapter),
            model_name=self.model_name(),
            summary_markdown=summary,
            raw_response=raw,
            parse_error=parse_error,
        )


class GraphitiChapterSummaryStore(ConfigurableResource):
    """Base persistence resource for chapter summaries."""

    def save_many(self, summaries: list[ChapterSummaryResult]) -> int:
        raise NotImplementedError


class InMemoryGraphitiChapterSummaryStore(GraphitiChapterSummaryStore):
    """Test store that records summary upsert payloads."""

    writes: ClassVar[list[dict[str, Any]]] = []

    def save_many(self, summaries: list[ChapterSummaryResult]) -> int:
        saved = 0
        for summary in summaries:
            if summary.parse_error:
                continue
            type(self).writes.append(asdict(summary))
            saved += 1
        return saved


class SessionFactoryGraphitiChapterSummaryStore(GraphitiChapterSummaryStore):
    """DB-backed summary store for the Graphiti ingest workflow.

    The persistence contract intentionally writes only ``Chapter.summary``.
    Prompt/model/source metadata remains in the Dagster asset output, not in
    the application schema.
    """

    _session_factory: Callable[[], Any] | None = PrivateAttr(default=None)

    def setup_for_execution(self, context) -> None:  # noqa: ARG002
        if self._session_factory is None:
            from app.database import SessionLocal

            self._session_factory = SessionLocal

    def save_many(self, summaries: list[ChapterSummaryResult]) -> int:
        if self._session_factory is None:
            self.setup_for_execution(None)

        from app.models import Chapter

        db = self._session_factory()
        try:
            saved = 0
            for summary in summaries:
                if summary.parse_error:
                    continue
                row = (
                    db.query(Chapter)
                    .filter(
                        Chapter.novel_id == int(summary.novel_id),
                        Chapter.chapter_number == int(summary.chapter_number),
                    )
                    .first()
                )
                if row is None:
                    continue
                row.summary = summary.summary_markdown
                saved += 1
            db.commit()
            return saved
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()


__all__ = [
    "CHAPTER_SUMMARY_PROMPT_NODE_ID",
    "CHAPTER_SUMMARY_PROMPT_VERSION",
    "ChapterSummaryResult",
    "GraphitiChapterSummarizer",
    "InMemoryGraphitiChapterSummarizer",
    "LiveGraphitiChapterSummarizer",
    "GraphitiChapterSummaryStore",
    "InMemoryGraphitiChapterSummaryStore",
    "SessionFactoryGraphitiChapterSummaryStore",
]
