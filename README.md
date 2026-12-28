# vow

**Prove one step. The promise holds for every history.**

[![check](https://github.com/NotFully/vow/actions/workflows/check.yml/badge.svg)](https://github.com/NotFully/vow/actions/workflows/check.yml)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
![status](https://img.shields.io/badge/status-experiment-orange)

**English** · [Русский](docs/README.ru.md) · [简体中文](docs/README.zh-CN.md) · [Español](docs/README.es.md) · [Português](docs/README.pt-BR.md) · [Deutsch](docs/README.de.md)

- **You write Rattle?** Take `vow`, the library: the compiler proves that your process keeps its promises.
- **You write Python?** Take [`vow-check`](docs/CHECK.md), `pip install vow-check`: it crashes, repeats and races your code to find where it breaks. No Rattle needed.

`vow` is a library for [Rattle](https://github.com/anthropics/rattle), Anthropic's Rust-like language whose compiler checks proofs about your code. It is for processes where something must never happen twice, too often, too late or without permission: bookings, approvals, jobs, payments, the actions of an AI agent.

- A seat, a table or a username has **one holder at a time**. Who was told "it is yours until eight" can confirm it until eight.
- A dangerous action runs **only after a yes** to that very question, and once.
- A job is tried **as often as you allow** and no more, and never again once a worker says that it is done.
- **No more money** goes back than was paid, however often the bank repeats itself.

You prove that a single step keeps the promise. The library proves that every history of commands keeps it, with repeats, late arrivals and restarts, in any order.

> [!WARNING]
> This is an experiment. Rattle is a research preview that is unmaintained and unaudited. Don't trust real money to it.

**Contents:** [Why](#why) · [How it works](#how-it-works) · [Quick start](#quick-start) · [Check your own code](#check-your-own-code) · [What it fits](#what-it-fits) · [Your first process](#your-first-process) · [Promises](#promises) · [Examples](#examples) · [Using it from your service](#using-it-from-your-service) · [Building with Bazel](#building-with-bazel) · [What isn't proved](#what-isnt-proved) · [FAQ](#faq) · [Layout](#layout)

## Why

Such code rarely breaks on the happy path. It breaks when a notification comes twice, when a cancellation overtakes a payment, when two customers want the same seat, or when a server dies halfway. Tests try some of these orders of events. There are always more of them than tests.

With `vow` you write the rule down once, as a promise. The compiler then either proves it for every possible order of events, or refuses to build the program and often shows values that break it.

## How it works

A process is a **state**, the **commands** that come in, and the **effects** that go out. One pure function, the **step**, takes a state and a command, and gives the next state and an effect.

```text
history of commands     →  your step  →  effects
your proof of one step  →  vow        →  the promise holds for every history
```

**A promise is a budget.** Each effect spends some of it, a command may earn some, and no step can overdraw it. "At most 3 discounts" is a budget of 3 that nothing refills. "Never return more than was paid" is an empty budget that only payments fill.

If no single step can overdraw the budget, no history can. That is the theorem that `vow` proves for you.

## Quick start

You need x86-64 Linux with AVX2, Python 3.9 or later, `curl`, `zstd`, about 5 GB of disk and a few GB of free memory.

```sh
git clone https://github.com/NotFully/vow && cd vow
tools/setup.sh
./check.sh
```

Anthropic publishes no binaries, so `setup.sh` downloads the compiler from [rattleup](https://github.com/mikamika06/rattleup), an unofficial build. It checks the SHA-256 that [several people reported](https://github.com/anthropics/rattle/issues/13) after building the same commit themselves. `check.sh` takes a few minutes.

## Check your own code

Does your code survive a crash, a repeated message and a race? `vow-check` is a Python package that finds out, and you write no rules for it. It runs a few workers on **your** code, stops them at any line and before database queries, lets them die, and sends messages twice. Then it compares the end with what the same messages leave when nothing goes wrong. You need no Rattle, no compiler and no proof.

```sh
pip install vow-check
```

```python
from vow_check import check_handler

def test_payments_survive_anything():
    def make(world):
        path = world.folder / "shop.db"
        wallet.set_up(path)                                    # empty storage, new for each run
        handle = lambda message: wallet.top_up(path, message.id)   # your code
        state = lambda: wallet.balances(path)                  # what your storage holds
        return handle, state

    check_handler(make)
```

```text
The end is one that no calm run gives.
  It is           [(200,)]
  One at a time:  [(100,)]

  1. worker 1 gets message-1
  2. worker 2 gets message-1 again
  3. worker 1 stands still
       at wallet.py:19  `db.execute("UPDATE wallet SET balance = balance + 100")`
  4. worker 2 comes to its end
  5. worker 1 ends with IntegrityError: UNIQUE constraint failed: seen.id
```

`check_handler` compares your code with itself, so it doesn't see what is wrong even on a calm day. Where money and bookings are at stake, a **proved** core is the judge: `check_job` for what must not be done twice, such as an email or a call to a bank, `check_refund` for money that goes back, `check_order` for what is sent once it is paid, `check_booking` for what one customer at a time may have, `check_approval` for what a person has to say yes to first, `check_subscription` for what is charged each month, `check_agent` for the budget and the stop of an AI agent, and `check_limit` for what there is only so much of. `check_rule` takes a rule of your own. `vow-check log events.jsonl` looks for the same mistakes in a log of what has already happened, whatever language wrote it.

Workers are threads by default. With `processes=True`, in `check_handler` and `check_rule`, they are [real processes](docs/CHECK.md#real-processes) that die by `kill -9`, which also finds a lock file that nobody removes and a `threading.Lock` that guards only one process.

`world.proxy("localhost:5432")` stands between your code and its database, and [cuts the connection](docs/CHECK.md#cut-connections): before a request arrives, or after `COMMIT` went through and before the answer. It works for Postgres, Redis and HTTP.

It goes through the places to stop one after the other, and tries more at random. "Nothing found" is a good sign and not a proof. On macOS, Windows and ARM, plain models of the same rules are the judge. [The guide](docs/CHECK.md) has the rest.

## What it fits

Look for a sentence with "never" or "at most" in it, about one thing that has a life of its own.

| Your case | Start from |
|---|---|
| A numbered seat, a table, a hotel room for one night, a fixed time with a doctor, a username | [`booking`](examples/booking) |
| Goods in a warehouse, connections, licences: many things of one kind | [`stock`](examples/stock) |
| A deployment, a payout or a deletion that needs a yes each time | [`approval`](examples/approval) |
| A task in a queue, a webhook to deliver, an email to send, anything with retries | [`job`](examples/job) |
| A budget and one-time permissions for what an AI agent or a script asks your host to do | [`agent`](examples/agent) |
| A limit on uses: coupons, invitations, free trials | [`coupon`](examples/coupon) |
| Something regular that people can stop: billing, newsletters, reminders | [`subscription`](examples/subscription) |
| Money that comes in and goes back | [`order`](examples/order), [`refund`](examples/refund) |

`tools/new.sh NAME EXAMPLE` starts yours from a copy of any of them.

It doesn't fit everything:

- **"It will happen in the end."** It proves that a job starts no more than five times, and not that it succeeds once.
- **Rules about many things at once.** The state can't hold a list yet. Four seats together are four bookings, and your host has to drop them all if it can't get each.
- **Calculations, reports and search.** They have no commands and no promises.

## Your first process

Let's build a coupon that gives a discount only as often as its limit allows. Start from the template:

```sh
tools/new.sh promo
```

It has four files. In each, you replace the end and keep the beginning. Copy the unusual symbols from here. The finished version is in [`examples/coupon`](examples/coupon).

**1. Write the step.** In `src/main.rt`, replace everything below `use vow::Process;` with this and the block after it.

```rust
#[derive(Clone, Copy)]
pub enum Command { Use }

#[derive(Clone, Copy)]
pub enum Effect { Discount, UsedUp }

#[derive(Clone, Copy)]
pub struct State { left: u32 }

impl Process for State {
    type Command = Command;
    type Effect = Effect;
    ghost valid = { specs.Valid };
    ghost step = { specs.step };

    #[total]
    fn apply(self, command: Command) -> (State, Effect) {
        match command {
            Command::Use => {
                if self.left == 0 {
                    return (self, Effect::UsedUp);
                }
                (State { left: self.left - 1 }, Effect::Discount)
            }
        }
    }
}
```

**2. Write the promises**, as the contract of a function. `is` says that the program follows the spec, from the right start. `limited` says that for any limit and any history, the discounts add up to no more than the limit. `main` runs it as a program, in the words of step 5.

```rust
/// This holds for every limit and every history.
#[total]
pub fn decide(limit: u32, history: &[Command]) -> Vec<Effect>
    ensures is { result ≡ specs.effects specs.step (specs.start limit) history.now }
    ensures limited { specs.total specs.discounts result ≤ limit }
{
    vow::run(State { left: limit }, history)
}

#[unconfined]
#[partial]
fn main() -> u8 {
    host::serve()
}
```

**3. Say what is right.** In `specs/Lib.antt`, replace everything below `Valid _ = ⊤`. This has the start and the step once more, as mathematics, and what the promise counts.

```antt
abbrev pub start : ℕ → State
start limit = record { left = limit }

-- The same step as `apply`, which the build compares with the code.
abbrev pub step : State → Command → State × Effect
step state types.Command.Use =
    cond (eqb state.left 0) (state, types.Effect.UsedUp) (record { left = state.left - 1 }, types.Effect.Discount)

-- What the promise counts.
abbrev pub discounts : Effect → ℕ
discounts types.Effect.Discount = 1
discounts types.Effect.UsedUp = 0
```

**4. Name the budget and prove one step.** In `proofs/Lib.antt`, replace everything below `stays _ _ _ = tt`. Here the budget is just what is left of the limit.

```antt
-- The budget is what is left of the limit.
abbrev left : State → ℕ
left state = state.left

-- The one thing to prove: a single step doesn't overdraw it.
limited : Affords step Valid left discounts (λ _. 0)
limited state command ok = grind_qf

pub decide-returns-clause-limited {𝓁} : decide-returns-clause-limited-goal {𝓁}
decide-returns-clause-limited known =
    rw known.run.ensures.value (
      at_most step Valid left discounts stays limited _ known.args.history.now tt known.args.limit omega)
```

The imports at the top of this file still have the template's names, so change two of them: `notices` → `discounts`, `decide-returns-clause-once-goal` → `decide-returns-clause-limited-goal`.

**5. Give it words**, so that any language can use it. In `src/host.rt`, replace everything below the line that starts with `use crate::`. The library does the rest of the reading and printing.

```rust
fn start(line: &str) -> Option<u32> {
    line.strip_prefix("coupon ")?.parse().ok()
}

fn command(line: &str) -> Option<Command> {
    if line == "use" { Some(Command::Use) } else { None }
}

fn show(effect: Effect) -> String {
    match effect {
        Effect::Discount => String::from("discount"),
        Effect::UsedUp => String::from("used_up"),
    }
}

#[unconfined]
pub fn serve() -> u8 {
    vow::text::serve(start, command, |limit, history| decide(limit, history), show)
}
```

| You typed | It means |
|---|---|
| `ensures` | What holds whenever the function returns |
| `#[total]` | The function always ends, and never panics |
| `ghost` | Only for proofs: it isn't in the program |
| `Affords step Valid left discounts (λ _. 0)` | No step spends more `discounts` than is `left`, and no command earns any |
| `grind_qf`, `omega`, `tt` | "Find the proof yourself": by cases, by arithmetic, or because there is nothing to show |
| `known.run.ensures.value` | What the contract of `vow::run` promised about this call |
| `at_most` | The library's theorem, which goes from one step to every history |

Now build it, and ask it about three uses of a coupon with a limit of 2:

```sh
tools/build.py examples/promo
printf 'coupon 2\nuse\nuse\nuse\n\n' | bin/promo   # discount, discount, used_up
```

**Then break it.** Let a use cost nothing, by writing `left: self.left` in the code and `left = state.left` in the spec. The two still agree, but the promise is gone, and the build fails. Shortened:

```text
[FAILED] promo theorem 4.2s
29 | limited state command ok = grind_qf
      The hypotheses hold, and the goal fails, where it asks for
      `left (step state command).0 + discounts (step state command).1 ≤ left state + 0`,
      at `left (step state command).0` = `1`, `discounts (step state command).1` = `1`,
         `command` = `Use`, `state.left` = `1`, ...
```

It found the case itself: one use is left, a discount is given, and one use is still left.

## Promises

| Promise | Theorem | What you prove of one step | See |
|---|---|---|---|
| At most *N* times | `at_most` | Each effect fits in what is left of *N* | [`coupon`](examples/coupon) |
| No more out than in | `covered` | Effects spend only what commands have earned | [`order`](examples/order) |
| The same in any part of the history, with a start of *N* | `kept`, `within` | The same, and a limit on what can be left | [`refund`](examples/refund) |
| The same, but only what was asked **and** granted counts | `settled`, `spent`, `balanced` | The same, for a command together with its answer | [`stock`](examples/stock) |
| Silence after a command | `silent` | The command starts the silence, and no allowed command breaks it | [`subscription`](examples/subscription) |
| Silence until a command | `until` | The same, from the start | [`refund`](examples/refund) |
| Silence after an answer, such as "it is yours" | `since` | The answer starts the silence, and no allowed command breaks it | [`booking`](examples/booking) |
| Silence after a command or an answer, for ever | `for_good`, `onward` | The same | [`agent`](examples/agent) |
| After an answer, a later command gets the answer that was promised | `calm_since`, `remains` | The same, and how that command is answered | [`booking`](examples/booking) |
| Later commands never change earlier answers | `earlier` | Nothing: it holds for every process |  |
| A restart changes nothing | `resumes` | Nothing: it holds for every process |  |

They are in [`Promises.antt`](vow/lemmas/Promises.antt), with comments. The code side is in [`lib.rt`](vow/src/lib.rt): the trait `Process`, `run`, which turns a history into effects, and `recover`, which turns it into a state.

## Examples

| Example | What is proved |
|---|---|
| [`coupon`](examples/coupon) | A code gives a discount no more often than its limit allows. |
| [`booking`](examples/booking) | One customer at a time holds it, until the deadline that they were told, and until then they can confirm it. No hold lasts longer than your limit, however often they ask. After the deadline the answer isn't yes, unless they have confirmed or asked for more time. What is confirmed is theirs until they cancel it. |
| [`stock`](examples/stock) | In any part of the history no more is given than there is, plus what came back. Returns that were refused don't count. |
| [`approval`](examples/approval) | Each question has a number. The action needs the question first and a yes to it after that, and is allowed once. A revocation ends every question that was asked before it. |
| [`job`](examples/job) | It starts at most as often as the limit says, and once more for each time that a person allows it. While a try runs, nobody else starts until it is said to have failed. Once a worker that was told to run it says that it is done, nothing starts again. |
| [`agent`](examples/agent) | What it gets adds up to no more than the budget, with dangerous actions at the price that is paid. Each of those needs a question first and a yes to it after that, and the yes is good for that action at that cost, once. After a stop it gets nothing. |
| [`order`](examples/order) | Tickets are bought at most once, and each refund is sent at most once. Refunds never exceed the price or what the bank reported as paid, and nothing is bought or returned before a payment of the right amount. A cancellation before that is final. |
| [`subscription`](examples/subscription) | Each period is charged at most once, and none between a cancellation and the next resume. |
| [`refund`](examples/refund) | The bank is asked at most once for each try, and a new try needs a person's word that the last one sent no money. It is never asked before the ticket's provider agrees. |

To review one, read the `ensures` lines in `src/main.rt` first, then `specs/Lib.antt`: what the promises count, and the step. The machine checks that the code does the same.

## Using it from your service

Each process is also a program that reads commands as text and prints effects, so any language can call it. There is a small [Python client](python/vow_core):

The programs and a journal for Python, on Linux and macOS: `pip install vow-core`.

```python
from vow_core import Core

refund = Core("refund")
refund.decide("external 5000", ["next", "provider_accepted", "next"])          # ("send_back", 1, 5000)
refund.decide("external 5000", ["next", "provider_accepted", "next", "next"])  # ("check_by_hand", 1)
```

In the second call the host, which is your service, died after `send_back` and doesn't know whether the bank heard it. The core won't ask the bank again. It sends a person to look.

Your own process works the same: build it, and write `Core("promo").decide("coupon 2", ["use"])`. The words are those of its `src/host.rt`.

**The core is only as good as the host around it**, and that is where things go wrong. Read [the rules for hosts](docs/HOST.md) before you write one. [`vow_core.Journal`](python/vow_core/journal.py) keeps most of them for you, and [`example_host.py`](python/example_host.py) has complete hosts for a refund, an order, a subscription, a job, an approval, an agent, a booking and a stock.

## Building with Bazel

`vow` is a Bazel module too, for Rattle's own rules. Rattle isn't in any registry, so you need a checkout of it at the commit that `tools/setup.sh` names, `3237c1496`, with the compiler in its `rattle/build/rattle`. Rattle's Bazel module is the `rattle/` folder of that checkout, not its root, so that's the path to give. Then:

```sh
bazel build //... --override_module=rattle=/path/to/rattle/rattle
```

This proves the library and every example, and fails where a proof does, just as `tools/build.py` does. The programs are in `bazel-bin/examples/`, and `bazel-bin/examples/coupon/coupon` answers as `bin/coupon` does. A process that `tools/new.sh` starts builds as `//examples/promo`.

In your own module, depend on `vow` and say where Rattle is, since only your module can:

```python
# MODULE.bazel
bazel_dep(name = "vow", version = "0.2.0")
bazel_dep(name = "rattle")
local_path_override(module_name = "rattle", path = "/path/to/rattle/rattle")
```

A `git_override` of Rattle at `3237c1496` works too, with `strip_prefix = "rattle"`, as long as `--@rattle//bazel:rattle` points at a compiler, since the compiler isn't in git.

```python
# BUILD.bazel
load("@rattle//bazel:rules.bzl", "rattle_binary")

rattle_binary(
    name = "promo",
    deps = ["@vow//vow", "@rattle//library/std"],
)
```

Your build checks the proofs of `vow` again, as it does those of Rattle's standard library. Nothing else changes: `tools/setup.sh`, `tools/build.py` and `./check.sh` work as before, without Bazel.

## What isn't proved

- **That anything good happens.** Nearly every promise says what never happens. A program that refuses everything would keep those. Mostly only `is` rules that out, and it is as good as the step in the spec, so read that too.
- **The host.** The core only decides. The example hosts are tested, not proved.
- **What you didn't promise.** Break your code on purpose, as [`test_mutants.py`](tests/test_mutants.py) does, and see whether a promise notices.
- **The text around the core.** `host.rt` is proved memory safe. That it reads and prints the right thing is only tested.
- **Rattle.** You trust its front end, its proof checker and its model of x86, which [have known holes](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md), and here also the prebuilt compiler and its recorded proofs of the standard library.

The examples are small on purpose. Times are what the host says they are. A stock doesn't know who has what, so your host checks each return. A worker that the host has given up on may still be at it while the next one starts. An order paid in parts goes to a person, and a billing period that arrives after a later one is given up.

## FAQ

**Can I use it in production?** Not to make decisions about real money. You can run it beside your own code, compare the two, and log where they differ.

**Is this a new idea?** No. It is induction over a state machine, as people have long done in TLA+, Dafny, Coq and Lean, and a process is close to the [decider](https://equinox-project.github.io/equinox-js/docs/core-concepts/decider) of event sourcing. `vow` packages it, so that you prove one step and get a program.

**Why is the step written twice?** Once to run, and once to read. The build proves that they agree, which catches slips. It can't catch a mistake that is in both, and that is what the promises are for.

**Do I have to know how to write proofs?** Less than you might fear. In the examples nearly every fact about a step is one call of a tactic. The hard part is to choose the right promise and budget.

**Why not just write tests?** Do both. Even random tests check some histories. A proof covers all of them, but only for what you promised.

**Is it fast?** A call from Python takes about a millisecond, most of it to start the program. Each call replays the whole history, so this suits an order with dozens of commands and not a log with millions.

**Can the state hold a list?** Not yet, since states and commands have to be `Copy`. Run one process for each item instead, as `refund` does for each ticket.

**What about macOS, Windows or ARM?** Rattle proves programs for x86-64 Linux only, so you need that to write a process of your own. The package [`vow-core`](python/vow_core) also runs on a Mac and on ARM Linux. There only the logic is proved: the ordinary Rust compiler builds the programs from the same proved code, and that they answer the same as the proved ones is tested. Windows isn't supported.

**A proof fails, and I don't see why.** Read the values in the message first, since they often are a real bug. If they are impossible, the proof lacks a fact about the state. Write it into `Valid` in the spec, as [`job`](examples/job) does with `job.tries ≤ job.limit`. Then `stays` needs `grind_qf` instead of `tt`, and the last proofs `omega` instead of their `tt`. Rattle's own [skill for writing proofs](https://github.com/anthropics/rattle/blob/main/skills/rattle/SKILL.md) is a good reference.

## Layout

| Path | Contents |
|---|---|
| `vow/` | The library: code, specs, lemmas and proofs |
| `examples/`, `template/` | The processes above, and the start of yours |
| `python/`, `docs/` | The client, the journal and the example hosts, and the rules for yours |
| `tests/` | Random histories against plain models, crashes and races, and planted bugs |
| `tools/` | The installer, the template tool, and a build without Bazel |
| `MODULE.bazel`, `BUILD.bazel` | The same build [with Bazel](#building-with-bazel) |

`./check.sh` proves and tests everything. `./check.sh --full` also plants bugs, each of which has to be refused.

## License

[Apache-2.0](LICENSE). This project is unofficial, and isn't affiliated with Anthropic.
