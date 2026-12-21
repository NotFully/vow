#!/usr/bin/env python3
"""Two hosts, for the order core and the refund core, with a fake bank and a fake ticket shop.

They show the two ways to survive a crash between deciding on an effect and performing it:
- The other side takes an idempotency key: perform the effect again with the same key, as `order` does.
- It doesn't: never perform it again, and let a person look, as the refund core does.
"""
import pathlib
import tempfile

from vow_client import Core
from vow_journal import Journal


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
            command = "bank_done" if bank(ticket, effect[1]) else "bank_failed"
        elif effect[0] == "go_on":
            command = "next"
        else:
            return effect[0]  # done, refused or check_by_hand


def order(journal, name, due, command, key, shop):
    """Handles a command that came with this key, such as the id of a webhook."""
    decision = journal.tell(name, f"order {due}", command, key)
    if decision is None:
        return "seen before"
    return perform(journal, decision, shop)


def perform(journal, decision, shop):
    name, *numbers = decision.effect
    if name in ("issue", "send_back", "review"):
        shop(decision.process, decision.effect, idempotency_key=decision.id)
    journal.done(decision)
    return name


def catch_up(journal, shop):
    """Performs what a crash left undone. Run it when the host starts."""
    for decision in journal.undone():
        perform(journal, decision, shop)


def main():
    folder = tempfile.TemporaryDirectory()
    refunds = Journal(pathlib.Path(folder.name) / "refunds.db", Core("refund"))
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
    print("A1 again:", refund(refunds, "A1", 5000, yes, bank))
    print("A2:", refund(refunds, "A2", 700, yes, bank))
    print("A2 again:", refund(refunds, "A2", 700, yes, bank))
    print("A3, which the bank declines:", refund(refunds, "A3", 700, yes, bank))
    assert sent == ["A1", "A2", "A3"]

    orders, bought = Journal(pathlib.Path(folder.name) / "orders.db", Core("order")), {}

    def shop(name, effect, idempotency_key):
        bought.setdefault(idempotency_key, (name, *effect))

    print("B1:", order(orders, "B1", 5000, "pay 7 5000", "webhook-1", shop))
    print("B1, the same webhook:", order(orders, "B1", 5000, "pay 7 5000", "webhook-1", shop))
    print("B1, the bank repeats itself:", order(orders, "B1", 5000, "pay 7 5000", "webhook-2", shop))
    orders.tell("B2", "order 900", "pay 8 900", "webhook-3")  # and the host dies before it buys the tickets
    catch_up(orders, shop)
    assert sorted(bought.values()) == [("B1", "issue"), ("B2", "issue")]
    print("bought:", *sorted(name for name, _ in bought.values()))


if __name__ == "__main__":
    main()
