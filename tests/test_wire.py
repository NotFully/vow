#!/usr/bin/env python3
"""The checker has to find what code does wrong when its connection is cut, and to say nothing about code that is right.

A small server of its own is always there. Postgres and Redis join in if VOW_POSTGRES and VOW_REDIS name them, such as
VOW_POSTGRES=postgres:secret@localhost:5432/postgres and VOW_REDIS=localhost:6379. Their tables and keys are emptied!
"""
import ast
import functools
import http.client
import http.server
import os
import re
import socket
import socketserver
import sys
import threading
import time
import warnings
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))
from vow_check import Broken, TooFewRuns, check_handler  # noqa: E402
from vow_check.wire import _whole  # noqa: E402

ME = [sys.modules[__name__]]
SECONDS = 4
POSTGRES, REDIS = os.environ.get("VOW_POSTGRES"), os.environ.get("VOW_REDIS")
if POSTGRES:
    import asyncpg
    import psycopg
if REDIS:
    import redis
    import redis.asyncio


class Till(socketserver.StreamRequestHandler):
    """Adds what it is told, `add 5`, and only once if a key comes with it, `add 5 key-1`. `sum` tells the sum."""

    disable_nagle_algorithm = True

    def handle(self):
        try:
            self.talk()
        except ConnectionError:
            pass  # that is what this test is about

    def talk(self):
        for line in self.rfile:
            what, *rest = line.decode().split()
            with self.server.lock:
                if what == "empty":
                    self.server.sums, self.server.keys = 0, set()
                elif what == "add" and not set(rest[1:]) & self.server.keys:
                    self.server.sums += int(rest[0])
                    self.server.keys.update(rest[1:])
                answer = self.server.sums
            self.wfile.write(f"{answer}\n".encode())


class Shop(http.server.BaseHTTPRequestHandler):
    """The same over HTTP: `POST /pay` adds 5, and only once for each `Idempotency-Key`."""

    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def handle(self):
        try:
            super().handle()
        except ConnectionError:
            pass

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        key = self.headers.get("Idempotency-Key")
        with self.server.lock:
            if key is None or key not in self.server.keys:
                self.server.sums += 5
                self.server.keys.add(key)
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *_arguments):
        pass


def ask(address, line):
    host, port = address.split(":")
    with socket.create_connection((host, int(port))) as connection, connection.makefile("rw") as talk:
        talk.write(line + "\n")
        talk.flush()
        answer = talk.readline()
        if not answer:
            raise ConnectionError("no answer")
        return int(answer)


def three_times(action):
    """What many clients do by themselves."""
    for left in (2, 1, 0):
        try:
            return action()
        except OSError:
            if not left:
                raise


def till(world, through=True):
    ask(TILL, "empty")
    return world.proxy(TILL) if through else TILL


def adds_again(world, through=True):
    address = till(world, through)

    def paid(message):
        three_times(lambda: ask(address, "add 5"))

    return paid, lambda: ask(TILL, "sum")


def adds_with_a_key(world):
    address = till(world)

    def paid(message):
        three_times(lambda: ask(address, f"add 5 {message.id}"))

    return paid, lambda: ask(address, "sum")  # nothing is cut here


def pays_over_http(world, through=True, key=False):
    SHOP.sums, SHOP.keys = 0, set()
    direct = "127.0.0.1:%d" % SHOP.server_address[1]
    address = world.proxy(direct) if through else direct

    def post(message):
        connection = http.client.HTTPConnection(address, timeout=20)
        try:
            for _ in range(2):  # over one connection, as a pool does
                name = {"Idempotency-Key": message.id} if key else {}
                connection.request("POST", "/pay", b'{"amount": 5}', {"Content-Type": "application/json", **name})
                answer = connection.getresponse()
                assert answer.read() == b"ok" and answer.status == 200
                if not key:
                    break
        finally:
            connection.close()

    return lambda message: three_times(lambda: post(message)), lambda: SHOP.sums


def goes_around_the_proxy(world):
    till(world)
    return adds_again(world, through=False)


def postgres(world, through=True):
    who, _, rest = POSTGRES.rpartition("@")
    address, _, name = rest.partition("/")
    with psycopg.connect(f"postgresql://{POSTGRES}", autocommit=True) as db:
        db.execute("DROP TABLE IF EXISTS account, inbox")
        db.execute("CREATE TABLE account (balance INT)")
        db.execute("CREATE TABLE inbox (id TEXT PRIMARY KEY)")
        db.execute("INSERT INTO account VALUES (0)")
    there = world.proxy(address) if through else address

    def balance():
        with psycopg.connect(f"postgresql://{POSTGRES}") as db:
            return db.execute("SELECT balance FROM account").fetchone()[0]

    return lambda: psycopg.connect(f"postgresql://{who}@{there}/{name}"), balance


def commits_again(world, through=True):
    connect, balance = postgres(world, through)

    def paid(message):
        for left in (2, 1, 0):
            try:
                with connect() as db:
                    db.execute("UPDATE account SET balance = balance + 5")
                return
            except psycopg.OperationalError:
                if not left:
                    raise

    return paid, balance


def commits_with_an_inbox(world):
    connect, balance = postgres(world)

    def paid(message):
        for left in (2, 1, 0):
            try:
                with connect() as db:
                    new = db.execute("INSERT INTO inbox VALUES (%s) ON CONFLICT DO NOTHING", (message.id,)).rowcount
                    if new:
                        db.execute("UPDATE account SET balance = balance + 5")
                return
            except psycopg.OperationalError:
                if not left:
                    raise

    return paid, balance


def commits_async(world, through=True, inbox=False):
    _, balance = postgres(world, through=False)
    who, _, rest = POSTGRES.rpartition("@")
    address, _, name = rest.partition("/")
    url = f"postgresql://{who}@{world.proxy(address) if through else address}/{name}"

    async def once(message):
        db = await asyncpg.connect(url, ssl=False)
        try:
            async with db.transaction():
                new = "INSERT INTO inbox VALUES ($1) ON CONFLICT DO NOTHING"
                if not inbox or await db.execute(new, message.id) == "INSERT 0 1":
                    await db.execute("UPDATE account SET balance = balance + 5")
        finally:
            db.terminate()

    async def paid(message):
        for left in (2, 1, 0):
            try:
                return await once(message)
            except (OSError, asyncpg.PostgresConnectionError, asyncpg.InterfaceError):
                if not left:
                    raise

    return paid, balance


def emptied_redis(world, through=True):
    def client(address):
        host, port = address.split(":")
        return redis.Redis(host=host, port=int(port))

    def sums():
        with client(REDIS) as direct:
            return int(direct.get("sum") or 0)

    with client(REDIS) as direct:
        direct.delete("sum", "seen")
    there = world.proxy(REDIS) if through else REDIS
    return lambda: client(there), sums


def counts_in_redis(world, through=True):
    connect, sums = emptied_redis(world, through)

    def paid(message):
        with connect() as client:
            client.incrby("sum", 5)  # the client itself asks again when the connection is lost

    return paid, sums


ONCE = "if redis.call('SADD', KEYS[1], ARGV[1]) == 1 then redis.call('INCRBY', KEYS[2], 5) end"


def counts_in_a_script(world):
    connect, sums = emptied_redis(world)

    def paid(message):
        with connect() as client:
            client.eval(ONCE, 2, "seen", "sum", message.id)

    return paid, sums


def counts_async(world, through=True, script=False):
    _, sums = emptied_redis(world, through=False)
    host, port = (world.proxy(REDIS) if through else REDIS).split(":")

    async def paid(message):
        async with redis.asyncio.Redis(host=host, port=int(port)) as client:
            if script:
                await client.eval(ONCE, 2, "seen", "sum", message.id)
            else:
                await client.incrby("sum", 5)

    return paid, sums


requests = functools.partial(check_handler, repeats=False, crashes=False)
real = {"processes": True}
CALM = "no calm run gives"
# Each of the first kind is fine as long as no connection is cut.
WRONG = [("a payment sent again", requests, adds_again), ("HTTP: a payment sent again", requests, pays_over_http)]
RIGHT = [
    ("a payment with a key", check_handler, adds_with_a_key),
    ("HTTP: a payment with a key", check_handler, functools.partial(pays_over_http, key=True)),
]
if POSTGRES:
    WRONG += [
        ("Postgres: a transaction done again", requests, commits_again),
        ("asyncpg: a transaction done again", requests, commits_async),
    ]
    RIGHT += [
        ("Postgres: an inbox", check_handler, commits_with_an_inbox),
        ("asyncpg: an inbox", check_handler, functools.partial(commits_async, inbox=True)),
    ]
if REDIS:
    WRONG += [
        ("Redis: a client that asks again", requests, counts_in_redis),
        ("redis.asyncio: a client that asks again", requests, counts_async),
    ]
    RIGHT += [
        ("Redis: a script that knows the message", check_handler, counts_in_a_script),
        ("redis.asyncio: a script that knows the message", check_handler, functools.partial(counts_async, script=True)),
    ]
if hasattr(os, "fork"):
    WRONG += [(f"processes: {name}", functools.partial(check, **real), make) for name, check, make in WRONG]
    RIGHT += [(f"processes: {name}", functools.partial(check, **real), make) for name, check, make in RIGHT]


def tells_a_whole_request():
    def said(kind, text=b""):
        return kind + (len(text) + 4).to_bytes(4, "big") + text

    hello = b"\0\3\0\0user\0me\0\0"
    query, parse, sync = said(b"Q", b"COMMIT\0"), said(b"P", b"\0SELECT 1\0\0\0"), said(b"S")
    for data in (said(b"", hello), said(b"", b"\4\xd2\x16\x2f"), query, said(b"p", b"secret\0"), parse + sync, said(b"X")):
        assert _whole(data), data
    for data in (query[:-1], query[:3], parse, sync, parse + sync + parse, parse + sync + sync, said(b"d", b"row") + sync,
                 b"*1\r\n$4\r\nPING\r\n", b"POST /pay HTTP/1.1\r\n\r\n", b"Q\0\0\0\3COMMIT", b"\x16\3\1\2\0\1", b"\0"):
        assert not _whole(data), data
    print("[ok] a whole request to Postgres is told from a part of one and from anything else")


def main():
    tells_a_whole_request()
    warnings.simplefilter("ignore", TooFewRuns)  # these checks are short
    for name, check, make in WRONG:
        report = check(functools.partial(make, through=False), watch=ME, seconds=SECONDS / 2)
        assert not report.cuts, report
        began = time.monotonic()
        try:
            report = check(make, watch=ME, seconds=20 * SECONDS)
        except Broken as error:
            story = str(error)
            assert re.search(CALM, story.splitlines()[0]) and "but not yet answered" in story, story
            seed, again = ast.literal_eval(story.rsplit("seed=", 1)[1]), 0
            for _ in range(3):
                try:
                    check(make, watch=ME, seed=seed)
                except Broken:
                    again += 1
            assert again or "matter of milliseconds" in story, f"{name}: seed {seed} doesn't show it again"
            print(f"[ok] found: {name} ({time.monotonic() - began:.1f}s, seed {seed} again {again} of 3)", flush=True)
            if "-v" in sys.argv:
                print(story)
            continue
        sys.exit(f"{name}: not found in {report}")
    for name, check, make in RIGHT:
        report = check(make, watch=ME, seconds=SECONDS)
        assert report.acts > 15 and report.cuts > 2, f"{name}: hardly anything happened in {report}"
        print(f"[ok] fine: {name}, {report.runs} runs, {report.crashes} crashes, {report.cuts} cuts", flush=True)
    for make, expected in (
        (goes_around_the_proxy, "nothing went through the proxy"),
        (lambda world: world.proxy("localhost"), "such as 'localhost:5432'"),
        (lambda world: world.proxy("localhost:1"), "nobody answers at localhost:1"),
    ):
        try:
            requests(make, watch=ME, seconds=1)
        except (RuntimeError, ValueError, ConnectionError) as error:
            assert expected in str(error), error
            continue
        raise SystemExit(f"not refused: {expected}")
    left = [thread.name for thread in threading.enumerate() if thread.name.startswith("vow-check")]
    assert not left, f"threads were left behind: {left}"
    print("[ok] a proxy that can't work is refused, and nothing is left behind")


if __name__ == "__main__":
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Till)
    server.daemon_threads, server.lock, server.sums, server.keys = True, threading.Lock(), 0, set()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    SHOP = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Shop)
    SHOP.lock, SHOP.sums, SHOP.keys = threading.Lock(), 0, set()
    threading.Thread(target=SHOP.serve_forever, daemon=True).start()
    TILL = "127.0.0.1:%d" % server.server_address[1]
    main()
