"""The wire between the code under test and its database or service. The checker cuts it: before a request arrives, or
after it was carried out, when only the answer is missing. The code gets the same error for both."""
import functools
import os
import random
import re
import socket
import threading

CUTS = ("unanswered", "unsent")
CHUNK = 65536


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
        self.random, self.tell = random.Random(0), lambda text: None
        self.active, self.chance, self.target = False, 0, None
        self.requests = self.count = self.cuts = 0

    def by_chance(self):
        self.active, self.chance, self.target = True, self.random.choice([0, 0.05, 0.25]), None

    def at(self, number, what):
        """Cuts this request, counted from now, and no other."""
        self.active, self.target, self.count = True, (number, what), 0

    def decide(self):
        """What happens to the request that has just begun."""
        with self.lock:
            self.requests += 1
            if not self.active:
                return None
            self.count += 1
            if self.target:
                return self.target[1] if self.count == self.target[0] else None
            return self.random.choice(CUTS) if self.random.random() < self.chance else None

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
                if cuts(data):
                    self.proxy.cutter.cut(self.proxy.address, self.fate, self.request)
                    break
                target.sendall(data)
        except OSError:
            pass
        _shut(self.client, self.server)

    def _ask(self, data):
        """A request is all that comes until the next answer."""
        if not self.asked:
            self.request, self.fate, self.asked = _words(data), self.proxy.cutter.decide(), True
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
