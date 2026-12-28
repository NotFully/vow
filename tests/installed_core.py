"""Runs what the README of vow-core shows, with the installed package. Its argument says which programs have to be in it,
proved or plain. VOW_POSTGRES is the URL of an empty database, and without it only the journal in SQLite is tried."""
import contextlib
import os
import pathlib
import sys
import tempfile

import vow_core
from vow_core import Core, Journal
from vow_core.build import builds

here = pathlib.Path(vow_core.__file__).parent
assert "site-packages" in here.parts, here
assert len(builds()) == 9, builds()
assert vow_core.proved() is {"proved": True, "plain": False}[sys.argv[1]], builds()


@contextlib.contextmanager
def postgres():
    import psycopg
    from vow_core.postgres import PostgresJournal

    with psycopg.connect(os.environ["VOW_POSTGRES"], autocommit=True) as db:
        db.execute("CREATE SCHEMA vow_installed")
        db.execute("SET search_path = vow_installed")
        try:
            yield PostgresJournal(db, Core("job"), redo=False)
        finally:
            db.execute("DROP SCHEMA vow_installed CASCADE")


def shown(jobs):
    assert jobs.tell("invoice 17", "job 3", "next").effect == ("run", 1)
    assert jobs.tell("invoice 17", None, "next").effect == ("busy", 1)
    assert jobs.tell("invoice 17", None, "done 1").effect == ("finished",)


with tempfile.TemporaryDirectory() as folder:
    shown(Journal(f"{folder}/jobs.db", Core("job"), redo=False))
if "VOW_POSTGRES" in os.environ:
    with postgres() as jobs:
        shown(jobs)
print(f"[ok] vow-core, installed: nine {sys.argv[1]} programs, and the journal in SQLite"
      f"{' and in Postgres' if 'VOW_POSTGRES' in os.environ else ''}")
