from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

from app.core.graphiti.lifecycle import (
    GRAPH_STATUS_FRESH,
    mark_chapter_graph_stale,
    mark_novel_graph_inputs_changed,
)
from app.database import Base
from app.models import Chapter, DerivedAssetJob, Novel


def test_graphiti_state_invalidation_does_not_create_derived_asset_job():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    novel = Novel(title="T", author="A", file_path="/tmp/t.txt")
    session.add(novel)
    session.flush()
    chapter = Chapter(
        novel_id=novel.id,
        chapter_number=1,
        title="Ch",
        content="正文",
        graph_status=GRAPH_STATUS_FRESH,
        graph_ready=True,
    )
    session.add(chapter)
    session.commit()

    mark_chapter_graph_stale(session, novel_id=novel.id, chapter_number=1)
    assert mark_novel_graph_inputs_changed(novel) == 1
    session.commit()

    session.refresh(chapter)
    assert chapter.graph_status == "stale"
    assert chapter.graph_ready is False
    assert session.query(DerivedAssetJob).count() == 0
