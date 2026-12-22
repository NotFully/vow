"""Runs a few workers on somebody's code, one line at a time, and decides who goes next, who dies and what comes twice.

Each worker is a thread. It stops at chosen lines of the code under test, and goes on when the explorer says so. So
only one of them runs at a time, unless one waits for a lock that another holds.
"""
import ast
import asyncio
import ctypes
import functools
import gc
import inspect
import os
import pathlib
import queue
import random
import shutil
import sys
import tempfile
import threading
import time

PATIENCE = 0.01  # seconds until a worker that says nothing counts as waiting for another one
HUNG = 30  # seconds until it counts as hung, when nobody else is left to wait for
ROOM = 512 * 1024 * 1024  # bytes that have to be free in memory for the folders of the runs
POLLS = 300  # stops of the code under test while everybody ends, after which time passes
QUERIES = {"execute", "executemany", "executescript", "commit", "sendall"}  # what a database or its client calls in C
GIVEN_UP = 0.3  # the same after a death, since the dead one may have kept a lock that a real death would free


class Crash(BaseException):
    """The worker dies here. `except Exception` doesn't catch it, but `finally` still runs, or a lock of this process
    would stay locked."""


class Stopped(BaseException):
    """The run is over, so this worker has to end."""


class Hung(Exception):
    pass


OWN_LOOP = ("each async worker has an event loop of its own here, as in a process of its own. So they can't share an"
            " asyncio.Lock, a connection or a pool: make those inside the call. ")


def where_from(watch):
    """Says whether a file belongs to the code under test: the given modules, or else whatever is under the current folder."""
    if watch is not None:
        files, folders = set(), []
        for module in watch:
            if hasattr(module, "__path__"):  # a package: every file in it
                folders += [os.path.abspath(folder) + os.sep for folder in module.__path__]
            else:
                files.add(os.path.abspath(inspect.getsourcefile(module)))
        return lambda file: not file.startswith("<") and (
            os.path.abspath(file) in files or os.path.abspath(file).startswith(tuple(folders))
        )
    here, mine = os.path.abspath(os.getcwd()) + os.sep, os.path.dirname(os.path.abspath(__file__)) + os.sep
    outside = ("site-packages", "dist-packages", f"{os.sep}lib{os.sep}python")

    def watched(file):
        if file.startswith("<"):
            return False  # <frozen os>, <string>: Python's own code, or code made by exec
        file = os.path.abspath(file)
        return file.startswith(here) and not file.startswith(mine) and not any(part in file for part in outside)

    return watched


@functools.lru_cache(maxsize=None)
def headers_of_with(file):
    """The lines of `with ...:`. Python comes back to them to leave the block, and an exception that a tracer raises
    just then would skip the leaving. A lock would stay locked, which the death of a real process doesn't do."""
    try:
        with open(file, encoding="utf-8") as source:
            tree = ast.parse(source.read())
    except (OSError, SyntaxError, ValueError):
        return frozenset()
    found = [node for node in ast.walk(tree) if isinstance(node, (ast.With, ast.AsyncWith))]
    return frozenset(line for node in found for line in range(node.lineno, max(node.body[0].lineno, node.lineno + 1)))


def in_memory():
    """A folder in memory, if this computer has one with room. Each run makes a new database, and disks are slow at that.
    None stands for the usual place, also if TMPDIR names one."""
    try:
        if not os.environ.get("TMPDIR") and os.access("/dev/shm", os.W_OK) and shutil.disk_usage("/dev/shm").free > ROOM:
            return "/dev/shm"
    except OSError:
        pass
    return None


class World:
    """What outlives a worker: a clock that the explorer moves, and an empty folder for a database or files."""

    def __init__(self):
        self.now = 1_800_000_000.0
        self._folder = None
        self._seen = {}  # what the clock said to each thread

    def clock(self):
        """Seconds, like time.time(). Let your leases use it, since the explorer moves it on by hours."""
        self._seen.setdefault(threading.current_thread(), set()).add(self.now)
        return self.now

    def sleep(self, seconds):
        """Like time.sleep(), on this clock: it waits for nothing. Pauses between retries go faster with it."""
        self.now += max(seconds, 0)

    @property
    def folder(self):
        if self._folder is None:
            self._folder = pathlib.Path(tempfile.mkdtemp(prefix="vow-check-", dir=in_memory()))
        return self._folder

    def _close(self):
        if self._folder is not None:
            shutil.rmtree(self._folder, ignore_errors=True)


class Worker:
    def __init__(self, explorer, name, action, seed, traced):
        self.explorer, self.name, self.action, self.traced = explorer, name, action, traced
        self.random, self.order, self.go = random.Random(seed), None, threading.Semaphore(0)
        self.state, self.place, self.dead, self.ending = "ready", None, False, None
        self.just_came = False  # to this line, so that its first query needs no stop of its own
        self.on_death, self.on_error = lambda: None, lambda error: None
        self.thread = threading.Thread(target=self._run, name=f"vow-check {name}", daemon=True)

    def awaits(self):
        """Whether its event loop has nothing to do but wait."""
        frame = sys._current_frames().get(self.thread.ident)
        return bool(frame) and frame.f_globals.get("__name__") == "selectors"

    # The rest of this class runs in the worker's own thread.
    def _run(self):
        self._wait()
        try:
            if self.order == "stop":
                raise Stopped
            if self.traced:
                sys.setprofile(self._query)
                sys.settrace(self._trace)
            result = self.action(self)
            if inspect.iscoroutine(result):
                asyncio.run(result)
        except (Crash, Stopped):
            pass
        except BaseException as error:  # the code under test may raise what it likes: its job just isn't done
            if isinstance(error, RuntimeError) and "different" in str(error) and "loop" in str(error):
                self.explorer.other_loop = error
            self.on_error(error)
        finally:
            sys.settrace(None)
            sys.setprofile(None)
            self.action = None
            if self.dead:
                gc.collect()  # closes what the dead worker had open, such as a transaction, as the death of a process does
            self._say("ended")

    def stop(self):
        """Ends a loop that never stops by itself. Whoever waits for a lock ends when it gets it."""
        ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(self.thread.ident), ctypes.py_object(Stopped))

    def _say(self, state):
        self.state = state
        self.explorer.news.put(self)

    def _wait(self):
        self.go.acquire()

    def _trace(self, frame, event, _argument):
        if self.dead or not self.explorer.watched(frame.f_code.co_filename):
            return None
        return self._line

    def _line(self, frame, event, _argument):
        if self.dead:
            return None  # `finally` may free its locks in peace
        if event == "line":
            self.place = file, line = frame.f_code.co_filename, frame.f_lineno
            self.explorer.files.add(file)
            self.just_came = True
            if self.ending or self.random.random() < self.explorer.stops or self.explorer.is_hot(line):
                self.pause(now=line not in headers_of_with(file))
        return self._line

    def _query(self, _frame, event, function):
        """Stops before a query in the middle of a line, such as the second one that an ORM sends. A worker that has to
        die does so before the query, or half of the time at its next line, since the library may hold a lock."""
        if event == "c_call" and getattr(function, "__name__", None) in QUERIES and self.place and not self.dead:
            first, self.just_came = self.just_came, False
            if not first and not self.ending and self.random.random() < self.explorer.stops:
                self.pause(now=self.random.random() < 0.5)

    def pause(self, now=True):
        """Lets the explorer decide what happens next. If the worker can't die `now`, it does so at its next line.
        A thread that your code starts never stops: only the worker's own thread can wait for the explorer."""
        if threading.current_thread() is not self.thread:
            if self.dead:
                raise Crash
            return
        if not self.ending:
            self._say("paused")
            self._wait()
            self.ending = {"stop": Stopped, "die": Crash}.get(self.order)
        if self.ending and now:
            if self.ending is Crash and not self.dead:
                self.explorer.died = True
                self.on_death()
            self.dead = True
            raise self.ending


class Explorer:
    """One run, which its seed decides."""

    def __init__(self, seed, world, watched, workers):
        self.random, self.world, self.watched, self.limit = random.Random(seed), world, watched, workers
        self.stops = self.random.choice([0.05, 0.2, 0.5])
        self.news, self.live, self.count = queue.Queue(), [], 0
        self.lock, self.events, self.last, self.died, self.files = threading.Lock(), [], None, False, set()
        self.other_loop = None
        self.hot, self.salt = {}, None  # with a salt, this run stops at some lines each time that somebody comes there
        self.at_work = set()  # those who are inside the work: they go first, and the clock waits for them

    def is_hot(self, line):
        """Bugs hide between two certain lines, so in some runs a few lines are always a place to stand still for long."""
        if self.salt is None:
            return False
        if line not in self.hot:
            self.hot[line] = random.Random(f"{self.salt} {line}").random() < 0.15
        return self.hot[line]

    def note(self, worker, text):
        self.events.append((worker.name if worker else None, text, worker.place if worker else None))

    def calling(self, otherwise):
        """The worker whose thread this is. Code under test often puts its fake into a global, where others find it."""
        me = threading.current_thread()
        return next((worker for worker in self.live if worker.thread is me), otherwise)

    def _switch(self, worker):
        """Notes where the one before was left standing, if it still is and that is news."""
        before, self.last = self.last, worker
        if before and before is not worker and before in self.live and before.place and before.state != "ready":
            mine = [event for event in self.events if event[0] == before.name]
            if not mine or mine[-1][2] != before.place:
                self.note(before, "stands still")

    def start(self, action, traced=True):
        self.count += 1
        worker = Worker(self, f"worker {self.count}", action, self.random.random(), traced)
        self.live.append(worker)
        worker.thread.start()
        return worker

    def resume(self, worker, order="go"):
        """Lets it run to its next stop, or until it seems to wait for somebody else."""
        if order != "stop":
            self._switch(worker)
        worker.order, worker.state = order, "running"
        worker.go.release()
        self._listen(worker, PATIENCE)

    def _listen(self, worker, patience):
        end = time.monotonic() + patience
        while worker.state == "running":
            try:
                self.news.get(timeout=max(end - time.monotonic(), 0.0001))
            except queue.Empty:
                break
        self.live = [each for each in self.live if each.state != "ended"]
        if self.other_loop and worker.order != "stop":
            self.died = True  # nobody frees what the others wait for, so don't wait for them long
            raise RuntimeError(OWN_LOOP + f"It said: {self.other_loop}")

    def waiting(self):
        return [worker for worker in self.live if worker.state in ("ready", "paused")]

    def _hung(self):
        return GIVEN_UP if self.died else HUNG

    def wait(self):
        """Gives those who wait for each other some time."""
        self._listen(self.live[0], PATIENCE)

    def finish(self, order="go", until=lambda: False):
        """Lets everybody end. Code that polls for a lease of a dead worker gets an hour of the clock at each of its
        later stops, so that the lease ends; code that still doesn't end hangs."""
        quiet, turns, told = time.monotonic() + self._hung(), 0, set()
        while self.live and not until():
            ready = sorted(self.waiting(), key=lambda worker: worker not in self.at_work)
            if ready:
                turns += 1
                if turns > 2 * POLLS:
                    self.died = True
                    raise Hung(ready[0].place)
                if turns > POLLS and not self.at_work & set(self.live):
                    self.world.now += 3600
                self.resume(ready[0], order)
                quiet = time.monotonic() + self._hung()
            else:
                self.wait()
                for worker in self.live if order == "stop" else ():
                    if worker.state == "running" and worker not in told:
                        told.add(worker)
                        worker.stop()
                if time.monotonic() > quiet:
                    if order == "stop":
                        return
                    if any(worker.awaits() for worker in self.live):
                        self.died = True
                        raise RuntimeError(OWN_LOOP + "One of them awaits something that never came")
                    self.died = True  # so nobody waits as long for them again
                    raise Hung(self.live[0].place)
