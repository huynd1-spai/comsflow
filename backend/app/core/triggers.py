"""PostgreSQL guards that must hold no matter which client talks to the database."""
from sqlalchemy import text
from sqlalchemy.engine import Engine

SQL = [
    # AC-20: closed snapshots can neither be updated nor deleted.
    """
    CREATE OR REPLACE FUNCTION comsflow_guard_closed_snapshot() RETURNS trigger AS $$
    BEGIN
      IF OLD.status = 'closed' THEN
        RAISE EXCEPTION 'Snapshot % da khoa: khong the sua hoac xoa', OLD.id USING ERRCODE = 'check_violation';
      END IF;
      IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
      RETURN NEW;
    END; $$ LANGUAGE plpgsql;
    """,
    "DROP TRIGGER IF EXISTS trg_guard_closed_snapshot ON snapshots;",
    """CREATE TRIGGER trg_guard_closed_snapshot BEFORE UPDATE OR DELETE ON snapshots
       FOR EACH ROW EXECUTE FUNCTION comsflow_guard_closed_snapshot();""",
    # AC-18: facts of a deleted upload can never be re-created by a stale client.
    """
    CREATE OR REPLACE FUNCTION comsflow_guard_deleted_import() RETURNS trigger AS $$
    BEGIN
      IF NEW.upload_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM import_deletions d WHERE d.workspace_id = NEW.workspace_id AND d.upload_id = NEW.upload_id
      ) THEN
        RAISE EXCEPTION 'Upload % da bi xoa: khong the ghi lai du lieu', NEW.upload_id USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END; $$ LANGUAGE plpgsql;
    """,
    "DROP TRIGGER IF EXISTS trg_guard_deleted_import ON fact_rows;",
    """CREATE TRIGGER trg_guard_deleted_import BEFORE INSERT OR UPDATE ON fact_rows
       FOR EACH ROW EXECUTE FUNCTION comsflow_guard_deleted_import();""",
]


def install(engine: Engine) -> None:
    with engine.begin() as conn:
        for stmt in SQL:
            conn.execute(text(stmt))
