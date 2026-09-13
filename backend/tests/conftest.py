import os

# Must run before any `app.*` import: app/database.py builds its engine from
# settings.database_url at import time, so the env var has to be in place first.
os.environ.setdefault("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/buildboard_test")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379")

import pytest
from sqlalchemy import text

from app.database import SessionLocal


@pytest.fixture
def db():
    """A real Postgres session against buildboard_test, truncated after every test.

    Runs against actual Postgres rather than SQLite because the models use
    dialect-specific postgresql.UUID columns - an in-memory DB would test a
    different type system than production runs on.
    """
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.execute(text("TRUNCATE TABLE workflow_runs, repos RESTART IDENTITY CASCADE"))
        session.commit()
        session.close()
