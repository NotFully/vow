#!/usr/bin/env python3
"""Checks what `vow-check log` says about logs, also about every short log of a job and of a booking."""
import io
import itertools
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
PYTHON = Path(__file__).resolve().parent.parent / "python"
sys.path.insert(0, str(PYTHON))
from vow_check import LogError, check_log  # noqa: E402
from vow_check.log import read  # noqa: E402


def texts(events, limit=None):
    return [finding.text for finding in check_log(events, limit).findings]


def say(events, *expected, limit=None, unclear=0):
    report = check_log(events, limit)
    assert [finding.text for finding in report.findings] == list(expected), (events, report)
    assert len(report.unclear) == unclear, (events, report)


def job(*steps):
    return [dict(zip(("event", "by"), step.split()), key="job") for step in steps]


def money(*steps):
    return [dict(zip(("event", "amount", "id"), step.split()), key="payment") for step in steps]


def seat(*steps):
    return [dict(zip(("event", "by", "at", "until"), step.split()), key="seat") for step in steps]


def by_hand():
    twice, again = "ran twice at once", "ran again after it was done"
    say(job("start", "done"))
    say(job("start", "failed", "start", "done"))
    say(job("start", "done", "start"), again)
    say(job("start a", "start b", "done a", "done b"), twice)
    say(job("start a", "start b", "done b"), unclear=1)  # a may have died
    say(job("start", "start", "done"), unclear=1)
    say(job("start", "start", "done", "done"), twice)
    say(job("start a", "start b", "failed a", "start c", "failed b", "done c"), twice, twice)
    say(job("start a", "start b", "done b", "start c"), again, unclear=1)
    say(job("done"))  # the log may begin in the middle
    say(job("done", "start"), again)
    say(job("failed", "start", "done"))
    say(job("start", "failed", "start", "failed", "start"), "ran more often than 2 times", limit=2)
    say(job("start", "failed", "start", "done"), limit=2)

    say(job("start a", "start b", "failed b", "failed a", "start c"), "ran twice at once", "ran more often than 2 times", limit=2)

    say(money("add 100", "take 60", "take 40"))
    say(money("add 100", "take 60", "take 50"), "110 is taken, and only 100 was there")
    say(money("take 1"), "1 is taken, and only 0 was there")
    say(money("add 0.3", "take 0.1", "take 0.2"))
    say([{"event": e, "key": 1, "amount": a} for e, a in (("add", 0.3), ("take", 0.1), ("take", 0.2))])
    say(money("add 10.50", "take 10.51"), "10.51 is taken, and only 10.5 was there")
    say(money("add 100", "take 10 refund-1", "take 10 refund-1"), "refund-1 was taken twice")
    say(money("add 5", "take 5", "add 5", "take 5"))

    say(seat("hold ann 0 10", "hold bob 10 20", "confirm bob 15"))
    say(seat("hold ann 0 10", "hold bob 9 20"), "bob got it while it was ann's")
    say(seat("hold ann 0 10", "cancel ann 5", "hold bob 6 20"))
    say(seat("hold ann 0 10", "confirm ann 12"))
    say(seat("hold ann 0 10", "hold bob 11 20", "confirm ann 12"), "ann got it while it was bob's")
    say(seat("hold bob 11 20", "hold ann 0 10"))  # sorted by `at`
    say(seat("confirm ann", "confirm bob"), "bob got it while it was ann's")
    say(seat("confirm ann", "cancel ann", "confirm bob"))
    zones = [("ann", "2026-01-01 10:00:00.5+00", "2026-01-01T11:00:00Z"), ("bob", "2026-01-01 14:00:00+03:00", "2026-01-01T12:00:00")]
    say([{"event": "hold", "key": "s", "by": who, "at": at, "until": until} for who, at, until in zones])


def every_short_job():
    """Compares with the definition, written down as directly as possible."""
    steps, wrong, events = [(e, by) for e in ("start", "done", "failed") for by in "ab"], {}, []
    for size in range(1, 7):
        for log in itertools.product(steps, repeat=size):
            opened, spans, fits = {}, [], True
            for i, (event, by) in enumerate(log):
                if event == "start":
                    fits = fits and by not in opened
                    opened[by] = i
                elif by in opened:
                    spans.append((opened.pop(by), i))
                else:
                    fits = False
            if not fits:
                continue
            bad = set()
            for i, (event, _) in enumerate(log):
                if event == "start" and (any(a < i < b for a, b in spans) or any(e == "done" for e, _ in log[:i])):
                    bad.add(i + 1)
            wrong[str(log)] = bad
            events += [(i, {"key": str(log), "event": e, "by": by}) for i, (e, by) in enumerate(log, 1)]
    return compare(events, wrong)


def compare(events, wrong, first=False):
    found = {log: set() for log in wrong}
    for finding in check_log(events).findings:
        if not (first and found[finding.key]):
            found[finding.key].add(finding.lines[-1])
    for log in wrong:
        assert found[log] == wrong[log], (log, found[log], wrong[log])
    return len(wrong)


def every_short_booking():
    """Each customer has it from a yes to its end, or for good, and nobody else may get it then."""
    steps, wrong, events = [("hold", who, long) for who in "ab" for long in (1, 3)], {}, []
    steps += [(event, who, 0) for event in ("confirm", "cancel") for who in "ab"]
    for size in range(1, 6):
        for log in itertools.product(steps, repeat=size):
            has, bad = {"a": 0, "b": 0}, set()
            for now, (event, who, long) in enumerate(log, 1):
                if event == "cancel":
                    has[who] = 0
                    continue
                if has["b" if who == "a" else "a"] > now:
                    bad = {now}
                    break  # what the core thinks after a mistake is another matter
                has[who] = max(has[who], now + long if event == "hold" else 99)
            wrong[str(log)] = bad
            events += [(i, {"key": str(log), "event": e, "by": w, "at": i, "until": i + n}) for i, (e, w, n) in enumerate(log, 1)]
    return compare(events, wrong, first=True)


def bad_input():
    for text in (
        '{"event": "start"}', '{"event": "started", "key": 1}', '{"key": 1}', "{", "[1]", '{"event":"add","key":1,"amount":NaN}',
        '{"event":"add","key":1,"amount":1e999999999}', '{"event":"add","key":1,"amount":-1}', '{"event":"add","key":1}',
        '{"event":"add","key":1,"amount":true}', '{"event":"hold","key":1,"by":2,"at":"soon","until":3}', '{"event":"hold","key":1,"by":2,"at":5,"until":3}',
        '{"event":"hold","key":1,"by":2,"at":1}', '{"event":"confirm","key":1}', '{"event":["add"],"key":1}',
        '{"event":"start","key":1}\n{"event":"take","key":1,"amount":1}', '{"event":"start","key":{}}',
        '{"event":"start","key":1}\nnull', "hello", "key,by\n1,2", "event,key\nstart", "event,key\nstart,1,2",
        '{"event":"hold","key":1,"by":2,"at":1,"until":2}\n{"event":"confirm","key":1,"by":2}',
        '{"event":"add","key":1,"amount":18446744073709551615}\n{"event":"add","key":1,"amount":1}',
    ):
        try:
            report = check_log(read(io.StringIO(text)))
        except LogError:
            continue
        raise AssertionError(f"{text!r} was read as {report}")


def command():
    def run(text, *options, file="-"):
        done = subprocess.run([sys.executable, "-m", "vow_check.cli", "log", file, *options], input=text.encode(), cwd=PYTHON,
                              capture_output=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        return done.returncode, (done.stdout + done.stderr).decode()

    code, said = run("\ufeff\nevent,key,amount,id\nadd,p,100,\ntake,p,60,r1\ntake,p,60,r2\n")
    assert code == 1 and "p: 120 is taken, and only 100 was there (line 5)" in said, said
    assert run('{"event":"start","key":"a","extra":[1]}\n\n{"event":"done","key":"a"}\n')[0] == 0
    code, said = run('{"event":"start","key":"a"}\n\nwhat')
    assert code == 2 and "line 3" in said and "Traceback" not in said, said
    assert run("", file="/nowhere")[0] == 2 and run("", "--limit", "0")[0] == 2
    assert run("")[0] == 2, "an empty log says nothing"
    code, said = run("".join(json.dumps({"event": "start", "key": 1}) + "\n" for _ in range(3)), "--limit", "2")
    assert code == 1, said
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "l").write_bytes(b"\xff\xfe\x00")
        assert run("", file=f"{folder}/l")[0] == 2


def main():
    by_hand()
    print("[ok] logs written by hand")
    print(f"[ok] every short log: {every_short_job()} of a job, {every_short_booking()} of a booking")
    bad_input()
    command()
    print("[ok] logs that can't be read, and the command")
    many = [{"event": e, "key": i, "by": 1} for i in range(100_000) for e in ("start", "done")]
    assert not check_log(many).findings
    print("[ok] a long log")


if __name__ == "__main__":
    main()
