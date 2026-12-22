#!/usr/bin/env python3
"""The recipes of docs/CHECK.md for Celery and SQS: each has to find the mistake, and to say nothing once it is mended.

SQS needs nothing but Python, since a consumer is a function that takes a dict. Celery joins in if it is installed.
"""
import contextlib
import functools
import importlib.util
import os
import sqlite3
import sys
import warnings
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))
from vow_check import Broken, TooFewRuns, check_handler  # noqa: E402

ME = [sys.modules[__name__]]
CELERY = importlib.util.find_spec("celery") is not None


@contextlib.contextmanager
def shop(path):
    db = sqlite3.connect(path, timeout=5, isolation_level=None)
    try:
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.execute("COMMIT")
    finally:
        db.close()


def set_up(path):
    with shop(path) as db:
        db.execute("CREATE TABLE seen (id TEXT PRIMARY KEY)")
        db.execute("CREATE TABLE orders (id TEXT, item TEXT)")


def orders(path):
    with shop(path) as db:
        return db.execute("SELECT id, item FROM orders ORDER BY 1, 2").fetchall()


def save(path, key, item, once):
    with shop(path) as db:
        if once and not db.execute("INSERT OR IGNORE INTO seen VALUES (?)", (key,)).rowcount:
            return
        db.execute("INSERT INTO orders VALUES (?, ?)", (key, item))


def on_sqs(event, path, once):
    """A Lambda function that reports the messages which failed (ReportBatchItemFailures)."""
    failed = []
    for record in event["Records"]:
        try:
            save(path, record["messageId"], record["body"], once)
        except sqlite3.Error:
            failed.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failed}


def sqs(world, once):
    path = str(world.folder / "shop.db")
    set_up(path)

    def handle(message):
        records = [{"messageId": f"{message.id}-{n}", "receiptHandle": f"{message.delivery}-{n}", "body": f"item {n}"}
                   for n in (1, 2)]
        return not on_sqs({"Records": records}, path, once)["batchItemFailures"]

    return handle, lambda: orders(path)


CASES = [("SQS: a batch that comes again", sqs)]

if CELERY:
    from celery import Celery

    app = Celery("shop", broker="memory://")

    @app.task(bind=True, acks_late=True, reject_on_worker_lost=True, autoretry_for=(sqlite3.OperationalError,))
    def order(self, path, item, once):
        save(path, self.request.id, item, once)

    def celery(world, once):
        path = str(world.folder / "shop.db")
        set_up(path)
        return lambda message: order.apply((path, "tea", once), task_id=message.id, throw=True) and None, lambda: orders(path)

    CASES.append(("Celery: a task that comes again", celery))


def main():
    warnings.simplefilter("ignore", TooFewRuns)  # these checks are short
    for name, make in CASES:
        for processes in (False, True) if hasattr(os, "fork") else (False,):
            check = functools.partial(check_handler, watch=ME, processes=processes)
            try:
                report = check(functools.partial(make, once=False), seconds=20)
            except Broken as error:
                assert "no calm run gives" in str(error), error
            else:
                sys.exit(f"{name}: not found in {report}")
            report = check(functools.partial(make, once=True), seconds=4)
            assert report.crashes > 10 and report.acts > 30, f"{name}: hardly anything happened in {report}"
            print(f"[ok] {name}{', processes' if processes else ''}: found, and fine once mended, {report.runs} runs", flush=True)
    if not CELERY:
        print("[--] Celery isn't installed")


if __name__ == "__main__":
    main()
