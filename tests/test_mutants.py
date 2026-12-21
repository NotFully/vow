#!/usr/bin/env python3
"""Plants bugs, and checks that the proofs refuse each one: tests/test_mutants.py [NAME_PREFIX]

A bug marked `both` is in the code and in the spec's step, so they still agree, and only a promise can catch it.
"""
import pathlib
import shutil
import subprocess
import sys
import tempfile

HOME = pathlib.Path(__file__).resolve().parent.parent
CODE, SPEC = "src/main.rt", "specs/Lib.antt"

# Each edit is a file, the text to replace, which has to be there once, and the new text.
MUTANTS = {
    "order/control: nothing is changed": [],
    "order/code: a wrong amount is accepted": [
        (
            CODE,
            " || amount != due",
            "",
        ),
    ],
    "order/code: the price is read wrong": [
        (
            CODE,
            "vow::run(Order { due, payment",
            "vow::run(Order { due: 1, payment",
        ),
    ],
    "order/code: the program does nothing": [
        (
            CODE,
            "    vow::run(Order { due, payment: 0, paid: false, cancelled: false, refunded: 0, refunds: 0 }, history)",
            "    Vec::new()",
        ),
    ],
    "order/both: a wrong amount is accepted": [
        (
            CODE,
            " || amount != due",
            "",
        ),
        (
            SPEC,
            "(order.cancelled || not (eqb amount order.due))",
            "order.cancelled",
        ),
    ],
    "order/both: a second payment buys again": [
        (
            CODE,
            "if paid || cancelled || amount",
            "if cancelled || amount",
        ),
        (
            SPEC,
            "cond (order.paid || (order.cancelled || not (eqb amount order.due)))",
            "cond (order.cancelled || not (eqb amount order.due))",
        ),
    ],
    "order/both: a payment after a cancellation buys": [
        (
            CODE,
            "if paid || cancelled || amount",
            "if paid || amount",
        ),
        (
            SPEC,
            "(order.cancelled || not (eqb amount order.due))",
            "not (eqb amount order.due)",
        ),
    ],
    "order/both: a refund forgets the ones before": [
        (
            CODE,
            "amount > due - refunded",
            "amount > due",
        ),
        (
            SPEC,
            "ltb (order.due - order.refunded) amount",
            "ltb order.due amount",
        ),
    ],
    "order/both: a refund is sent again": [
        (
            CODE,
            "refunded, refunds: number }",
            "refunded, refunds }",
        ),
        (
            SPEC,
            "; refunds = number }",
            " }",
        ),
    ],
    "subscription/both: a period can be charged again": [
        (
            CODE,
            "next: period as u64 + 1",
            "next: period as u64",
        ),
        (
            SPEC,
            "next = period + 1",
            "next = period",
        ),
    ],
    "subscription/both: a cancelled one is charged": [
        (
            CODE,
            "if !active {",
            "if false {",
        ),
        (
            SPEC,
            "cond (not it.active) (it, types.Effect.Inactive)",
            "cond false (it, types.Effect.Inactive)",
        ),
    ],
    "refund/code: an outside ticket skips the provider": [
        (
            CODE,
            "if external { Stage::New }",
            "if external { Stage::Accepted }",
        ),
    ],
    "refund/both: the bank is asked again after a crash": [
        (
            CODE,
            "                Command::Next => (self, Effect::CheckByHand(tries)),",
            "                Command::Next => (self, Effect::SendBack(tries, price)),",
        ),
        (
            SPEC,
            "moves _ tries types.Stage.AtBank types.Command.Next = (types.Stage.AtBank, tries, types.Effect.CheckByHand tries)",
            "moves price tries types.Stage.AtBank types.Command.Next = (types.Stage.AtBank, tries, types.Effect.SendBack tries price)",
        ),
    ],
    "refund/both: a declined refund is tried again": [
        (
            CODE,
            "Command::BankFailed => (self, Effect::CheckByHand(tries))",
            "Command::BankFailed => (Refund { price, stage: Stage::Accepted, tries }, Effect::CheckByHand(tries))",
        ),
        (
            SPEC,
            "moves _ tries types.Stage.AtBank types.Command.BankFailed = (types.Stage.AtBank,",
            "moves _ tries types.Stage.AtBank types.Command.BankFailed = (types.Stage.Accepted,",
        ),
    ],
    "refund/both: a second click allows another try": [
        (
            CODE,
            "if number != tries {",
            "if false {",
        ),
        (
            SPEC,
            "cond (eqb number tries) (types.Stage.Accepted, tries, types.Effect.GoOn)\n      (types.Stage.AtBank, tries, types.Effect.CheckByHand tries)",
            "(types.Stage.Accepted, tries, types.Effect.GoOn)",
        ),
    ],
    "refund/both: confirmations are saved up": [
        (
            CODE,
            "                Command::BankDone => (Refund { price, stage: Stage::AtBank, tries }, Effect::CheckByHand(tries)),",
            "                Command::BankDone => (Refund { price, stage: Stage::AtBank, tries }, Effect::CheckByHand(tries)),\n                Command::NotSent(_) => (self, Effect::SendBack(tries, price)),",
        ),
        (
            SPEC,
            "moves _ tries types.Stage.Accepted types.Command.BankDone",
            "moves price tries types.Stage.Accepted (types.Command.NotSent _) = (types.Stage.Accepted, tries, types.Effect.SendBack tries price)\nmoves _ tries types.Stage.Accepted types.Command.BankDone",
        ),
    ],
    "refund/both: money goes before the provider agrees": [
        (
            CODE,
            "Command::ProviderRefused => (Refund { price, stage: Stage::New, tries }, Effect::Refused)",
            "Command::ProviderRefused => (Refund { price, stage: Stage::Accepted, tries }, Effect::Refused)",
        ),
        (
            SPEC,
            "types.Command.ProviderRefused = (types.Stage.New,",
            "types.Command.ProviderRefused = (types.Stage.Accepted,",
        ),
    ],
    "coupon/both: a use costs nothing": [
        (
            CODE,
            "State { left: self.left - 1 }",
            "State { left: self.left }",
        ),
        (
            SPEC,
            "record { left = state.left - 1 }",
            "record { left = state.left }",
        ),
    ],
    "booking/both: a hold that is over is confirmed": [
        (
            CODE,
            "                    if end <= now {\n                        return (self, Effect::Expired);\n                    }\n",
            "",
        ),
        (
            SPEC,
            "(cond (leb end now) (types.Stage.Held holder since end, types.Effect.Expired)\n        (types.Stage.Taken who, types.Effect.Booked who))",
            "(types.Stage.Taken who, types.Effect.Booked who)",
        ),
    ],
    "booking/both: a running hold goes to somebody else": [
        (
            CODE,
            "return (self, Effect::Busy(end));",
            "return start;",
        ),
        (
            SPEC,
            "(types.Stage.Held holder since end, types.Effect.Busy end)",
            "(types.Stage.Held who now fresh, types.Effect.Holds who now fresh)",
        ),
    ],
    "booking/both: every confirmation is refused": [
        (
            CODE,
            "(Booking { longest, stage: Stage::Taken(who) }, Effect::Booked(who))",
            "(self, Effect::NotYours)",
        ),
        (
            SPEC,
            "(types.Stage.Taken who, types.Effect.Booked who)",
            "(types.Stage.Held holder since end, types.Effect.NotYours)",
        ),
    ],
    "booking/both: the customer is told a later end": [
        (
            CODE,
            "Effect::Holds(who, now, fresh));",
            "Effect::Holds(who, now, until));",
        ),
        (
            SPEC,
            "(types.Stage.Held who now end, types.Effect.Holds who now end)",
            "(types.Stage.Held who now end, types.Effect.Holds who now until)",
        ),
        (
            SPEC,
            "(types.Stage.Held who now fresh, types.Effect.Holds who now fresh)",
            "(types.Stage.Held who now fresh, types.Effect.Holds who now until)",
        ),
    ],
    "booking/both: a longer hold is cut short": [
        (
            CODE,
            "let later = if end < wanted { wanted } else { end };",
            "let later = wanted;",
        ),
        (
            SPEC,
            "let later = cond (ltb end wanted) wanted end in",
            "let later = wanted in",
        ),
    ],
    "booking/both: asking again makes a hold last for ever": [
        (
            CODE,
            "let wanted = capped(longest, since, until);",
            "let wanted = capped(longest, now, until);",
        ),
        (
            SPEC,
            "let wanted = capped longest since until in",
            "let wanted = capped longest now until in",
        ),
    ],
    "booking/both: a late customer is told that it is theirs": [
        (
            CODE,
            "return (self, Effect::Expired);",
            "return (self, Effect::Yours(who));",
        ),
        (
            SPEC,
            "types.Effect.Expired)",
            "types.Effect.Yours who)",
        ),
    ],
    "booking/both: anybody can cancel": [
        (
            CODE,
            "                    if owner != who {\n                        return (self, Effect::NotYours);\n                    }\n                    (Booking { longest, stage: Stage::Free }",
            "                    (Booking { longest, stage: Stage::Free }",
        ),
        (
            SPEC,
            "cond (not (eqb owner who)) (types.Stage.Taken owner, types.Effect.NotYours) (types.Stage.Free, types.Effect.Freed)",
            "(types.Stage.Free, types.Effect.Freed)",
        ),
    ],
    "stock/both: a refused return refills the shelf": [
        (
            CODE,
            "                if number == 0 || capacity - left < number {\n                    return (self, Effect::Refused);",
            "                if number == 0 || capacity - left < number {\n                    return (Stock { capacity, left: capacity }, Effect::Refused);",
        ),
        (
            SPEC,
            "cond (eqb number 0 || ltb (stock.capacity - stock.left) number) (stock, types.Effect.Refused)",
            "cond (eqb number 0 || ltb (stock.capacity - stock.left) number) (record stock { left = stock.capacity }, types.Effect.Refused)",
        ),
    ],
    "approval/both: one yes allows it twice": [
        (
            CODE,
            "(Approval { number: number + 1, stage: Stage::Idle }, Effect::Execute(number))",
            "(self, Effect::Execute(number))",
        ),
        (
            SPEC,
            "(number + 1, types.Stage.Idle, types.Effect.Execute number)",
            "(number, types.Stage.Approved, types.Effect.Execute number)",
        ),
    ],
    "approval/both: a yes to any question counts": [
        (
            CODE,
            "if asked != number {",
            "if false {",
        ),
        (
            SPEC,
            "cond (eqb asked number) (number, types.Stage.Approved, types.Effect.Approved number)\n      (number, stage, types.Effect.Stale)",
            "(number, types.Stage.Approved, types.Effect.Approved number)",
        ),
    ],
    "approval/both: a yes counts before the question": [
        (
            CODE,
            "                Stage::Idle => (self, Effect::Stale),\n                _ => {\n                    if asked",
            "                _ => {\n                    if asked",
        ),
        (
            SPEC,
            "moves number types.Stage.Idle (types.Command.Approve _) = (number, types.Stage.Idle, types.Effect.Stale)\n",
            "",
        ),
    ],
    "approval/both: a revoked question can be answered": [
        (
            CODE,
            "(Approval { number: number + 1, stage: Stage::Idle }, Effect::Revoked)",
            "(Approval { number, stage: Stage::Idle }, Effect::Revoked)",
        ),
        (
            SPEC,
            "(cond (eqb number (2 ^ 64 - 1)) number (number + 1), types.Stage.Idle, types.Effect.Revoked)",
            "(number, types.Stage.Idle, types.Effect.Revoked)",
        ),
    ],
    "job/both: a late failure frees a running job": [
        (
            CODE,
            "                    if number != tries {\n                        return (self, Effect::Stale);\n                    }\n                    if limit",
            "                    if limit",
        ),
        (
            SPEC,
            "cond (not (eqb number job.tries)) (job, types.Effect.Stale)\n      (cond (leb job.limit job.tries)",
            "(cond (leb job.limit job.tries)",
        ),
    ],
    "job/both: a finished job starts again": [
        (
            CODE,
            "Stage::Finished => (self, Effect::Finished)",
            "Stage::Finished => (self, Effect::Run(tries))",
        ),
        (
            SPEC,
            "next job types.Stage.Finished = (job, types.Effect.Finished)",
            "next job types.Stage.Finished = (job, types.Effect.Run job.tries)",
        ),
    ],
    "job/both: a late success is thrown away": [
        (
            CODE,
            "if number == 0 || tries < number {",
            "if number != tries {",
        ),
        (
            SPEC,
            "cond (eqb number 0 || ltb job.tries number)",
            "cond (not (eqb number job.tries))",
        ),
    ],
    "job/both: a success counts as a failure": [
        (
            CODE,
            "(Job { limit, tries, stage: Stage::Finished }, Effect::Finished)",
            "(Job { limit, tries, stage: Stage::Waiting }, Effect::Retry)",
        ),
        (
            SPEC,
            "(record job { stage = types.Stage.Finished }, types.Effect.Finished)",
            "(record job { stage = types.Stage.Waiting }, types.Effect.Retry)",
        ),
    ],
    "job/both: one more try is many": [
        (
            CODE,
            "(Job { limit: tries + 1, tries",
            "(Job { limit: u64::MAX, tries",
        ),
        (
            SPEC,
            "record job { limit = job.tries + 1;",
            "record job { limit = 2 ^ 64 - 1;",
        ),
    ],
    "job/both: clicks for one more try add up": [
        (
            CODE,
            "                    (Job { limit: tries + 1, tries, stage: Stage::Waiting }, Effect::Retry)\n                }\n",
            "                    (Job { limit: tries + 1, tries, stage: Stage::Waiting }, Effect::Retry)\n                }\n                Stage::Waiting => {\n                    if number != tries || limit == u64::MAX {\n                        return (self, Effect::Stale);\n                    }\n                    (Job { limit: limit + 1, tries, stage }, Effect::Retry)\n                }\n",
        ),
        (
            SPEC,
            "one_more job _ _ = (job, types.Effect.Stale)",
            "one_more job types.Stage.Waiting number =\n    cond (not (eqb number job.tries) || eqb job.limit (2 ^ 64 - 1)) (job, types.Effect.Stale)\n      (record job { limit = job.limit + 1 }, types.Effect.Retry)\none_more job _ _ = (job, types.Effect.Stale)",
        ),
    ],
    "agent/both: spending is free": [
        (
            CODE,
            "(Guard { left: left - price, stopped, number, stage, action, cost }, Effect::Allow)",
            "(self, Effect::Allow)",
        ),
        (
            SPEC,
            "(record it { left = it.left - price }, types.Effect.Allow)",
            "(it, types.Effect.Allow)",
        ),
    ],
    "agent/both: a dangerous action is free": [
        (
            CODE,
            "let after = Guard { left: left - price, stopped",
            "let after = Guard { left, stopped",
        ),
        (
            SPEC,
            "record it { left = it.left - it.cost; stage",
            "record it { stage",
        ),
    ],
    "agent/both: one yes allows it twice": [
        (
            CODE,
            "number, stage: Stage::Idle, action, cost };",
            "number, stage, action, cost };",
        ),
        (
            SPEC,
            "; stage = types.Stage.Idle },\n      types.Effect.Perform",
            " },\n      types.Effect.Perform",
        ),
    ],
    "agent/both: a yes counts for another action": [
        (
            CODE,
            "if wanted == action && price == cost {",
            "if price == cost {",
        ),
        (
            CODE,
            "Effect::Perform(number, action, cost)",
            "Effect::Perform(number, wanted, cost)",
        ),
        (
            SPEC,
            "cond (eqb wanted it.action && eqb price it.cost) (again it it.stage)",
            "cond (eqb price it.cost) (again (record it { action = wanted }) it.stage)",
        ),
    ],
    "agent/both: a yes to any question counts": [
        (
            CODE,
            "if question != number {",
            "if false {",
        ),
        (
            SPEC,
            "cond (eqb question it.number) (record it { stage = types.Stage.Confirmed }, types.Effect.Confirmed it.number)\n      (it, types.Effect.Stale)",
            "(record it { stage = types.Stage.Confirmed }, types.Effect.Confirmed it.number)",
        ),
    ],
    "agent/both: a yes counts before the question": [
        (
            CODE,
            "                Stage::Idle => (self, Effect::Stale),\n                _ => {\n                    if question",
            "                _ => {\n                    if question",
        ),
        (
            SPEC,
            "confirm it types.Stage.Idle _ = (it, types.Effect.Stale)\n",
            "",
        ),
    ],
    "agent/both: a stop is ignored": [
        (
            CODE,
            "if stopped {",
            "if false {",
        ),
        (
            SPEC,
            "step it command = cond it.stopped",
            "step it command = cond false",
        ),
    ],
    "vow/run forgets the state": [
        (
            "src/lib.rt",
            "        state = next;\n        out.push(effect);",
            "        out.push(effect);",
        ),
    ],
    "vow/a step may overdraw its budget": [
        (
            "lemmas/Promises.antt",
            "≤ left state + earns command\n\n",
            "≤ left state + earns command + 1\n\n",
        ),
    ],
}


def plant(crate, edits):
    for file, old, new in edits:
        text = (crate / file).read_text()
        if text.count(old) != 1:
            sys.exit(f"{crate.name}/{file} has this {text.count(old)} times, and not once: {old}")
        (crate / file).write_text(text.replace(old, new))


def build(name, edits, folder):
    """Builds a changed copy, and returns the step that failed, or None."""
    copy = folder / name
    shutil.copytree(HOME / name if name == "vow" else HOME / "examples" / name, copy)
    plant(copy, edits)
    words = [HOME / "tools/build.py", "--bin", folder / "bin"]
    if name == "vow":
        words += ["--library-only", "--library", copy, "--out", folder / "out"]
    else:
        words += [copy]
    done = subprocess.run(words, capture_output=True, text=True)
    failed = [line.split()[2] for line in done.stdout.splitlines() if line.startswith("[FAILED]")]
    if done.returncode and not failed:
        sys.exit(done.stdout + done.stderr)
    return failed[0] if failed else None


def main():
    prefix, wrong = sys.argv[1] if len(sys.argv) > 1 else "", 0
    if not any(title.startswith(prefix) for title in MUTANTS):
        sys.exit(f"no bug's name starts with {prefix!r}")
    for title, edits in MUTANTS.items():
        if not title.startswith(prefix):
            continue
        with tempfile.TemporaryDirectory() as folder:
            failed = build(title.split("/")[0], edits, pathlib.Path(folder))
        # A bug has to fail in a proof. If it failed in `bodies`, it just didn't compile.
        right = failed in ("contracts", "theorem") if edits else failed is None
        wrong += not right
        verdict = f"refused in {failed}" if failed else "proved"
        print(f"[{'ok' if right else 'WRONG'}] {title}: {verdict}", flush=True)
    sys.exit(bool(wrong))


main()
