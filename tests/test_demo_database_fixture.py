from __future__ import annotations

from pathlib import Path

from sqlalchemy.orm import sessionmaker

from app.testing.demo_database import (
    DEMO_TEST_DB_TEMPLATE,
    build_demo_test_db_template,
    create_demo_test_engine,
    disposable_demo_test_db,
    get_demo_chapter,
    get_demo_novel,
)


def test_build_demo_template_contains_journey_to_the_west():
    template = build_demo_test_db_template()

    assert template == DEMO_TEST_DB_TEMPLATE
    assert template.is_file()

    engine = create_demo_test_engine(template)
    try:
        with sessionmaker(bind=engine)() as db:
            novel = get_demo_novel(db)
            chapter = get_demo_chapter(
                db,
                novel_id=novel.id,
                chapter_number=26,
            )
            assert novel.total_chapters == 27
            assert chapter.source_chapter_number == 26
            assert chapter.title == "孙悟空三岛求方 观世音甘泉活树"
            assert "观音" in chapter.content
    finally:
        engine.dispose()


def test_disposable_demo_copy_is_deleted_after_use(tmp_path: Path):
    copy_path = tmp_path / "disposable.db"

    with disposable_demo_test_db(
        parent=tmp_path,
        filename=copy_path.name,
    ) as yielded_path:
        assert yielded_path == copy_path
        assert yielded_path.is_file()
        assert yielded_path.read_bytes() == DEMO_TEST_DB_TEMPLATE.read_bytes()

    assert not copy_path.exists()
    assert not Path(f"{copy_path}-wal").exists()
    assert not Path(f"{copy_path}-shm").exists()
    assert not Path(f"{copy_path}-journal").exists()
