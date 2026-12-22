"""Checks a log of what really happened, by the same rules."""
import collections
import csv
import datetime
import decimal
import json
import re

from .book import Book, Seat, settle

KINDS = {
    "start": "job", "done": "job", "failed": "job",
    "add": "budget", "take": "budget",
    "hold": "booking", "confirm": "booking", "cancel": "booking",
}
TIME = re.compile(r"(\d{4}-\d\d-\d\d)[ T](\d\d:\d\d(?::\d\d)?)(?:[.,](\d+))?\s*(?:(Z)|([+-])(\d\d):?(\d\d)?)?", re.IGNORECASE)

Finding = collections.namedtuple("Finding", "key text lines")


class LogError(ValueError):
    """The log itself can't be read. Nothing is skipped, since the line may be the one that matters."""


class LogReport(collections.namedtuple("LogReport", "events keys findings unclear proved")):
    """What a log says. `findings` are certain, if the log is right. `unclear` is what a crash explains as well."""

    def __str__(self):
        judge = "the proved core" if self.proved else "the plain model (tested against the proved core)"
        found = f"{len(self.findings)} broken" if self.findings else "all fine"
        lines = [f"{self.events} events about {self.keys} keys: {found}, says {judge}."]
        for title, some in (("", self.findings), ("Started again, though the log has no end of the try before. It crashed, or"
                                                  " both ran at once:", self.unclear)):
            if some:
                lines += ["", title] if title else [""]
                lines += [f"  {f.key}: {f.text} ({'line' if len(f.lines) == 1 else 'lines'} {', '.join(map(str, f.lines))})"
                          for f in some]
        return "\n".join(lines)


class _Event:
    def __init__(self, line, fields):
        self.line = line
        fields = {name: value for name, value in fields.items() if value is not None and value != ""}
        self.name = fields.get("event")
        if not isinstance(self.name, str) or self.name not in KINDS:
            raise LogError(f"line {line}: `event` is one of {', '.join(KINDS)}, and not {self.name!r}")
        self.key, self.by, self.id = (self._text(fields, name) for name in ("key", "by", "id"))
        if self.key is None:
            raise LogError(f"line {line}: there is no `key`, which says what this is about")
        self.at, self.until = (self._time(fields, name) for name in ("at", "until"))
        self.amount = self._amount(fields) if KINDS[self.name] == "budget" else None
        if KINDS[self.name] == "booking" and self.by is None:
            raise LogError(f"line {line}: there is no `by`, which says who has it")
        if self.name == "hold" and (self.at is None or self.until is None):
            raise LogError(f"line {line}: a `hold` needs `at` and `until`")
        if self.name == "hold" and self.until < self.at:
            raise LogError(f"line {line}: this `hold` ends before it begins")

    def _text(self, fields, name):
        value = fields.get(name)
        if isinstance(value, (dict, list, bool)):
            raise LogError(f"line {self.line}: `{name}` is a text or a number, and not {value!r}")
        return None if value is None else str(value)

    def _number(self, name, value):
        try:
            number = decimal.Decimal(str(value).strip())
        except decimal.InvalidOperation:
            number = None
        if isinstance(value, bool) or number is None or not number.is_finite():
            raise LogError(f"line {self.line}: `{name}` can't be {value!r}")
        return number

    def _amount(self, fields):
        amount = self._number("amount", fields.get("amount"))
        if not 0 < amount < 2**64 or amount.as_tuple().exponent < -18:
            raise LogError(f"line {self.line}: `amount` is above zero, below 2^64, and has up to 18 decimals, unlike {amount}")
        return amount

    def _time(self, fields, name):
        value = fields.get(name)
        if value is None:
            return None
        if isinstance(value, datetime.datetime):
            value = value.isoformat()
        parts = TIME.fullmatch(value.strip()) if isinstance(value, str) else None
        if parts:
            day, clock, fraction, _, sign, hours, minutes = parts.groups()
            try:
                moment = datetime.datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=datetime.timezone.utc)
            except ValueError:
                raise LogError(f"line {self.line}: `{name}` can't be {value!r}") from None
            ahead = (int(hours) * 3600 + int(minutes or 0) * 60) * (-1 if sign == "-" else 1) if sign else 0
            number = int(moment.timestamp()) - ahead + decimal.Decimal(f"0.{fraction or 0}")
        else:
            number = self._number(name, value)
        if not 0 <= number < 10**15:
            raise LogError(f"line {self.line}: `{name}` can't be {value!r}")
        return number


def check_log(events, limit=None):
    """Checks a log of events: jobs that ran, money or stock that moved, bookings that were made.

    `events` are dicts, or pairs of a line number and a dict. Each has an `event` and a `key`, which says what it is
    about, such as the number of an order:

    - `start`, `done`, `failed`: tries of a job, with `by` if you know which worker or delivery. With `limit` no job may
      have more tries than that.
    - `add`, `take` with an `amount`: no more is taken than was added. A `take` with the same `id` twice is a mistake.
    - `hold`, `confirm`, `cancel` with `by`: one at a time has it. A `hold` also needs `at` and `until`.

    Events count in the order of the log, or by `at` if every event of a key has it. The answer is a `LogReport`.
    """
    if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or limit < 1):
        raise ValueError("`limit` is a whole number from 1")
    keys, count = collections.defaultdict(list), 0
    for count, event in enumerate(events, 1):
        line, fields = event if isinstance(event, tuple) else (count, event)
        if not isinstance(fields, dict):
            raise LogError(f"line {line}: this is no object with fields, but {str(fields)[:60]!r}")
        event = _Event(line, fields)
        keys[event.key].append(event)
    books, findings, unclear = [], [], []
    for key, mine in keys.items():
        kinds = {KINDS[event.name]: event.line for event in mine}
        if len(kinds) > 1:
            (one, first), (other, second) = list(kinds.items())[:2]
            raise LogError(f"line {max(first, second)}: {key!r} is both a {one} and a {other}. Give them keys of their own")
        if all(event.at is not None for event in mine):
            mine.sort(key=lambda event: event.at)
        kind = next(iter(kinds))
        if kind == "job":
            book = _job(key, mine, limit, findings, unclear)
        else:
            book = (_budget if kind == "budget" else _booking)(key, mine, findings)
        books.append(book)
    return LogReport(count, len(keys), findings, unclear, settle(books))


class _Try:
    def __init__(self, start):
        self.start, self.end, self.number = start, None, None


def _job(key, events, limit, findings, unclear):
    """Tells the core about each start and end.

    An end belongs to the last open start of the same `by`. If a start is open and its end comes later, whoever starts
    in between is there at the same time. If it never ends, it may have crashed, and the log can't tell.
    """
    book = Book("job", f"job {2**62 if limit is None else limit}")
    ends, open_ones = {}, []
    for event in events:
        if event.name == "start":
            ends[event] = _Try(event)
            open_ones.append(ends[event])
            continue
        ended = next((each for each in reversed(open_ones) if each.start.by == event.by), None)
        ends[event] = ended
        if ended:
            ended.end = event
            open_ones.remove(ended)

    place = {event: i for i, event in enumerate(events)}
    running, others, finished, tries, starts = None, [], None, 0, 0
    for event in events:
        one = ends[event]
        if event.name == "start":
            if running and running.end is None and not finished:  # nobody will hear of it again
                unclear.append(Finding(key, "started again", (running.start.line, event.line)))
                book.tell(f"failed {running.number}")
                running = None
            answer, starts = book.tell("next"), starts + 1
            if answer[0] == "run":
                one.number = tries = answer[1]
                running = one
            elif answer[0] == "busy":
                others.append(one)
                findings.append(Finding(key, "ran twice at once", (running.start.line, event.line)))
            elif answer[0] == "finished":
                findings.append(Finding(key, "ran again after it was done", (finished.line, event.line)))
            if answer[0] == "give_up" or limit and starts > limit and not finished:
                findings.append(Finding(key, f"ran more often than {limit} times", (event.line,)))
        elif event.name == "done":
            if not tries:  # it started before the log did
                tries = book.tell("next")[1]
            book.tell(f"done {tries}")
            running, finished = None, finished or event
        elif one and one is running:
            book.tell(f"failed {one.number}")
            running = None
            # Somebody who came in between may still be at it.
            left = next((each for each in others if each.end and place[each.end] > place[event]), None)
            if left and not finished:
                answer = book.tell("next")
                if answer[0] == "run":
                    left.number = tries = answer[1]
                    running = left
                    others.remove(left)
    return book


def _budget(key, events, findings):
    """The core `stock` with everything that is ever added. All of it is out at first, and an `add` brings some back."""
    scale = 10 ** max(0, *(-event.amount.as_tuple().exponent for event in events))
    amounts = [int(event.amount * scale) for event in events]
    everything = sum(amount for event, amount in zip(events, amounts) if event.name == "add")
    if max(everything, *amounts) >= 2**64:
        raise LogError(f"line {events[-1].line}: the amounts of {key!r} are too large to add up, or have too many decimals")
    book = Book("stock", f"stock {everything}")
    if everything:
        book.tell(f"take {everything}")
    added = taken = 0
    seen = {}
    for event, amount in zip(events, amounts):
        if event.name == "add":
            added += amount
            book.tell(f"return {amount}")
            continue
        taken += amount
        if event.id is not None:
            if event.id in seen:
                findings.append(Finding(key, f"{event.id} was taken twice", (seen[event.id], event.line)))
            seen.setdefault(event.id, event.line)
        if book.tell(f"take {amount}")[0] != "given":
            text = f"{_plain(taken, scale)} is taken, and only {_plain(added, scale)} was there"
            findings.append(Finding(key, text, (event.line,)))
    return book


def _plain(amount, scale):
    text = f"{decimal.Decimal(amount) / scale:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _booking(key, events, findings):
    if any(event.name == "hold" for event in events):
        for event in events:
            if event.at is None:
                raise LogError(f"line {event.line}: {key!r} is held for some time, so each of its events needs `at`")
    seat, last = Seat(), {}
    for event in events:
        now = event.at or 0
        if event.name == "cancel":
            seat.cancelled(event.by)
            continue
        other = seat.held(event.by, now, event.until, renews=True) if event.name == "hold" else seat.confirmed(event.by, now)
        if other:
            findings.append(Finding(key, f"{event.by} got it while it was {other}'s", (last[other], event.line)))
        else:
            last[event.by] = event.line
    return seat.book


def read(file):
    """The events of an open file: one JSON object on each line, or CSV with the names on top."""
    first = ""
    lines = iter(file)
    skipped = 0
    for first in lines:
        if first.strip():
            break
        skipped += 1
    if not first.strip():
        return
    if first.lstrip()[0] in "{[":
        yield from _json_lines(first, lines, skipped + 1)
        return
    rows = csv.DictReader(_chain(first, lines))
    try:
        if "event" not in (rows.fieldnames or ()):
            raise LogError("this is neither one JSON object on each line, nor CSV with names such as `event` and `key` on top")
        for row in rows:
            if None in row or None in row.values():
                raise LogError(f"line {rows.line_num + skipped}: this line has more or fewer fields than the first")
            yield rows.line_num + skipped, row
    except csv.Error as error:
        raise LogError(f"line {rows.line_num + skipped}: {error}") from None


def _chain(first, lines):
    yield first
    yield from lines


def _json_lines(first, lines, number):
    def constant(name):
        raise ValueError(f"{name} is no number")

    for number, line in enumerate(_chain(first, lines), number):
        if not line.strip():
            continue
        try:
            event = json.loads(line, parse_float=decimal.Decimal, parse_constant=constant)
        except (ValueError, RecursionError) as error:
            raise LogError(f"line {number}: this isn't one JSON object: {error}") from None
        yield number, event
