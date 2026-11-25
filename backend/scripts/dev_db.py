"""Start an embedded PostgreSQL 16 (pgserver) for local dev when Docker is not available.

Usage:  uv run python scripts/dev_db.py        -> prints DATABASE_URL, keeps the server running in background
The data lives in backend/.pgdata (gitignored). With Docker use `docker compose up -d db` instead.
"""
import pathlib
import sys

import pgserver

root = pathlib.Path(__file__).resolve().parent.parent
data = root / ".pgdata"
server = pgserver.get_server(data, cleanup_mode=None)  # None: leave it running after this script exits
for name in ("comsflow", "comsflow_test"):
    exists = server.psql(f"select 1 from pg_database where datname='{name}';")
    if "(0 rows)" in exists:
        server.psql(f"create database {name};")
base = f"postgresql+psycopg://postgres@/{{db}}?host={data}"
print(base.format(db="comsflow"))
print(base.format(db="comsflow_test"), file=sys.stderr)
