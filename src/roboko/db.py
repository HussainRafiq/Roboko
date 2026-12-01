"""Persistence: SQLAlchemy models and session management."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Integer, String, Text, create_engine
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
    sessionmaker,
)

from . import config


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    base_url: Mapped[str] = mapped_column(String(500), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    credentials: Mapped[dict] = mapped_column(JSON, default=dict)  # app-under-test logins
    llm: Mapped[dict] = mapped_column(JSON, default=dict)  # per-project LLM override
    plan: Mapped[dict] = mapped_column(JSON, default=dict)  # scope, browsers, targets, criteria
    plan_doc: Mapped[str] = mapped_column(Text, default="")  # generated test plan (markdown)
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)

    documents: Mapped[list[Document]] = relationship(cascade="all, delete-orphan")
    cases: Mapped[list[Case]] = relationship(cascade="all, delete-orphan", order_by="Case.id")
    runs: Mapped[list[Run]] = relationship(cascade="all, delete-orphan", order_by="Run.id")


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    filename: Mapped[str] = mapped_column(String(300))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)


class Case(Base):
    """A test case. Named Case (not TestCase) so pytest never tries to collect it."""

    __tablename__ = "cases"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    steps: Mapped[list] = mapped_column(JSON, default=list)  # natural-language steps
    expected: Mapped[str] = mapped_column(Text, default="")
    priority: Mapped[str] = mapped_column(String(20), default="medium")
    test_type: Mapped[str] = mapped_column(String(30), default="functional")
    requirement_ref: Mapped[str] = mapped_column(String(200), default="")  # traceability
    preconditions: Mapped[list] = mapped_column(JSON, default=list)
    test_data: Mapped[dict] = mapped_column(JSON, default=dict)
    approach: Mapped[str] = mapped_column(String(20), default="auto")  # auto | ui | api | keyword
    approach_reason: Mapped[str] = mapped_column(Text, default="")  # why the AI chose it
    data_sets: Mapped[list] = mapped_column(JSON, default=list)  # data-driven rows -> {{key}} values
    api_spec: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # API-level requests
    keywords: Mapped[str] = mapped_column(Text, default="")  # keyword-driven script
    source: Mapped[str] = mapped_column(String(20), default="ai")  # ai | manual | bdd | model
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    recording: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # recorded script
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)

    results: Mapped[list[Result]] = relationship(cascade="all, delete-orphan")


class Run(Base):
    __tablename__ = "runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|running|done|error
    mode: Mapped[str] = mapped_column(String(20), default="auto")
    started_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    finished_at: Mapped[dt.datetime | None] = mapped_column(nullable=True)
    error: Mapped[str] = mapped_column(Text, default="")
    browser: Mapped[str] = mapped_column(String(20), default="chrome")
    viewport: Mapped[str] = mapped_column(String(20), default="")  # e.g. 390x844 (responsive runs)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)  # audit runs: findings by category

    results: Mapped[list[Result]] = relationship(cascade="all, delete-orphan", order_by="Result.id")


class Result(Base):
    __tablename__ = "results"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"))
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"))
    status: Mapped[str] = mapped_column(String(20))  # passed | failed | error | skipped
    mode: Mapped[str] = mapped_column(String(20))  # explore | replay | heal
    duration: Mapped[float] = mapped_column(Float, default=0.0)
    message: Mapped[str] = mapped_column(Text, default="")
    approach: Mapped[str] = mapped_column(String(20), default="")  # replay|agent_dom|agent_vision|api|keyword
    dataset: Mapped[str] = mapped_column(String(300), default="")  # data-driven row label
    failure_type: Mapped[str] = mapped_column(String(20), default="")  # product_defect | test_issue
    defect: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # auto bug report
    steps: Mapped[list] = mapped_column(JSON, default=list)  # step logs with screenshots
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)

    case: Mapped[Case] = relationship(viewonly=True)


class Defect(Base):
    """A tracked bug with a lifecycle: open -> closed (auto-retest passed) -> reopened."""

    __tablename__ = "defects"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    case_id: Mapped[int | None] = mapped_column(ForeignKey("cases.id"), nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="test")  # test | audit
    category: Mapped[str] = mapped_column(String(30), default="functional")
    title: Mapped[str] = mapped_column(String(300))
    severity: Mapped[str] = mapped_column(String(20), default="minor")  # critical|major|minor|trivial
    status: Mapped[str] = mapped_column(String(20), default="open")  # open | closed | reopened
    fingerprint: Mapped[str] = mapped_column(String(400), index=True)
    report: Mapped[dict] = mapped_column(JSON, default=dict)
    reopen_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    closed_at: Mapped[dt.datetime | None] = mapped_column(nullable=True)


class Signoff(Base):
    """A go/no-go release decision with the exit criteria evidence behind it."""

    __tablename__ = "signoffs"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    decision: Mapped[str] = mapped_column(String(10))  # GO | NO-GO
    criteria: Mapped[list] = mapped_column(JSON, default=list)
    uat_approved_by: Mapped[str] = mapped_column(String(200), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)


_factories: dict[str, sessionmaker] = {}


def _factory() -> sessionmaker:
    url = config.database_url()
    if url not in _factories:
        args = {"check_same_thread": False} if url.startswith("sqlite") else {}
        engine = create_engine(url, connect_args=args)
        Base.metadata.create_all(engine)
        _factories[url] = sessionmaker(engine, expire_on_commit=False)
    return _factories[url]


@contextmanager
def session_scope() -> Iterator[Session]:
    session = _factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
