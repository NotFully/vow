# vow

**Prove one step. The promise holds for every history.**

[![check](https://github.com/NotFully/vow/actions/workflows/check.yml/badge.svg)](https://github.com/NotFully/vow/actions/workflows/check.yml)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
![status](https://img.shields.io/badge/status-experiment-orange)

**English** · [Русский](docs/README.ru.md) · [简体中文](docs/README.zh-CN.md) · [Español](docs/README.es.md) · [Português](docs/README.pt-BR.md) · [Deutsch](docs/README.de.md)

`vow` is a library for [Rattle](https://github.com/anthropics/rattle), Anthropic's Rust-like language whose compiler checks proofs about your code. It is for processes that must keep a promise: orders, refunds, subscriptions, coupons.

- The tickets are bought **at most once**, however often the bank repeats itself.
- **No more money** goes back than was paid.
- After a cancellation, **no charge is decided** until someone resumes.

You prove that a single step keeps the promise. The library proves that every history of commands keeps it, with repeats, late arrivals and restarts, in any order.

> [!WARNING]
> This is an experiment. Rattle is a research preview that is unmaintained and unaudited. Don't trust real money to it.

**Contents:** [Why](#why) · [How it works](#how-it-works) · [Quick start](#quick-start) · [Your first process](#your-first-process) · [Promises](#promises) · [Examples](#examples) · [Using it from your service](#using-it-from-your-service) · [What isn't proved](#what-isnt-proved) · [FAQ](#faq) · [Layout](#layout)

## Why

Payment code rarely breaks on the happy path. It breaks when the bank sends the same notification twice, when a cancellation overtakes a payment, or when a server dies right after it asked for a refund. Tests try some of these orders of events. There are always more of them than tests.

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

Anthropic publishes no binaries, so `setup.sh` downloads the compiler from [rattleup](https://github.com/mikamika06/rattleup), an unofficial build. It checks the SHA-256 that [several people reported](https://github.com/anthropics/rattle/issues/13) after building the same commit themselves. `check.sh` takes about a minute.

## Your first process

Let's build a coupon that gives a discount only as often as its limit allows. Start from the template:

```sh
tools/new.sh promo
```

It has three files. In each, you replace the end and keep the beginning. Copy the unusual symbols from here. The finished version is in [`examples/coupon`](examples/coupon).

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

**2. Write the promises**, as the contract of a function. `is` says that the program follows the spec, from the right start. `limited` says that for any limit and any history, the discounts add up to no more than the limit. `main` just tries it once.

```rust
/// This holds for every limit and every history.
#[total]
pub fn decide(limit: u32, history: &[Command]) -> Vec<Effect>
    ensures is { result ≡ specs.effects specs.step (specs.start limit) history.now }
    ensures limited { specs.total specs.discounts result ≤ limit }
{
    vow::run(State { left: limit }, history)
}

fn main() -> u8 {
    let out = decide(2, &[Command::Use, Command::Use, Command::Use]);
    match out.get(2) {
        Some(Effect::UsedUp) => 0,
        _ => 1,
    }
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

| You typed | It means |
|---|---|
| `ensures` | What holds whenever the function returns |
| `#[total]` | The function always ends, and never panics |
| `ghost` | Only for proofs: it isn't in the program |
| `Affords step Valid left discounts (λ _. 0)` | No step spends more `discounts` than is `left`, and no command earns any |
| `grind_qf`, `omega`, `tt` | "Find the proof yourself": by cases, by arithmetic, or because there is nothing to show |
| `known.run.ensures.value` | What the contract of `vow::run` promised about this call |
| `at_most` | The library's theorem, which goes from one step to every history |

Now build it, and run it:

```sh
tools/build.py examples/promo
bin/promo && echo works
```

**Then break it.** Let a use cost nothing, by writing `left: self.left` in the code and `left = state.left` in the spec. The two still agree, but the promise is gone, and the build fails. Shortened:

```text
[FAILED] promo theorem 4.2s
23 | limited state command ok = grind_qf
      The hypotheses hold, and the goal fails, where it asks for
      `left (step state command).0 + discounts (step state command).1 ≤ left state + 0`,
      at `left (step state command).0` = `1`, `discounts (step state command).1` = `1`,
         `command` = `Use`, `state.left` = `1`, ...
```

It found the case itself: one use is left, a discount is given, and one use is still left.

## Promises

| Promise | Theorem | What you prove of one step |
|---|---|---|
| At most *N* times | `at_most` | Each effect fits in what is left of *N* |
| No more out than in | `covered` | Effects spend only what commands have earned |
| At most *N*, plus what commands allow | `kept` | The same, with something left at the start |
| The same in any part of the history | `within` | The same, and a limit on what can be left |
| Silence after a command | `silent` | The command starts the silence, and no allowed command breaks it |
| Silence until a command | `until` | The same, from the start |
| Later commands never change earlier answers | `earlier` | Nothing: it holds for every process |
| A restart changes nothing | `resumes` | Nothing: it holds for every process |

They are in [`Promises.antt`](vow/lemmas/Promises.antt), with comments. The code side is in [`lib.rt`](vow/src/lib.rt): the trait `Process`, `run`, which turns a history into effects, and `recover`, which turns it into a state.

## Examples

| Example | What is proved |
|---|---|
| [`coupon`](examples/coupon) | A code gives a discount no more often than its limit allows. |
| [`order`](examples/order) | Tickets are bought at most once, and each refund is sent at most once. Refunds never exceed the price or what the bank reported as paid, and nothing is bought or returned before a payment of the right amount. A cancellation before that is final. |
| [`subscription`](examples/subscription) | Each period is charged at most once, and none between a cancellation and the next resume. |
| [`refund`](examples/refund) | The bank is asked at most once for each try, and a new try needs a person's word that the last one sent no money. It is never asked before the ticket's provider agrees. |

To review one, read the `ensures` lines in `src/main.rt` first, then `specs/Lib.antt`: what the promises count, and the step. The machine checks that the code does the same.

## Using it from your service

`order`, `subscription` and `refund` are also programs that read commands as text and print effects, so any language can call them. There is a small [Python client](python/vow_client.py):

```python
from vow_client import Core

refund = Core("refund")
refund.decide("external 5000", ["next", "provider_accepted", "next"])          # ("send_back", 1, 5000)
refund.decide("external 5000", ["next", "provider_accepted", "next", "next"])  # ("check_by_hand", 1)
```

In the second call the host, which is your service, died after `send_back` and doesn't know whether the bank heard it. The core won't ask the bank again. It sends a person to look.

**The core is only as good as the host around it.** Four rules keep the promises true outside it:

1. **Store the command and get its decision in one transaction, under a lock.** Otherwise two workers read the same history, and both send the money.
2. **Perform only the effect of your own command.** The others belong to whoever stored them.
3. **Name the source of each incoming command**, such as the id of a webhook, and store it once. That it came before doesn't mean that its effect was performed.
4. **Plan for a crash or a timeout between deciding and performing.** If the other side takes an idempotency key, perform the effect again under the same key, before anything newer and before the key expires. If it doesn't, never repeat it, and let a person look.

[`vow_journal.py`](python/vow_journal.py) does the first three with SQLite. This is a complete host for refunds, from [`example_host.py`](python/example_host.py), which shows both answers to the fourth:

```python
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
```

[`test_hosts.py`](tests/test_hosts.py) kills these hosts at every point, races two workers and lets the bank and the shop fail. Earlier versions of this README had no lock, and sent the money twice. A person who confirms that no money was sent has to be sure of it: a slow call to the bank may still be under way.

## What isn't proved

- **That anything good happens.** The promises say what never happens. A program that refuses everything would keep them. Only `is` rules that out, and it is as good as the step in the spec, so read that too.
- **The host.** The core only decides. The example hosts are tested, not proved.
- **What you didn't promise.** Break your code on purpose, as [`test_mutants.py`](tests/test_mutants.py) does, and see whether a promise notices.
- **The text around the core.** `host.rt` is proved memory safe. That it reads and prints the right thing is only tested.
- **Rattle.** You trust its front end, its proof checker and its model of x86, which [have known holes](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md), and here also the prebuilt compiler and its recorded proofs of the standard library.

The examples are small on purpose. An order paid in parts goes to a person. A billing period that arrives after a later one is given up. A resume that is delivered late resumes the subscription, unless its source is known.

## FAQ

**Can I use it in production?** Not to make decisions about real money. You can run it beside your own code, compare the two, and log where they differ.

**Is this a new idea?** No. It is an inductive invariant over a state machine, which people have long proved in TLA+, Dafny, Coq and Lean, and the shape of a process is close to the [decider](https://equinox-project.github.io/equinox-js/docs/core-concepts/decider) of event sourcing. In Rattle, [pest](https://github.com/elecnix/pest) proves "asked once" for its own recovery journal, and [rattle-ledger](https://github.com/asdat/rattle-ledger) checks refunds with Z3. `vow` packages the technique, so that you prove one step and get a program.

**Why is the step written twice?** Once to run, and once to read. The build proves that they agree, which catches slips. It can't catch a mistake that is in both, and that is what the promises are for.

**Do I have to know how to write proofs?** Less than you might fear. In the examples nearly every fact about a step is one call of a tactic. The hard part is to choose the right promise and budget.

**Why not just write tests?** Do both. Even random tests check some histories. A proof covers all of them, but only for what you promised.

**How do I call my own process from Python?** Copy `src/host.rt` from [`examples/subscription`](examples/subscription), change the words that it reads and prints, and call it from `main` as that example does.

**Is it fast?** A call from Python takes about a millisecond, most of it to start the program. Each call replays the whole history, so this suits an order with dozens of commands and not a log with millions.

**Can the state hold a list?** Not yet, since states and commands have to be `Copy`. Run one process for each item instead, as `refund` does for each ticket.

**What about macOS, Windows or ARM?** They aren't supported here.

**A proof fails, and I don't see why.** Read the values in the message first, since they often are a real bug. If they are impossible, the proof lacks a fact. Put it in place of `Valid`, as `Costs` does in [the proof of `refund`](examples/refund/proofs/Lib.antt). Rattle's own [skill for writing proofs](https://github.com/anthropics/rattle/blob/main/skills/rattle/SKILL.md) is a good reference.

## Layout

| Path | Contents |
|---|---|
| `vow/` | The library: code, specs, lemmas and proofs |
| `examples/`, `template/` | The processes above, and the start of yours |
| `python/` | The client, the journal and the example hosts |
| `tests/` | Random histories against plain models, crashes and races, and planted bugs |
| `tools/` | The installer, the template tool, and a build without Bazel |

`./check.sh` proves and tests everything. `./check.sh --full` also plants bugs, each of which has to be refused.

## License

[Apache-2.0](LICENSE). This project is unofficial, and isn't affiliated with Anthropic.
