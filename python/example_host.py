#!/usr/bin/env python3
"""A host around the refund core that survives a crash at any point. Build examples/refund first.

The provider and the bank are fakes, and the first call to the bank dies after the money has left.
"""
import sqlite3

from vow_client import Core

core = Core("refund")


def store(db, ticket, command):
    with db:  # commits, so the command survives a crash
        db.execute("INSERT INTO commands (ticket, command) VALUES (?, ?)", (ticket, command))


def history(db, ticket):
    rows = db.execute("SELECT command FROM commands WHERE ticket = ? ORDER BY id", (ticket,))
    return [command for (command,) in rows]


def refund(db, ticket, price, provider, bank):
    """Starts a refund, or goes on with one that a crash cut short."""
    while True:
        store(db, ticket, "next")  # 1. store the command
        effect = core.decide(f"external {price}", history(db, ticket))  # 2. ask the core
        if effect[0] == "ask_provider":  # 3. perform the effect, and store the answer
            accepted = provider(ticket)
            store(db, ticket, "provider_accepted" if accepted else "provider_refused")
            if not accepted:
                return "refused"
        elif effect[0] == "send_back":
            store(db, ticket, "bank_done" if bank(ticket, effect[1]) else "bank_failed")
            return "sent"
        elif effect[0] == "check_by_hand":
            return "a person has to ask the bank"
        else:
            return "finished before"


def main():
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE commands (id INTEGER PRIMARY KEY, ticket TEXT, command TEXT)")
    sent = []

    def bank(ticket, amount):
        sent.append(amount)
        if ticket == "A1":
            raise ConnectionError("the power went out after the money left")
        return True

    try:
        refund(db, "A1", 5000, lambda ticket: True, bank)
    except ConnectionError as error:
        print("A1: crash:", error)
    print("A1:", refund(db, "A1", 5000, lambda ticket: True, bank))
    print("A2:", refund(db, "A2", 700, lambda ticket: True, bank))
    print("A2 again:", refund(db, "A2", 700, lambda ticket: True, bank))
    print("money sent:", sent)
    assert sent == [5000, 700]


if __name__ == "__main__":
    main()
