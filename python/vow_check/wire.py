"""The wire between the code under test and its database or service. The checker cuts it: before a request arrives, or
after it was carried out, when only the answer is missing. The code gets the same error for both."""
import collections
import functools
import os
import random
import re
import select
import socket
import threading

CUTS = ("unanswered", "unsent")
CHUNK = 65536
QUIET = 0.002  # a client that sends nothing for so long has finished its request
GOODBYES = (b"X\0\0\0\4", b"\1\0\0\0\1")  # the last words to Postgres and to MySQL, which nobody answers


class Address(str):
    """`host:port` of a proxy, for a URL. `host` and `port` are there for clients that take them apart."""

    @property
    def host(self):
        return self.rpartition(":")[0]

    @property
    def port(self):
        return int(self.rpartition(":")[2])


class Cutter:
    """Decides which requests of one run lose their connection. It rests unless workers are at work."""

    def __init__(self):
        self.lock, self.proxies = threading.Lock(), []
        self.seed, self.seen, self.tell = 0, collections.Counter(), lambda text: None
        self.active, self.chance, self.target = False, 0, None
        self.requests = self.count = self.cuts = 0

    def by_chance(self):
        self.active, self.chance, self.target = True, random.Random(f"{self.seed}").choice([0, 0.05, 0.25]), None

    def at(self, number, what):
        """Cuts this request, counted from now, and no other."""
        self.active, self.target, self.count = True, (number, what), 0

    def decide(self, request):
        """What happens to the request that has just begun. Chance goes by its text and by how often that came before,
        and not by the number of all requests: clients that send a few at once make it one or two, as time will have it."""
        with self.lock:
            self.requests += 1
            if not self.active:
                return None
            self.count += 1
            if self.target:
                return self.target[1] if self.count == self.target[0] else None
            text = re.sub(r"\d+", "", request)  # clients count their statements
            self.seen[text] += 1
            r = random.Random(f"{self.seed} {text} {self.seen[text]}")
            return r.choice(CUTS) if r.random() < self.chance else None

    def cut(self, address, fate, request):
        with self.lock:
            self.cuts += 1
        self.tell(f"loses the connection to {address}, " + (
            f"and {request} never arrives" if fate == "unsent" else f"when {request} is done but not yet answered"))

    def close(self):
        for proxy in self.proxies:
            proxy.close()


@functools.lru_cache(maxsize=None)
def _where(address):
    """The family and the address of a socket, once somebody answers there."""
    host, _, port = address.rpartition(":")
    if not host or not port.isdigit():
        raise ValueError(f"a proxy needs an address such as 'localhost:5432', and not {address!r}")
    error = None
    for family, kind, _, _, where in socket.getaddrinfo(host.strip("[]"), int(port), type=socket.SOCK_STREAM):
        with socket.socket(family, kind) as probe:
            probe.settimeout(5)
            try:
                probe.connect(where)
                return family, where
            except OSError as raised:
                error = raised
    raise ConnectionError(f"nobody answers at {address}: {error}")


def _words(data):
    """How the story calls a request: the beginning of its text, such as `COMMIT`, `INCR` or `POST /pay HTTP/1.1`."""
    if data[:2] == b"p\0" or data[4:8] == b"\0\3\0\0" or data[:1] in b"\x14\x15\x16\x17":
        # Postgres: a password, or the first words of a connection. Or TLS.
        return "a request"
    found = re.search(rb"[A-Za-z][ -~]{2,}", data[5:] if data[:2] == b"Q\0" else data)
    if not found:
        return "a request"
    text = found[0].decode("ascii")
    return f"`{text[:57] + '...' if len(text) > 60 else text}`"


def _whole(data):
    """Whether these are whole messages of Postgres, after which the client can only wait for the answer. All else, and
    a pipeline in pieces, is for `QUIET` to tell."""
    if data in GOODBYES:
        return True
    if data[:1] == b"\0":  # the first words of a connection, or a question about encryption
        return data[4:6] in (b"\0\3", b"\4\xd2") and int.from_bytes(data[:4], "big") == len(data)
    at, kinds = 0, b""
    while at < len(data):
        size = int.from_bytes(data[at + 1:at + 5], "big")
        if data[at] not in b"BCDEFHPQSp" or size < 4:
            return False
        kinds += data[at:at + 1]
        at += 1 + size
    return at == len(data) and (kinds in (b"Q", b"p") or len(kinds) > 1 and kinds.find(b"S") == len(kinds) - 1)


def _shut(*ends):
    """Ends the connection for good, also if a forked process has a copy of the socket."""
    for end in ends:
        try:
            end.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


class _Link:
    """One connection, with a thread for each direction."""

    def __init__(self, proxy, client, server):
        self.proxy, self.client, self.server = proxy, client, server
        self.asked, self.fate, self.request = False, None, None
        for end in (client, server):
            end.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.back = threading.Thread(target=self._pass, args=(server, client, self._answer), name="vow-check wire", daemon=True)
        self.there = threading.Thread(target=self._both, name="vow-check wire", daemon=True)
        self.there.start()

    def _both(self):
        self.back.start()
        self._pass(self.client, self.server, self._ask)
        self.back.join()
        self.client.close()
        self.server.close()

    def _pass(self, source, target, cuts):
        try:
            while True:
                data = source.recv(CHUNK)
                if not data:
                    target.shutdown(socket.SHUT_WR)
                    return
                if source is self.client and not self.asked and not _whole(data):
                    data += self._rest()
                if cuts(data):
                    self.proxy.cutter.cut(self.proxy.address, self.fate, self.request)
                    break
                target.sendall(data)
        except OSError:
            pass
        _shut(self.client, self.server)

    def _rest(self):
        """What the client sends right after. Were the first part answered before the next one came, they would count as
        two requests, and otherwise as one, so that a seed would not mean the same run every time."""
        rest = b""
        while len(rest) < CHUNK and select.select([self.client], [], [], QUIET)[0]:
            more = self.client.recv(CHUNK)
            if not more:
                break  # the next `recv` says so again
            rest += more
        return rest

    def _ask(self, data):
        """A request is all that comes until the next answer. A goodbye isn't one: it may come late, when the requests
        of the next worker are already counted, and then a seed would not mean the same run every time."""
        if not self.asked and data in GOODBYES:
            return False
        if not self.asked:
            self.request = _words(data)
            self.fate, self.asked = self.proxy.cutter.decide(self.request), True
        return self.fate == "unsent"

    def _answer(self, _data):
        lost, self.asked = self.asked and self.fate == "unanswered", False
        return lost


class Proxy:
    def __init__(self, address, cutter):
        self.family, self.where = _where(address)
        self.address, self.cutter, self.links, self.closed = address, cutter, [], False
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.here = Address("127.0.0.1:%d" % self.listener.getsockname()[1])
        self.thread = threading.Thread(target=self._accept, name="vow-check wire", daemon=True)
        self.thread.start()

    def _accept(self):
        while True:
            client, _ = self.listener.accept()
            if self.closed:
                client.close()
                return
            server = socket.socket(self.family, socket.SOCK_STREAM)
            try:
                server.connect(self.where)
                self.links.append(_Link(self, client, server))
            except OSError:
                client.close()
                server.close()

    def close(self):
        self.closed = True
        socket.create_connection((self.here.host, self.here.port)).close()  # wakes the thread that accepts
        self.thread.join()
        self.listener.close()
        for link in self.links:
            _shut(link.client, link.server)
        for link in self.links:
            link.there.join()


def proxy(cutter, address, owner):
    if os.getpid() != owner:
        raise RuntimeError("call `world.proxy` in `make`, and not in a worker")
    made = Proxy(address, cutter)
    cutter.proxies.append(made)
    return made.here
