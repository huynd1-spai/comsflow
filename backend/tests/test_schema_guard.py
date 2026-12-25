"""Guard for the database layout. The app only has ``create_all``: it makes NEW tables at startup but never changes an
existing one, so a new or altered column passes every local test on a fresh database and then breaks the running server.

After adding a new table:  UPDATE_SCHEMA_SNAPSHOT=1 uv run pytest tests/test_schema_guard.py
"""
import json
import os
import pathlib

from sqlalchemy import UniqueConstraint
from sqlalchemy.dialects import postgresql

import app.main  # noqa: F401  (registers every model)
from app.core.db import Base

SNAPSHOT = pathlib.Path(__file__).with_name("schema_snapshot.json")
DIALECT = postgresql.dialect()


def layout() -> dict:
    out = {}
    for name, table in sorted(Base.metadata.tables.items()):
        unique = [c.columns for c in table.constraints if isinstance(c, UniqueConstraint)]
        unique += [i.columns for i in table.indexes if i.unique]
        out[name] = {
            "columns": {c.name: f"{c.type.compile(dialect=DIALECT)}{'' if c.nullable else ' NOT NULL'}" for c in table.columns},
            "primary_key": [c.name for c in table.primary_key.columns],
            "unique": sorted(sorted(c.name for c in columns) for columns in unique),
        }
    return out


def test_existing_tables_are_not_changed():
    now = layout()
    saved = json.loads(SNAPSHOT.read_text()) if SNAPSHOT.exists() else {}
    changed = sorted(name for name in saved if name not in now or now[name] != saved[name])
    assert not changed, (
        f"Bảng đã có bị sửa hoặc xóa: {', '.join(changed)}. App không tự đổi cột trên database đang chạy, deploy sẽ hỏng. "
        "Hãy để thông tin mới vào một BẢNG MỚI, hoặc hỏi chủ repo để viết bước chuyển dữ liệu.")
    added = sorted(set(now) - set(saved))
    if added and os.environ.get("UPDATE_SCHEMA_SNAPSHOT"):
        SNAPSHOT.write_text(json.dumps(now, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
        return
    assert not added, (f"Có bảng mới: {', '.join(added)}. Chạy: UPDATE_SCHEMA_SNAPSHOT=1 uv run pytest tests/test_schema_guard.py "
                       "rồi commit schema_snapshot.json.")
