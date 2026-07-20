import os
import logging
from pathlib import Path
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.orm import sessionmaker, declarative_base
from sqlalchemy.pool import NullPool

DEFAULT_DATA_DIR = Path(__file__).parent.parent / "data"
DATA_DIR = Path(os.getenv("SCNGS_DATA_DIR", DEFAULT_DATA_DIR))
DATA_DIR.mkdir(parents=True, exist_ok=True)

DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    DATABASE_URL = f"sqlite:///{DATA_DIR}/novels.db"

_dialect = (
    "sqlite" if DATABASE_URL.startswith("sqlite")
    else "mysql" if DATABASE_URL.startswith("mysql")
    else "postgresql"
)

if _dialect == "sqlite":
    engine = create_engine(
        DATABASE_URL,
        connect_args={"check_same_thread": False},
        poolclass=NullPool,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()
elif _dialect == "mysql":
    _mysql_connect_args: dict = {"charset": "utf8mb4"}
    _mysql_ssl_ca = os.getenv("MYSQL_SSL_CA")
    if _mysql_ssl_ca:
        _mysql_connect_args["ssl"] = {"ca": _mysql_ssl_ca}
    elif os.getenv("MYSQL_SSL", "").lower() in {"1", "true", "yes"}:
        _mysql_connect_args["ssl"] = {}
    engine = create_engine(
        DATABASE_URL,
        pool_size=5,
        max_overflow=10,
        connect_args=_mysql_connect_args,
    )
else:
    engine = create_engine(DATABASE_URL, pool_size=5, max_overflow=10)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    from app.config import get_settings

    settings = get_settings()
    if settings.deploy_mode == "selfhost":
        from app.selfhost_db_bootstrap import ensure_selfhost_database_ready

        ensure_selfhost_database_ready(
            db_engine=engine,
            metadata=Base.metadata,
            db_url=DATABASE_URL,
        )
        return

    if not settings.db_auto_create:
        try:
            inspector = inspect(engine)
            tables = set(inspector.get_table_names())
            if "novels" in tables:
                return
            logging.getLogger(__name__).warning(
                "Database missing core tables; creating schema via metadata.create_all(). "
                "Consider running Alembic migrations or enabling DB_AUTO_CREATE."
            )
        except Exception:
            return

    Base.metadata.create_all(bind=engine)
