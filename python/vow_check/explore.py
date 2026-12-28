"""Runs a few workers on somebody's code, one line at a time, and decides who goes next, who dies and what comes twice.

Each worker is a thread, or a process if you ask for that. It stops at chosen lines of the code under test, and goes on
when the explorer says so. So only one of them runs at a time, unless one waits for a lock that another holds.
"""
import ast
import asyncio
import ctypes
import dis
import functools
import gc
import inspect
import mmap
import multiprocessing.connection
import os
import pathlib
import pickle
import queue
import random
import shutil
import signal
import struct
import sys
import tempfile
import threading
import time
import warnings

from .wire import Cutter, proxy

PATIENCE = 0.01  # seconds until a worker that says nothing counts as waiting for another one
SLOWER = 0.03  # the same for a process, which takes longer to answer
REMOTE = 0.1  # the same if there is a proxy: logging in to Postgres alone can take 20 milliseconds
DISK = 0.05  # the same if the folder of the run is on a disk, which may take tens of milliseconds to write
HUNG = 30  # seconds until it counts as hung, when nobody else is left to wait for
ROOM = 512 * 1024 * 1024  # bytes that have to be free in memory for the folders of the runs
POLLS = 300  # stops of the code under test while everybody ends, after which time passes
QUERIES = {"execute", "executemany", "executescript", "commit", "sendall"}  # what a database or its client calls in C
GIVEN_UP = 0.3  # the same after a death, since the dead one may have kept a lock that a real death would free
NAP = 2  # seconds more for those who only sleep, such as a client that waits before it asks again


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


@functools.lru_cache(maxsize=None)
def places_in(code):
    """The lines of a function, except its `def`, where nobody can be stopped."""
    lines = {line for _, line in dis.findlinestarts(code) if line}
    return frozenset((code.co_filename, line) for line in lines - {code.co_firstlineno} or lines)


def in_memory():
    """A folder in memory, if this computer has one with room. Each run makes a new database, and disks are slow at that.
    None stands for the usual place, also if TMPDIR names one."""
    try:
        if not os.environ.get("TMPDIR") and os.access("/dev/shm", os.W_OK) and shutil.disk_usage("/dev/shm").free > ROOM:
            return "/dev/shm"
    except OSError:
        pass
    return None


def lower_the_flag():
    """`stop` raises a flag for the whole program, and only a thread that takes its exception lowers it. One that waits
    for a lock never does, and in Python 3.11 every traced call then spins forever. So another thread takes one."""
    def take():
        try:
            ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(threading.get_ident()), ctypes.py_object(Stopped))
            for _ in range(1000):
                pass
        except Stopped:
            pass

    if sys.version_info[:2] == (3, 11):
        thread = threading.Thread(target=take, name="vow-check flag", daemon=True)
        thread.start()
        thread.join()


class World:
    """What outlives a worker: a clock that the explorer moves, and an empty folder for a database or files."""

    def __init__(self):
        self.now = 1_800_000_000.0
        self._folder = None
        self._seen = {}  # what the clock said to each thread
        self._cutter, self._owner = Cutter(), os.getpid()

    def clock(self):
        """Seconds, like time.time(). Let your leases use it, since the explorer moves it on by hours."""
        self._seen.setdefault(threading.current_thread(), set()).add(self.now)
        return self.now

    def sleep(self, seconds):
        """Like time.sleep(), on this clock: it waits for nothing. Pauses between retries go faster with it."""
        self.now += max(seconds, 0)

    def proxy(self, address):
        """Another address for a service at "host:port", such as your Postgres or Redis. Whoever connects there reaches
        the same service, but sometimes loses the connection: before a request arrives, or after it was carried out
        and before the answer. Call it in `make`. It returns "127.0.0.1:port", which also has a `host` and a `port`."""
        return proxy(self._cutter, address, self._owner)

    @property
    def folder(self):
        if self._folder is None:
            self._folder = pathlib.Path(tempfile.mkdtemp(prefix="vow-check-", dir=in_memory()))
        return self._folder

    @property
    def _on_disk(self):
        return self._folder is not None and not str(self._folder).startswith("/dev/shm")

    def _close(self):
        self._cutter.close()
        if self._folder is not None:
            shutil.rmtree(self._folder, ignore_errors=True)


class SharedWorld(World):
    """The same for workers that are processes: they all see one clock."""

    def __init__(self):
        self._memory = mmap.mmap(-1, 8)
        super().__init__()
        self.folder  # or each process would make one of its own

    @property
    def now(self):
        return struct.unpack("d", self._memory[:8])[0]

    @now.setter
    def now(self, value):
        self._memory[:8] = struct.pack("d", value)


class Worker:
    def __init__(self, explorer, name, action, finished, seed, traced):
        self.explorer, self.name, self.action, self.traced = explorer, name, action, traced
        self.finished = finished
        self.random, self.order, self.go = random.Random(seed), None, threading.Semaphore(0)
        self.state, self.place, self.dead, self.ending = "ready", None, False, None
        self.just_came = False  # to this line, so that its first query needs no stop of its own
        self.on_death, self.on_error = lambda: None, lambda error: None
        self.thread = threading.Thread(target=self._run, name=f"vow-check {name}", daemon=True)
        self.who = self.thread  # under this name the world notes what the clock said

    def begin(self):
        self.thread.start()

    def tell(self, order):
        self.order, self.state = order, "running"
        self.go.release()

    def awaits(self):
        """What its event loop waits for: "a timer", as in `asyncio.sleep`, "a connection", or "nothing" that can still
        come. None if it doesn't wait. The loop itself always listens to one socket of its own."""
        frame = sys._current_frames().get(self.thread.ident)
        if not frame or frame.f_globals.get("__name__") != "selectors" or not frame.f_back:
            return None
        if frame.f_back.f_locals.get("timeout", 0) is not None:
            return "a timer"
        return "a connection" if len(frame.f_locals["self"].get_map() or ()) > 1 else "nothing"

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
                result = asyncio.run(result)
            if self.finished:
                self.finished(result)
        except (Crash, Stopped):
            pass
        except BaseException as error:  # the code under test may raise what it likes: its job just isn't done
            if isinstance(error, RuntimeError) and "different" in str(error) and "loop" in str(error):
                self.explorer.other_loop = error
            self.on_error(error)
        finally:
            sys.settrace(None)
            sys.setprofile(None)
            self.action = self.finished = None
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
        self.explorer.places |= places_in(frame.f_code)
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
            self.explorer.stopped.add(self.place)
            self._say("paused")
            self._wait()
            self.ending = {"stop": Stopped, "die": Crash}.get(self.order)
        if self.ending and now:
            if self.ending is Crash and not self.dead:
                self.explorer.died = True
                self.on_death()
            self.dead = True
            raise self.ending


class Process(Worker):
    """A worker that is a process, and dies by a real `kill -9`: no `finally` runs, and what it kept in memory is gone."""

    def begin(self):
        self.who = self
        self.pipe, child = multiprocessing.connection.Pipe()
        for stream in (sys.stdout, sys.stderr):
            if stream:
                stream.flush()  # or the child would print it once more
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)  # about threads: only those of a proxy, which the child has no use for
            self.pid = os.fork()
        if not self.pid:
            self._live(child)
        child.close()
        try:
            os.setpgid(self.pid, self.pid)  # the child does it too, whoever comes first
        except OSError:
            pass

    def tell(self, order):
        self.order = order
        if order == "go":
            self.state = "running"
            try:
                self.pipe.send((self.explorer.stops, self.explorer.salt))
            except OSError:
                pass  # it is gone, which `hear` finds out
            return
        self.kill()
        if order == "die":
            self.dead = True
            self.on_death()

    def kill(self):
        """Ends it, and the programs that it started. Says how it ended."""
        self.state = "ended"
        self.pipe.close()
        try:
            os.killpg(self.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            return os.waitstatus_to_exitcode(os.waitpid(self.pid, 0)[1])
        except ChildProcessError:
            return None  # somebody else asked first

    def hear(self):
        """Takes in what the process says."""
        try:
            state, self.place, files, places, seen, result, error = self.pipe.recv()
        except (EOFError, OSError):
            code = self.kill()
            how = f"signal {-code}" if code and code < 0 else f"exit code {code}"
            self.on_error(_error("ProcessEnded", f"the process ended by itself, with {how}", False))
            return
        self.explorer.files |= files
        self.explorer.places |= places
        if state == "paused":
            self.explorer.stopped.add(self.place)
        if seen:
            self.explorer.world._seen.setdefault(self, set()).update(seen)
        self.state = state
        if state == "ended":
            self.kill()
            if error:
                self.on_error(_error(*error))
            elif self.finished:
                self.finished(pickle.loads(result))

    # The rest of this class runs in the process.
    def _live(self, pipe):
        try:
            os.setpgid(0, 0)
            for worker in (self, *self.explorer.live):
                worker.pipe.close()  # or they wouldn't notice the end of the parent
            self.pipe, self.thread = pipe, threading.current_thread()
            asyncio._set_running_loop(None)  # the parent's, if the test itself is async
            self.explorer.world._seen.clear()
            self.explorer.files.clear()
            self.explorer.places.clear()
            self._wait()
            result = error = None
            try:
                if self.traced:
                    sys.setprofile(self._query)
                    sys.settrace(self._trace)
                result = self.action(self)
                if inspect.iscoroutine(result):
                    result = asyncio.run(result)
                sys.settrace(None)
                sys.setprofile(None)
                result = pickle.dumps(result if self.finished else None)
            except BaseException as raised:
                sys.settrace(None)
                sys.setprofile(None)
                result, error = None, (type(raised).__name__, str(raised), isinstance(raised, AssertionError))
            for stream in (sys.stdout, sys.stderr):
                if stream:
                    stream.flush()
            self._say("ended", result, error)
        finally:
            os._exit(0)  # never back into the test

    def _say(self, state, result=None, error=None):
        seen = self.explorer.world._seen
        self.pipe.send((state, self.place, self.explorer.files, self.explorer.places,
                        set().union(*list(seen.values())), result, error))
        self.explorer.places.clear()
        seen.clear()

    def _wait(self):
        try:
            self.explorer.stops, self.explorer.salt = self.pipe.recv()
        except (EOFError, OSError):
            os._exit(1)  # the test is over, or was killed

    def pause(self, now=True):
        if threading.current_thread() is self.thread:
            self._say("paused")
            self._wait()


def _error(name, text, asserted):
    """An error of another process. The real one may hold what can't travel, such as a connection."""
    return type(name, (AssertionError if asserted else Exception,), {})(text)


class Explorer:
    """One run, which its seed decides."""

    def __init__(self, seed, world, watched, workers):
        self.processes = isinstance(world, SharedWorld)
        self.random, self.world, self.watched, self.limit = random.Random(seed), world, watched, workers
        self.stops = self.random.choice([0.05, 0.2, 0.5])
        self.news, self.live, self.count = queue.Queue(), [], 0
        self.lock, self.events, self.last, self.died, self.files = threading.Lock(), [], None, False, set()
        self.places, self.stopped = set(), set()  # the lines of the functions that workers came to, and where they were stopped
        self.other_loop = None
        self.hot, self.salt = {}, None  # with a salt, this run stops at some lines each time that somebody comes there
        self.turn, self.moved = None, None  # the turn of a run that is up to chance, and who came or went on in it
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

    def cut(self, text):
        """Notes that a connection was cut, and whose it was if only one worker can have asked. A proxy calls it from a
        thread of its own."""
        running = [worker for worker in self.live if worker.state == "running"]
        if len(running) == 1:
            self.events.append((running[0].name, text, None if self.processes else running[0].place))
        else:
            self.events.append((None, f"somebody {text}", None))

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

    def start(self, action, finished=None, traced=True):
        """A new worker, who begins when somebody resumes it. `finished` gets what the action returns, and runs here
        even if the worker is another process."""
        self.count += 1
        kind = Process if self.processes else Worker
        worker = kind(self, f"worker {self.count}", action, finished, self.random.random(), traced)
        worker.born, self.moved = self.turn, worker
        worker.begin()
        self.live.append(worker)
        return worker

    def resume(self, worker, order="go"):
        """Lets it run to its next stop, or until it seems to wait for somebody else."""
        if order != "stop":
            self._switch(worker)
        self.moved = worker
        worker.tell(order)
        patience = REMOTE if self.world._cutter.proxies else SLOWER if self.processes else PATIENCE
        self._listen(worker, max(patience, DISK) if self.world._on_disk else patience)

    def _listen(self, worker, patience):
        end = time.monotonic() + patience
        while worker.state == "running":
            left = max(end - time.monotonic(), 0.0001)
            if self.processes:
                those = {each.pipe: each for each in self.live if each.state == "running"}
                heard = multiprocessing.connection.wait(those, left)
                for pipe in heard:
                    those[pipe].hear()
                if not heard:
                    break
                continue
            try:
                self.news.get(timeout=left)
            except queue.Empty:
                break
        self.live = [each for each in self.live if each.state != "ended"]
        if self.other_loop and worker.order != "stop":
            self.died = True  # nobody frees what the others wait for, so don't wait for them long
            raise RuntimeError(OWN_LOOP + f"It said: {self.other_loop}")

    def waiting(self):
        return [worker for worker in self.live if worker.state in ("ready", "paused")]

    def _hung(self):
        return GIVEN_UP if self.died and not self.processes else HUNG

    def wait(self):
        """Gives those who wait for each other some time."""
        running = [worker for worker in self.live if worker.state == "running"]
        if running:
            self._listen(running[0], PATIENCE)

    def finish(self, order="go", until=lambda: False):
        """Lets everybody end. Code that polls for a lease of a dead worker gets an hour of the clock at each of its
        later stops, so that the lease ends. Code that still doesn't end then runs without stops, and hangs if that takes
        too long. No connection is cut any more."""
        self.world._cutter.active = False
        if self.processes and order == "stop":
            for worker in self.live:
                worker.tell("stop")
            self.live = []
            return
        quiet, turns, told = time.monotonic() + self._hung(), 0, set()
        while self.live and not until():
            ready = sorted(self.waiting(), key=lambda worker: worker not in self.at_work)
            if ready:
                turns += 1
                if turns > 2 * POLLS:
                    self.stops, self.salt = 0, None  # it may just be long, so let it run: only a clock tells it from a hang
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
                if told:
                    lower_the_flag()
                if time.monotonic() > quiet and self.live and not self.waiting():
                    if order == "stop":
                        return
                    awaited = {worker.awaits() for worker in self.live}
                    if "a timer" in awaited and time.monotonic() < quiet + NAP:
                        continue
                    if "nothing" in awaited:
                        self.died = True
                        raise RuntimeError(OWN_LOOP + "One of them awaits something that never came")
                    self.died = True  # so nobody waits as long for them again
                    raise Hung(self.live[0].place)
