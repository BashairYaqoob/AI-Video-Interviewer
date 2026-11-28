"""Checkpointers for both graphs.

LangGraph serializes state with msgpack and (from v1) only rebuilds classes
that are explicitly allow-listed. We allow-list exactly our own schema/state
models, nothing else, so a tampered checkpoint file cannot instantiate
arbitrary classes.
"""

from __future__ import annotations

import inspect
import sqlite3
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from pydantic import BaseModel

from src import config, schemas, state


def _allowlist() -> list[tuple[str, str]]:
    allowed = []
    for module in (schemas, state):
        for name, obj in inspect.getmembers(module, inspect.isclass):
            if issubclass(obj, BaseModel) and obj.__module__ == module.__name__:
                allowed.append((module.__name__, name))
    return allowed


def serializer() -> JsonPlusSerializer:
    return JsonPlusSerializer(allowed_msgpack_modules=_allowlist())


def memory_saver() -> InMemorySaver:
    return InMemorySaver(serde=serializer())


@contextmanager
def sqlite_saver(db_path: Path | str = config.CHECKPOINT_DB):
    """Synchronous SQLite checkpointer (prep graph: CLI and web server)."""
    from langgraph.checkpoint.sqlite import SqliteSaver

    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    try:
        saver = SqliteSaver(conn, serde=serializer())
        saver.setup()
        yield saver
    finally:
        conn.close()


@asynccontextmanager
async def async_sqlite_saver(db_path: Path | str = config.CHECKPOINT_DB):
    """Async SQLite checkpointer (live interview graph inside the LiveKit agent)."""
    import aiosqlite
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(str(db_path)) as conn:
        saver = AsyncSqliteSaver(conn, serde=serializer())
        await saver.setup()
        yield saver
