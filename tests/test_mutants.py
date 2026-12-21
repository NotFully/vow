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
