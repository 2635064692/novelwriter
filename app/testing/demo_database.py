"""Build and copy the single repository-owned Journey to the West test DB."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
from pathlib import Path
import shutil
import tempfile
from typing import Iterator

import sqlalchemy as sa
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.core.auth import hash_password
from app.core.seed_demo import DEMO_TITLE, seed_demo_novel
from app.database import Base
from app.models import Chapter, Novel, User
from app.selfhost_db_bootstrap import ensure_selfhost_database_ready


REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_TEST_DB_TEMPLATE = (
    REPO_ROOT / "data" / "test-fixtures" / "novelwriter-demo-template.db"
)
DEMO_TEST_USERNAME = "default"
DEMO_TEST_DB_TEMPLATE_VERSION = "1"
_FIXTURE_METADATA_TABLE = "test_fixture_metadata"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _alembic_heads() -> set[str]:
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("path_separator", "os")
    return set(ScriptDirectory.from_config(config).get_heads())


def sqlite_url(path: Path) -> str:
    return f"sqlite:///{path.resolve()}"


def create_demo_test_engine(path: Path) -> sa.Engine:
    return sa.create_engine(
        sqlite_url(path),
        connect_args={"check_same_thread": False},
        poolclass=NullPool,
    )


def _validate_template(session: Session) -> None:
    from app.core.seed_demo import DEMO_TXT, DEMO_WORLDPACK

    inspector = sa.inspect(session.get_bind())
    tables = set(inspector.get_table_names())
    if {
        "alembic_version",
        "chapters",
        "pipeline_asset_checkpoints",
        _FIXTURE_METADATA_TABLE,
    } - tables:
        raise RuntimeError("Demo template schema is incomplete")
    chapter_columns = {
        column["name"] for column in inspector.get_columns("chapters")
    }
    if "summary" not in chapter_columns:
        raise RuntimeError("Demo template is missing chapters.summary")

    database_revisions = {
        str(row[0])
        for row in session.execute(
            sa.text("SELECT version_num FROM alembic_version")
        ).all()
    }
    if database_revisions != _alembic_heads():
        raise RuntimeError(
            "Demo template Alembic revision is not at repository head"
        )

    metadata = dict(
        session.execute(
            sa.text(f"SELECT key, value FROM {_FIXTURE_METADATA_TABLE}")
        ).all()
    )
    expected_metadata = {
        "template_version": DEMO_TEST_DB_TEMPLATE_VERSION,
        "demo_txt_sha256": _sha256(DEMO_TXT),
        "demo_worldpack_sha256": _sha256(DEMO_WORLDPACK),
    }
    if metadata != expected_metadata:
        raise RuntimeError("Demo template fixture metadata is stale")

    novel = session.query(Novel).filter(Novel.title == DEMO_TITLE).one()
    chapter_count = (
        session.query(Chapter)
        .filter(Chapter.novel_id == novel.id)
        .count()
    )
    if chapter_count != 27:
        raise RuntimeError(
            f"Demo template has {chapter_count} chapters; expected 27"
        )


def build_demo_test_db_template(*, force: bool = False) -> Path:
    """Create the one persistent template DB used by integration tests."""
    template = DEMO_TEST_DB_TEMPLATE
    template.parent.mkdir(parents=True, exist_ok=True)
    if template.exists() and not force:
        engine = create_demo_test_engine(template)
        try:
            with sessionmaker(bind=engine)() as session:
                _validate_template(session)
            template.chmod(0o444)
            return template
        except Exception:
            pass
        finally:
            engine.dispose()

    temporary = template.with_suffix(".building.db")
    if template.exists():
        template.chmod(0o600)
    remove_sqlite_database(temporary)
    engine = create_demo_test_engine(temporary)
    try:
        ensure_selfhost_database_ready(
            db_engine=engine,
            metadata=Base.metadata,
            db_url=sqlite_url(temporary),
        )
        SessionLocal = sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=engine,
        )
        with SessionLocal() as session:
            user = User(
                username=DEMO_TEST_USERNAME,
                hashed_password=hash_password("test"),
                role="admin",
                is_active=True,
            )
            session.add(user)
            session.commit()
            session.refresh(user)
            novel_id = seed_demo_novel(session, user)
            if novel_id is None:
                raise RuntimeError("Failed to seed Journey to the West demo novel")
            from app.core.seed_demo import DEMO_TXT, DEMO_WORLDPACK

            session.execute(
                sa.text(
                    f"CREATE TABLE {_FIXTURE_METADATA_TABLE} "
                    "(key VARCHAR(64) PRIMARY KEY, value VARCHAR(128) NOT NULL)"
                )
            )
            session.execute(
                sa.text(
                    f"INSERT INTO {_FIXTURE_METADATA_TABLE} (key, value) "
                    "VALUES (:key, :value)"
                ),
                [
                    {
                        "key": "template_version",
                        "value": DEMO_TEST_DB_TEMPLATE_VERSION,
                    },
                    {
                        "key": "demo_txt_sha256",
                        "value": _sha256(DEMO_TXT),
                    },
                    {
                        "key": "demo_worldpack_sha256",
                        "value": _sha256(DEMO_WORLDPACK),
                    },
                ],
            )
            session.commit()
            _validate_template(session)
    except Exception:
        remove_sqlite_database(temporary)
        raise
    finally:
        engine.dispose()

    remove_sqlite_database(template)
    temporary.replace(template)
    template.chmod(0o444)
    return template


def copy_demo_test_db(destination: Path) -> Path:
    template = build_demo_test_db_template()
    destination.parent.mkdir(parents=True, exist_ok=True)
    remove_sqlite_database(destination)
    shutil.copyfile(template, destination)
    destination.chmod(0o600)
    return destination


def remove_sqlite_database(path: Path) -> None:
    for candidate in (
        path,
        Path(f"{path}-wal"),
        Path(f"{path}-shm"),
        Path(f"{path}-journal"),
    ):
        candidate.unlink(missing_ok=True)


@contextmanager
def disposable_demo_test_db(
    *,
    parent: Path | None = None,
    filename: str = "novelwriter-test-copy.db",
) -> Iterator[Path]:
    """Yield a disposable copy and remove it (plus sidecars) afterwards."""
    managed_directory = None
    if parent is None:
        managed_directory = tempfile.TemporaryDirectory(
            prefix="novelwriter-demo-db-"
        )
        parent = Path(managed_directory.name)

    copy_path = copy_demo_test_db(parent / filename)
    try:
        yield copy_path
    finally:
        remove_sqlite_database(copy_path)
        if managed_directory is not None:
            managed_directory.cleanup()


def get_demo_novel(session: Session) -> Novel:
    return session.query(Novel).filter(Novel.title == DEMO_TITLE).one()


def get_demo_user(session: Session) -> User:
    return session.query(User).filter(User.username == DEMO_TEST_USERNAME).one()


def get_demo_chapter(
    session: Session,
    *,
    novel_id: int,
    chapter_number: int,
) -> Chapter:
    return (
        session.query(Chapter)
        .filter(
            Chapter.novel_id == novel_id,
            Chapter.chapter_number == chapter_number,
        )
        .one()
    )


__all__ = [
    "DEMO_TEST_DB_TEMPLATE",
    "DEMO_TEST_USERNAME",
    "build_demo_test_db_template",
    "copy_demo_test_db",
    "create_demo_test_engine",
    "disposable_demo_test_db",
    "get_demo_chapter",
    "get_demo_novel",
    "get_demo_user",
    "remove_sqlite_database",
    "sqlite_url",
]
