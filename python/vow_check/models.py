"""The rules of the nine cores once more, as plain Python, for computers that can't run the proved programs.

Nothing here is proved. tests/test_programs.py compares each with its proved program on 20,000 random histories.
"""

def order(start, commands):
    due = int(start.split()[1])
    paid, cancelled, returned, refunds = None, False, 0, 0
    for command in commands:
        name, *numbers = command.split()
        numbers = [int(n) for n in numbers]
        if name == "cancel":
            effect = "refused" if paid is not None else "repeat" if cancelled else "cancelled"
            cancelled = cancelled or paid is None
            yield (effect,)
        elif name == "pay":
            if paid == numbers[0]:
                yield ("repeat",)
            elif paid is not None or cancelled or numbers[1] != due:
                yield ("review", numbers[0])
            else:
                paid = numbers[0]
                yield ("issue",)
        elif paid is not None and numbers[0] <= refunds:
            yield ("repeat",)
        elif paid is None or numbers[0] != refunds + 1 or not 0 < numbers[1] <= due - returned:
            yield ("refused",)
        else:
            refunds += 1
            returned += numbers[1]
            yield ("send_back", refunds, numbers[1])


def subscription(_start, commands):
    last, active = -1, True
    for command in commands:
        name, *numbers = command.split()
        if name != "due":
            active = name == "resume"
            yield ("resumed" if active else "cancelled",)
        elif not active:
            yield ("inactive",)
        elif int(numbers[0]) <= last:
            yield ("past",)
        else:
            last = int(numbers[0])
            yield ("charge", last)


def refund(start, commands):
    kind, price = start.split()
    moves = {
        ("new", "next"): ("asked", "ask_provider"),
        ("asked", "next"): ("asked", "ask_provider"),
        ("asked", "provider_accepted"): ("accepted", "go_on"),
        ("asked", "provider_refused"): ("new", "refused"),
        ("accepted", "next"): ("at_bank", "send_back"),
        ("accepted", "bank_done"): ("at_bank", "check_by_hand"),
        ("at_bank", "next"): ("at_bank", "check_by_hand"),
        ("at_bank", "bank_failed"): ("at_bank", "check_by_hand"),
        ("at_bank", "bank_done"): ("done", "done"),
    }
    stage, tries = "new" if kind == "external" else "accepted", 0
    for command in commands:
        if stage == "at_bank" and command.startswith("not_sent"):
            confirmed = int(command.split()[1]) == tries
            stage, effect = ("accepted", "go_on") if confirmed else (stage, "check_by_hand")
        else:
            stage, effect = moves.get((stage, command), (stage, "done" if stage == "done" else "go_on"))
        tries += effect == "send_back"
        yield {"send_back": (effect, tries, int(price)), "check_by_hand": (effect, tries)}.get(effect, (effect,))


def coupon(start, commands):
    left = int(start.split()[1])
    for _ in commands:
        yield ("discount",) if left else ("used_up",)
        left = max(left - 1, 0)


def booking(start, commands):
    longest = int(start.split()[1])
    owner, since, end = None, None, None  # end is None once it is booked
    for command in commands:
        name, who, *times = command.split()
        who, times = int(who), [int(t) for t in times]
        if name == "hold":
            now, until = times
            if until <= now:
                yield ("bad_time",)
            elif owner is not None and end is None:
                yield ("yours", who) if owner == who else ("taken",)
            elif owner is None or end <= now:
                owner, since, end = who, now, min(until, now + longest)
                yield ("holds", who, since, end)
            elif owner != who:
                yield ("busy", end)
            else:
                end = max(end, min(until, since + longest) if since < until else until)
                yield ("holds", who, since, end)
        elif owner != who or name == "drop" and end is None or name == "cancel" and end is not None:
            yield ("not_yours",)
        elif name != "confirm":
            owner = None
            yield ("freed",)
        elif end is None:
            yield ("yours", who)
        elif end <= times[0]:
            yield ("expired",)
        else:
            end = None
            yield ("booked", who)


def stock(start, commands):
    capacity = int(start.split()[1])
    out = 0
    for command in commands:
        name, number = command.split()
        number = int(number)
        if number == 0 or name == "return" and number > out:
            yield ("refused",)
        elif name == "return":
            out -= number
            yield ("returned", number)
        elif out + number > capacity:
            yield ("not_enough",)
        else:
            out += number
            yield ("given", number)


def approval(_start, commands):
    number, stage = 1, "idle"
    for command in commands:
        name, *question = command.split()
        if name == "run":
            if stage == "approved":
                yield ("execute", number)
                number, stage = number + 1, "idle"
            else:
                stage = "asked"
                yield ("ask_person", number)
        elif name == "revoke":
            number, stage = number + 1, "idle"
            yield ("revoked",)
        elif stage == "idle" or int(question[0]) != number:
            yield ("stale",)
        else:
            stage = "approved"
            yield ("approved", number)


def job(start, commands):
    limit = int(start.split()[1])
    tries, stage = 0, "waiting"
    for command in commands:
        name, *number = command.split()
        number = int(number[0]) if number else None
        if name == "next":
            if stage == "waiting" and tries >= limit:
                stage = "failed"
            if stage == "waiting":
                tries, stage = tries + 1, "running"
                yield ("run", tries)
            else:
                yield {"running": ("busy", tries), "finished": ("finished",), "failed": ("give_up", tries)}[stage]
        elif name == "done" and 1 <= number <= tries:
            stage = "finished"
            yield ("finished",)
        elif name == "failed" and stage == "running" and number == tries:
            stage = "failed" if tries >= limit else "waiting"
            yield ("give_up", tries) if stage == "failed" else ("retry",)
        elif name == "one_more" and stage == "failed" and number == tries:
            limit, stage = tries + 1, "waiting"
            yield ("retry",)
        else:
            yield ("stale",)


def agent(start, commands):
    left, stopped, number, about, confirmed = int(start.split()[1]), False, 0, None, False
    for command in commands:
        name, *numbers = command.split()
        numbers = [int(n) for n in numbers]
        stopped = stopped or name == "stop"
        if stopped:
            yield ("stopped",)
        elif name == "confirm":
            confirmed = confirmed or about is not None and numbers[0] == number
            yield ("confirmed", number) if about is not None and numbers[0] == number else ("stale",)
        elif numbers[-1] > left:
            yield ("over_budget",)
        elif name == "spend":
            left -= numbers[0]
            yield ("allow",)
        elif confirmed and numbers == about:
            left -= numbers[1]
            yield ("perform", number, *about)
            about, confirmed = None, False
        else:
            if numbers != about:
                number, about, confirmed = number + 1, numbers, False
            yield ("ask_person", number, *about)


MODELS = {model.__name__: model for model in (order, subscription, refund, coupon, booking, stock, approval, job, agent)}
