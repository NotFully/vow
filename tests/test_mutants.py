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
    "order/both: a second payment buys again": [
        (
            CODE,
            "if self.paid || self.cancelled || amount",
            "if self.cancelled || amount",
        ),
        (
            SPEC,
            "cond (order.paid || (order.cancelled || not (eqb amount order.due)))",
            "cond (order.cancelled || not (eqb amount order.due))",
        ),
    ],
    "order/both: a refund forgets the ones before": [
        (
            CODE,
            "amount > self.due - self.refunded",
            "amount > self.due",
        ),
        (
            SPEC,
            "ltb (order.due - order.refunded) amount",
            "ltb order.due amount",
        ),
    ],
    "order/code: a wrong amount is accepted": [
        (
            CODE,
            " || amount != self.due",
            "",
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
            "!self.active || (period",
            "(period",
        ),
        (
            SPEC,
            "cond (not it.active || ltb period it.next)",
            "cond (ltb period it.next)",
        ),
    ],
    "refund/both: the bank is asked again after a crash": [
        (
            CODE,
            "Stage::AtBank => (Refund { price, stage: Stage::AtBank }, Effect::CheckByHand)",
            "Stage::AtBank => (Refund { price, stage: Stage::AtBank }, Effect::SendBack(price))",
        ),
        (
            SPEC,
            "(to it types.Stage.AtBank, types.Effect.CheckByHand)",
            "(to it types.Stage.AtBank, types.Effect.SendBack it.price)",
        ),
    ],
    "refund/both: money goes before the provider agrees": [
        (
            CODE,
            "Stage::Asked => (Refund { price, stage: Stage::Asked }, Effect::AskProvider)",
            "Stage::Asked => (Refund { price, stage: Stage::AtBank }, Effect::SendBack(price))",
        ),
        (
            SPEC,
            "moves it types.Stage.Asked types.Command.Next = (to it types.Stage.Asked, types.Effect.AskProvider)",
            "moves it types.Stage.Asked types.Command.Next = (to it types.Stage.AtBank, types.Effect.SendBack it.price)",
        ),
    ],
    "refund/both: a failed bank call may be repeated": [
        (
            CODE,
            "Stage::AtBank => (Refund { price, stage: Stage::Closed }, Effect::CheckByHand)",
            "Stage::AtBank => (Refund { price, stage: Stage::Accepted }, Effect::CheckByHand)",
        ),
        (
            SPEC,
            "moves it types.Stage.AtBank types.Command.BankFailed = (to it types.Stage.Closed",
            "moves it types.Stage.AtBank types.Command.BankFailed = (to it types.Stage.Accepted",
        ),
    ],
    "refund/code: an outside ticket skips the provider": [
        (
            CODE,
            "if external { Stage::New }",
            "if external { Stage::Accepted }",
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
            "≤ left state + earns (step state command).1",
            "≤ left state + earns (step state command).1 + 1",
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
