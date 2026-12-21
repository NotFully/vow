#!/usr/bin/env python3
"""Two hosts, for the refund core and the order core, with a fake bank and a fake ticket shop.

They show the two ways to survive a crash between deciding on an effect and performing it:
- The other side doesn't know a repeated call: never repeat it, and let a person look, as `refund` does.
- It takes an idempotency key: perform the effect again under its key, before anything newer, as `order` does.
"""
import pathlib
import tempfile

from vow_client import Core
from vow_journal import Journal, Unfinished


def refund(journal, ticket, price, provider, bank):
    """Refunds a ticket, or goes on with a refund that a crash cut short. Any number of workers may call it.

    `provider` has to say yes again about a ticket that it has already taken back.
    `bank` says whether the money left. If it can't tell, it should say no, and a person will look.
    """
    command = "next"
    while True:
        effect = journal.tell(ticket, f"external {price}", command).effect
        if effect[0] == "ask_provider":
            command = "provider_accepted" if provider(ticket) else "provider_refused"
        elif effect[0] == "send_back":
            command = "bank_done" if bank(ticket, effect[2]) else "bank_failed"
        elif effect[0] == "go_on":
            command = "next"
        else:
            return effect  # done, refused, or check_by_hand with the number of the try


def order(journal, name, due, command, source, shop):
    """Handles a command from this source, such as a webhook. Any number of workers may call it.

    `shop(name, effect, key)` says whether it did it, and knows a repeated call by its key. If it can't tell, it
    raises an error, and the effect is performed again later.
    """
    while True:
        for decision in journal.undone(name):
            perform(journal, decision, shop)
        try:
            decision = journal.tell(name, f"order {due}", command, source)
        except Unfinished:
            continue  # another worker was faster, and hasn't finished
        return "seen before" if decision is None else perform(journal, decision, shop)


def perform(journal, decision, shop):
    asks_shop = decision.effect[0] in ("issue", "send_back", "review")
    if asks_shop and not shop(decision.process, decision.effect, decision.key):
        journal.finish(decision, "declined")  # see Journal.with_outcome: a person has to look
        return "declined"
    journal.finish(decision)
    return decision.effect[0]


def catch_up(journal, shop):
    """Performs what crashes and errors left undone. Run it at the start, and then every few minutes."""
    failed = set()
    for decision in journal.undone():
        if decision.process not in failed:  # its later effects have to wait, but no other process does
            try:
                perform(journal, decision, shop)
            except Exception:
                failed.add(decision.process)
    return failed


def main():
    folder = tempfile.TemporaryDirectory()
    refunds = Journal(pathlib.Path(folder.name) / "refunds.db", Core("refund"), redo=False)
    sent = []

    def bank(ticket, amount):
        sent.append(ticket)
        if ticket == "A1":
            raise ConnectionError("the power went out after the money left")
        return ticket != "A3"

    yes = lambda ticket: True  # noqa: E731
    try:
        refund(refunds, "A1", 5000, yes, bank)
    except ConnectionError as error:
        print("A1: crash:", error)
    print("A1 again:", *refund(refunds, "A1", 5000, yes, bank))
    print("A2:", *refund(refunds, "A2", 700, yes, bank))
    print("A2 again:", *refund(refunds, "A2", 700, yes, bank))
    print("A3, which the bank declines:", *refund(refunds, "A3", 700, yes, bank))
    assert sent == ["A1", "A2", "A3"]

    orders, bought = Journal(pathlib.Path(folder.name) / "orders.db", Core("order"), redo=True), {}

    def shop(name, effect, key):
        bought.setdefault(key, name)
        return True

    print("B1:", order(orders, "B1", 5000, "pay 7 5000", "webhook-1", shop))
    print("B1, the same webhook:", order(orders, "B1", 5000, "pay 7 5000", "webhook-1", shop))
    print("B1, the bank repeats itself:", order(orders, "B1", 5000, "pay 7 5000", "webhook-2", shop))
    orders.tell("B2", "order 900", "pay 8 900", "webhook-3")  # and the host dies before it buys the tickets
    catch_up(orders, shop)
    print("bought:", *sorted(bought.values()))
    assert sorted(bought.values()) == ["B1", "B2"]


if __name__ == "__main__":
    main()
