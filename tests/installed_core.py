"""Runs what the README of vow-core shows, with the installed package. VOW_POSTGRES is the URL of an empty database."""
import os
import pathlib
import tempfile

import psycopg
import vow_core
from vow_core import Core, Journal
from vow_core.postgres import PostgresJournal

here = pathlib.Path(vow_core.__file__).parent
assert "site-packages" in here.parts, here
programs = sorted(path.name for path in (here / "bin").iterdir() if path.suffix != ".txt")
assert len(programs) == 9, programs

with tempfile.TemporaryDirectory() as folder, psycopg.connect(os.environ["VOW_POSTGRES"], autocommit=True) as db:
    db.execute("CREATE SCHEMA vow_installed")
    db.execute("SET search_path = vow_installed")
    try:
        for jobs in (Journal(f"{folder}/jobs.db", Core("job"), redo=False), PostgresJournal(db, Core("job"), redo=False)):
            assert jobs.tell("invoice 17", "job 3", "next").effect == ("run", 1)
            assert jobs.tell("invoice 17", None, "next").effect == ("busy", 1)
            assert jobs.tell("invoice 17", None, "done 1").effect == ("finished",)
    finally:
        db.execute("DROP SCHEMA vow_installed CASCADE")
print("[ok] vow-core, installed: nine programs, and the journal in SQLite and in Postgres")
