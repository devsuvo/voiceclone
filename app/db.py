"""SQLite database (data/voiceclone.db) with SQLModel."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

from sqlalchemy import JSON, Column
from sqlmodel import Field, Session, SQLModel, create_engine

from app.core import config


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None) -> str | None:
    """UTC ISO string for the API, e.g. 2026-12-22T07:00:10Z."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Voice(SQLModel, table=True):
    __tablename__ = "voices"

    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(index=True)
    description: str = ""
    language: str = "en"
    ref_audio_path: str = ""              # relative to the data folder
    duration_sec: float = 0.0
    sample_rate: int = 0
    consent_confirmed: bool = False
    consent_note: str = ""
    favorite: bool = False
    default_preset_id: Optional[int] = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    deleted_at: Optional[datetime] = None  # set when moved to trash


class ConsentLog(SQLModel, table=True):
    """Who confirmed consent for a voice, when, and their note."""
    __tablename__ = "consent_log"

    id: Optional[int] = Field(default=None, primary_key=True)
    voice_id: int = Field(index=True, foreign_key="voices.id")
    action: str = "created"               # created | clip_replaced | note_updated
    confirmed_by: str = ""
    note: str = ""
    created_at: datetime = Field(default_factory=utcnow)


class Preset(SQLModel, table=True):
    """A named set of engine settings."""
    __tablename__ = "presets"

    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    engine: str
    settings: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow)


class Batch(SQLModel, table=True):
    """A .txt or .srt file turned into many clips."""
    __tablename__ = "batches"

    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    kind: str = "txt"                     # txt | srt
    voice_id: int = Field(foreign_key="voices.id")
    engine: str = ""
    language: str = "en"
    settings: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    total: int = 0
    status: str = "queued"                # queued | running | done | failed | cancelled
    track_path: str = ""                  # srt only: full-length aligned track
    zip_path: str = ""
    report: list[Any] = Field(default_factory=list, sa_column=Column(JSON))   # srt alignment plan + flags
    error: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow)
    deleted_at: Optional[datetime] = None


class Generation(SQLModel, table=True):
    __tablename__ = "generations"

    id: Optional[int] = Field(default=None, primary_key=True)
    voice_id: int = Field(index=True, foreign_key="voices.id")
    text: str
    language: str = "en"
    engine: str = ""
    settings: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    output_path: str = ""                 # relative to the data folder
    duration_sec: Optional[float] = None
    gen_time_sec: Optional[float] = None
    status: str = Field(default="queued", index=True)   # queued | running | done | failed | cancelled
    error: Optional[str] = None
    long_mode: bool = False
    chunks_total: int = 0
    chunks_done: int = 0
    batch_id: Optional[int] = Field(default=None, index=True)
    batch_index: Optional[int] = None
    start_ms: Optional[int] = None        # srt batches: subtitle timing
    end_ms: Optional[int] = None
    created_at: datetime = Field(default_factory=utcnow, index=True)
    deleted_at: Optional[datetime] = None


engine = create_engine(
    f"sqlite:///{config.DB_PATH.as_posix()}",
    connect_args={"check_same_thread": False},
)


def _migrate() -> None:
    """Add columns that newer versions introduced (SQLite: ALTER TABLE ADD COLUMN)."""
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            if not inspector.has_table(table.name):
                continue
            existing = {c["name"] for c in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing:
                    continue
                ddl = f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {column.type.compile(engine.dialect)}'
                default = column.default.arg if column.default is not None and not callable(column.default.arg) else None
                if isinstance(default, bool):
                    ddl += f" DEFAULT {int(default)}"
                elif isinstance(default, (int, float)):
                    ddl += f" DEFAULT {default}"
                elif isinstance(default, str):
                    ddl += " DEFAULT '" + default.replace("'", "''") + "'"
                conn.execute(text(ddl))


def init_db() -> None:
    _migrate()
    SQLModel.metadata.create_all(engine)


def get_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session


# --- path helpers (paths are stored relative to the data folder) -------------
def to_rel(path: Path) -> str:
    return Path(path).resolve().relative_to(config.DATA_DIR.resolve()).as_posix()


def to_abs(rel: str) -> Path:
    return config.DATA_DIR / rel
