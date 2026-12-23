#!/usr/bin/env python3
"""Eight hosts, for all cores but the coupon, with a fake bank, shop and some work.

Six of them show the ways to survive a crash between deciding on an effect and performing it:
- The other side doesn't know a repeated call: never repeat it, and let a person look, as `refund` does.
- It takes an idempotency key: perform the effect again under its key, before anything newer, as `order` and `bill` do.
- It is work that may be done again: count the try as failed, and let the core decide on another, as `work` does.
- It can't be repeated and somebody may forbid it until the last moment: begin it once, as `act` and `guarded` do.

The hosts for a booking and a stock perform nothing. They show what the core leaves to its host: several things that
belong together, and who has taken what.
"""
import pathlib
import tempfile

from vow_core import Core, Journal, Unfinished


def refund(journal, ticket, price, provider, bank):
    """Refunds a ticket, or goes on with a refund that a crash cut short. Any number of workers may call it.

    `provider` has to say yes again about a ticket that it has already taken back.
    `bank` says whether the money left. If it can't tell, it should say no, and a person will look.
    The journal needs `performs={"send_back"}`. Then `journal.undone()` lists each try that a person has to look at.
    """
    command, ends = "next", None
    while True:
        decision = journal.tell(ticket, f"external {price}", command, ends=ends)
        effect, ends = decision.effect, None
        if effect[0] == "ask_provider":
            command = "provider_accepted" if provider(ticket) else "provider_refused"
        elif effect[0] == "send_back":
            if not journal.begin(decision):
                command = "next"  # a person was faster, and has settled this try
            elif bank(ticket, effect[2]):
                command, ends = "bank_done", (decision, SENT)
            else:
                command = "bank_failed"  # and it stays undone, for a person
        elif effect[0] == "go_on":
            command = "next"
        else:
            return effect  # done, refused, or check_by_hand with the number of the try


# If the core still wants a person to look, because somebody has said before that no money left, the try is undone again.
SENT = {"done": "done", "check_by_hand": "begun"}


def settle(journal, decision, sent):
    """A person has looked at a try from `journal.undone()`, and is sure whether it sent the money, or ever will.

    If it didn't, `refund` may try again. If the answer is check_by_hand, there is still something to look at.
    """
    command = "bank_done" if sent else f"not_sent {decision.effect[1]}"
    ends = (decision, SENT if sent else {"go_on": "not sent", "done": "done"})
    return journal.tell(decision.process, None, command, ends=ends).effect


def order(journal, name, due, command, source, shop):
    """Handles a command from this source, such as a webhook. Any number of workers may call it.

    `shop(name, effect, key)` says whether it did it, and knows a repeated call by its key. If it can't tell, it
    raises an error, and the effect is performed again later.
    """
    return handle(journal, name, f"order {due}", command, source, shop)


def bill(journal, name, period, bank):
    """Charges this period of a subscription, once. The scheduler may call it again, late, or from many workers.

    `bank(name, effect, key)` is like the `shop` of `order`: the effect is ("charge", period), and it knows a repeated
    call by its key. Run `catch_up` for this journal too. A charge that the bank declines is in `journal.declined()`.
    """
    return handle(journal, name, "subscription", f"due {period}", None, bank)


def cancel(journal, name):
    """Cancels a subscription. A charge that hasn't begun is called off. The answer is what had begun by then: it may
    have been charged or may still be, it isn't repeated, and a person has to look."""
    journal.finish(journal.tell(name, "subscription", "cancel", overtakes="cancelled"))
    return journal.overtaken(name)


def handle(journal, name, start, command, source, shop):
    while True:
        for decision in journal.undone(name):
            perform(journal, decision, shop)
        try:
            decision = journal.tell(name, start, command, source)
        except Unfinished:
            continue  # another worker was faster, and hasn't finished
        return perform(journal, decision, shop) if decision.new else "seen before"


def perform(journal, decision, shop):
    if not journal.begin(decision):
        return "called off"
    asks_shop = decision.effect[0] in ("issue", "send_back", "review", "charge")
    if asks_shop and not shop(decision.process, decision.effect, decision.key):
        journal.finish(decision, "declined")  # see Journal.declined: a person has to look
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


def work(journal, name, limit, do, lease):
    """Does a job, if it is free. Any number of workers may call it, as often as they like.

    `do(number)` does the work, and raises an exception if it can't. A worker that takes longer than `lease` seconds is
    taken for dead, and then somebody else may start while it is still at it. So give a lease that is long enough.
    """
    start = journal.start(name, f"job {limit}")  # a new limit is only for new jobs
    while True:
        effect = journal.peek(name, start, "next")
        if effect[0] == "busy" and journal.age(name, ("run", effect[1])) > lease:
            journal.tell(name, None, f"failed {effect[1]}")
            continue
        if effect[0] != "run":
            return effect  # busy, finished or give_up, and nothing was stored
        effect = journal.tell(name, start, "next").effect
        if effect[0] != "run":
            continue  # another worker was faster
        try:
            do(effect[1])
        except Exception:
            return journal.tell(name, None, f"failed {effect[1]}").effect
        return journal.tell(name, None, f"done {effect[1]}").effect


def act(journal, name, do):
    """Does an action once somebody has said yes. The answer is what to show: a question, or that it is done.

    If this dies, the yes is used up, and nothing is done again: `journal.undone()` says what may be half done.
    For that the journal needs `performs={"execute"}`.
    """
    decision = journal.tell(name, "approval", "run")
    if decision.effect[0] != "execute":
        return decision.effect
    if not journal.begin(decision):
        return ("called off",)
    do()
    journal.finish(decision)
    return ("done",)


def revoke(journal, name):
    """Calls the action off. The answer is what had begun by then, and may happen all the same."""
    journal.tell(name, "approval", "revoke", overtakes="revoked")
    return journal.overtaken(name)


def guarded(journal, name, budget, action, cost, do):
    """Does a dangerous action of an agent, if a person has said yes to it. The answer is what to show: a question, a no,
    or that it is done.

    `action` is the number of the full text and arguments in a table of yours, and `do(action)` does just that. The
    person's yes is `journal.tell(name, None, f"confirm {number}")`, and an agent must have no way to send it.
    If this dies, the yes is used up, as in `act`. The journal needs `performs={"perform"}`.
    """
    start = journal.start(name, f"agent {budget}")  # a new budget is only for new agents
    decision = journal.tell(name, start, f"act {action} {cost}")
    if decision.effect[0] != "perform":
        return decision.effect
    if not journal.begin(decision):
        return ("called off",)
    do(action)
    journal.finish(decision)
    return ("done",)


def stop(journal, name):
    """Stops an agent for good, even one that hasn't started. The answer is what had begun by then, and may happen all
    the same."""
    journal.tell(name, journal.start(name, "agent 0"), "stop", overtakes="stopped")
    return journal.overtaken(name)


def hold(journal, things, who, seconds):
    """Holds all of these things, such as four seats, or none. The answer is ("held", until), ("yours",) if they are
    confirmed already, or ("no", thing), which somebody else has.

    `who` is the number of an order and not of a person, so that two orders of one person don't share a hold. An order
    asks for the same things each time, and once it was told no by `hold` or `confirm`, it needs a new number. Asking
    again doesn't prolong a hold beyond its `seconds`. If this dies halfway, what it holds is free again after them.
    """
    now, ends = int(journal.clock()), []
    for thing in sorted(things):
        start, command = journal.start(thing, f"booking {seconds}"), f"hold {who} {now} {now + seconds}"
        effect = journal.peek(thing, start, command)
        if effect[0] == "holds":  # a no isn't stored, however often people ask for what is gone
            effect = journal.tell(thing, start, command).effect
        if effect[0] == "holds":
            ends.append(effect[3])
        elif effect[0] != "yours":
            for other in things:
                if journal.started(other):
                    journal.tell(other, None, f"drop {who}")
            return ("no", thing)
    return ("held", min(ends)) if ends else ("yours",)


def confirm(journal, things, who):
    """Says whether all of these things are the order's now, for good. If one hold was over, it gets none of them, and
    what it has paid has to go back.

    If this dies, some may be confirmed and others not. So call it again until there is an answer.
    """
    now = int(journal.clock())
    if not all(journal.started(thing) for thing in things):  # `hold` has died halfway, or was never called
        release(journal, things, who)
        return False
    for thing in sorted(things):
        effect = journal.tell(thing, None, f"confirm {who} {now}").effect
        if effect[0] == "expired":
            # Another worker for this order may have read the clock earlier, and may still confirm it. After this it
            # can't, or it already has.
            journal.tell(thing, None, f"drop {who}")
            effect = journal.tell(thing, None, f"confirm {who} {now}").effect
        if effect[0] not in ("booked", "yours"):
            release(journal, things, who)
            return False
    return True


def release(journal, things, who):
    """Gives up what this order holds or has confirmed. Call it again if it dies."""
    for thing in things:
        if journal.started(thing):
            journal.tell(thing, None, f"drop {who}")
            journal.tell(thing, None, f"cancel {who}")


def take(journal, name, capacity, who, number):
    """Takes so many from a stock, once for each order. The answer is ("given", number), ("not_enough",), or
    ("given_back",) if the order has returned them since.

    An order that was told no needs a new number to ask again. The journal needs `performs={"given"}`. Then
    `journal.undone()` lists what is out.
    """
    start = journal.start(name, f"stock {capacity}")  # a new capacity is only for new stocks
    decision = journal.tell(name, start, f"take {number}", f"take {who}")
    if decision.effect[0] == "given" and not decision.new and decision.key not in {d.key for d in journal.undone(name)}:
        return ("given_back",)
    return decision.effect


def give_back(journal, name, capacity, who, number):
    """Returns what this order took, once. The core only counts, so this makes sure that it was taken.

    If the order hasn't asked yet, it takes them here and returns them, and its late `take` hears that they are back.
    """
    taken = journal.tell(name, journal.start(name, f"stock {capacity}"), f"take {number}", f"take {who}")
    if taken.effect[0] == "given":
        journal.tell(name, None, f"return {number}", f"return {who}", ends=(taken, {"returned": "given back"}))


def main():
    folder = tempfile.TemporaryDirectory()
    refunds = Journal(pathlib.Path(folder.name) / "refunds.db", Core("refund"), redo=False, performs={"send_back"})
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
    (stuck,) = refunds.undone()
    print("A1, a person finds the money at the bank:", *settle(refunds, stuck, sent=True))
    print("A2:", *refund(refunds, "A2", 700, yes, bank))
    print("A2 again:", *refund(refunds, "A2", 700, yes, bank))
    print("A3, which the bank declines:", *refund(refunds, "A3", 700, yes, bank))
    assert sent == ["A1", "A2", "A3"] and [d.process for d in refunds.undone()] == ["A3"]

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

    now, tries = [0.0], []
    jobs = Journal(pathlib.Path(folder.name) / "jobs.db", Core("job"), redo=False, clock=lambda: now[0])

    def convert(number):
        tries.append(number)
        if number == 1:
            raise KeyboardInterrupt  # the worker is killed

    try:
        work(jobs, "C1", 3, convert, lease=60)
    except KeyboardInterrupt:
        print("C1: the worker was killed")
    print("C1, right after:", *work(jobs, "C1", 3, convert, lease=60))
    now[0] = 61.0
    print("C1, a minute later:", *work(jobs, "C1", 3, convert, lease=60))
    print("C1 again:", *work(jobs, "C1", 3, convert, lease=60))
    assert tries == [1, 2]

    actions, deployed = Journal(pathlib.Path(folder.name) / "actions.db", Core("approval"), redo=False, performs={"execute"}), []
    question = act(actions, "deploy 42", lambda: deployed.append(42))
    print("deploy 42:", *question)
    actions.tell("deploy 42", None, f"approve {question[1]}", "ann:click-1")
    print("deploy 42, after a yes:", *act(actions, "deploy 42", lambda: deployed.append(42)))
    print("deploy 42 again:", *act(actions, "deploy 42", lambda: deployed.append(42)))
    assert deployed == [42]

    subscriptions, charged = Journal(pathlib.Path(folder.name) / "subscriptions.db", Core("subscription"), redo=True), {}

    def card(name, effect, key):
        charged.setdefault(key, effect[1])
        return True

    print("D1, period 1:", bill(subscriptions, "D1", 1, card))
    print("D1, the scheduler fires again:", bill(subscriptions, "D1", 1, card))
    subscriptions.tell("D1", None, "due 2")  # and the host dies before it asks the bank
    print("D1, cancelled, and begun by then:", cancel(subscriptions, "D1"))
    catch_up(subscriptions, card)
    print("D1, period 3:", bill(subscriptions, "D1", 3, card))
    assert list(charged.values()) == [1]

    agents, table, ran = Journal(pathlib.Path(folder.name) / "agents.db", Core("agent"), False, performs={"perform"}), {7: "rm -r old"}, []
    run = lambda: guarded(agents, "E1", 100, 7, 30, lambda action: ran.append(table[action]))  # noqa: E731
    question = run()
    print("E1 wants to run", repr(table[question[2]]) + ":", *question)
    agents.tell("E1", None, f"confirm {question[1]}")
    print("E1, after a yes:", *run())
    print("E1 again:", *run())
    print("E1, stopped, and begun by then:", stop(agents, "E1"))
    print("E1, after the stop:", *run())
    assert ran == ["rm -r old"]

    seats = Journal(pathlib.Path(folder.name) / "seats.db", Core("booking"), redo=False, clock=lambda: now[0])
    print("order 1 wants two seats:", *hold(seats, ["F1", "F2"], 1, 600))
    print("order 2 wants the second and another:", *hold(seats, ["F2", "F3"], 2, 600))
    print("order 3 gets the other, since order 2 kept nothing:", *hold(seats, ["F3"], 3, 600))
    print("order 1 has paid:", confirm(seats, ["F1", "F2"], 1))
    now[0] += 600
    print("order 3 has paid too late:", confirm(seats, ["F3"], 3))
    assert hold(seats, ["F1", "F2"], 1, 600) == ("yours",) and hold(seats, ["F3"], 4, 600)[0] == "held"
    assert not confirm(seats, ["F3", "F4"], 4) and hold(seats, ["F3"], 5, 600)[0] == "held"  # nobody has held F4

    goods = Journal(pathlib.Path(folder.name) / "goods.db", Core("stock"), redo=False, performs={"given"})
    print("order 1 takes 2 of 3:", *take(goods, "G", 3, 1, 2))
    print("order 1, the same request:", *take(goods, "G", 3, 1, 2))
    print("order 2 wants 2 as well:", *take(goods, "G", 3, 2, 2))
    give_back(goods, "G", 3, 1, 2)
    give_back(goods, "G", 3, 1, 2)
    print("order 3, once order 1 has returned them, twice:", *take(goods, "G", 3, 3, 3))
    assert take(goods, "G", 3, 1, 2) == ("given_back",) and take(goods, "G", 3, 4, 1) == ("not_enough",)


if __name__ == "__main__":
    main()
