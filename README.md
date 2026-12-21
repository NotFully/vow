# vow

**Prove one step. Get every history.**

[![check](https://github.com/NotFully/vow/actions/workflows/check.yml/badge.svg)](https://github.com/NotFully/vow/actions/workflows/check.yml)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
![status](https://img.shields.io/badge/status-experiment-orange)

**English** · [Русский](docs/README.ru.md) · [简体中文](docs/README.zh-CN.md) · [Español](docs/README.es.md) · [Português](docs/README.pt-BR.md) · [Deutsch](docs/README.de.md)

`vow` is a library for [Rattle](https://github.com/anthropics/rattle), Anthropic's verified Rust-like language. It is for processes that must keep a promise: orders, refunds, subscriptions, coupons.

- The tickets are bought **at most once**, however often the bank repeats itself.
- **No more money** goes back than came in.
- After a cancellation, **nothing** is charged.

You prove that a single step keeps the promise. The library proves that every history of commands keeps it, with repeats, late arrivals and restarts, in any order.

> [!WARNING]
> This is an experiment. Rattle is a research preview that is unmaintained and unaudited. Don't trust real money to it.

**Contents:** [Why](#why) · [How it works](#how-it-works) · [Quick start](#quick-start) · [Your first process](#your-first-process) · [Promises](#promises) · [Examples](#examples) · [Using it from your service](#using-it-from-your-service) · [What isn't proved](#what-isnt-proved) · [FAQ](#faq) · [Layout](#layout)

## Why

Payment code rarely breaks on the happy path. It breaks when the bank sends the same notification twice, when a cancellation overtakes a payment, or when a server dies right after it asked for a refund. Tests try some of these orders of events. There are always more of them than tests.

With `vow` you write the rule down once, as a promise. The compiler then either proves it for every possible order of events, or refuses to build the program and usually shows values that break it.

## How it works

A process is a **state**, the **commands** that come in, and the **effects** that go out. One pure function, the **step**, takes a state and a command, and gives the next state and an effect.

```mermaid
flowchart LR
    C["History of commands"] --> S["Step (you write it)"]
    S --> E["Effects"]
    S -- "next state" --> S
    P["Proof about one step (you)"] --> V["vow"]
    V --> T["The promise holds for every history"]
```

**A promise is a budget.** Each effect spends some of it, some effects may earn it back, and no step can overdraw it. "At most 3 discounts" is a budget of 3 that nothing refills. "Never return more than was paid" is an empty budget that only a payment fills.

If no single step can overdraw the budget, no history can. That is the theorem that `vow` proves for you.

## Quick start

You need x86-64 Linux with AVX2, Python 3.9 or later, `curl`, `zstd`, about 5 GB of disk and a few GB of free memory.

```sh
git clone https://github.com/NotFully/vow && cd vow
tools/setup.sh
./check.sh
```

`setup.sh` downloads an unofficial prebuilt compiler, since Anthropic publishes no binaries, and checks its SHA-256 against the one that several independent builds of the same commit reported. `check.sh` takes about a minute.

## Your first process

Let's build a coupon that gives a discount only as often as its limit allows. Start from the template:

```sh
tools/new.sh promo
```

The finished version is in [`examples/coupon`](examples/coupon), so you can compare.

**1. Write the step**, in `src/main.rt`. It is ordinary Rust-like code.

```rust
#[derive(Clone, Copy)]
pub enum Command { Use }

#[derive(Clone, Copy)]
pub enum Effect { Nothing, Discount }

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
                    return (self, Effect::Nothing);
                }
                (State { left: self.left - 1 }, Effect::Discount)
            }
        }
    }
}
```

This replaces the types and the step of the template.

**2. Write the promise**, as the contract of a function in the same file. It says that for any limit and any history, the discounts add up to no more than the limit. `main` just tries it once.

```rust
#[total]
pub fn decide(limit: u32, history: &[Command]) -> Vec<Effect>
    ensures limited { specs.total specs.discounts result ≤ limit }
{
    vow::run(State { left: limit }, history)
}

fn main() -> u8 {
    let out = decide(2, &[Command::Use, Command::Use, Command::Use]);
    match out.get(2) {
        Some(Effect::Nothing) => 0,
        _ => 1,
    }
}
```

**3. Say the same in the spec**, in `specs/Lib.antt`. This is the file that a person reviews. It has the step once more, as mathematics, and what the promise counts. The build proves that your code does exactly this.

```antt
-- The same step as `apply`, which the build compares with the code.
abbrev pub step : State → Command → State × Effect
step state types.Command.Use =
    cond (eqb state.left 0) (state, types.Effect.Nothing) (record { left = state.left - 1 }, types.Effect.Discount)

-- What the promise counts.
abbrev pub discounts : Effect → ℕ
discounts = elim [ types.Effect.Discount ↦ 1 | types.Effect.Nothing ↦ 0 ]
```

**4. Name the budget and prove one step**, in `proofs/Lib.antt`. Here the budget is just what is left of the limit. `grind_qf` is a tactic that goes through the cases by itself.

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
      at_most step Valid left discounts stays limited _ known.args.history.now omega known.args.limit omega)
```

The last lines hand this to `at_most`, one of the library's theorems, which does the rest.

The imports at the top of this file still have the template's names, so change two of them: `notices` → `discounts`, `decide-returns-clause-once-goal` → `decide-returns-clause-limited-goal`.

Now build it, and run it:

```sh
tools/build.py examples/promo
bin/promo && echo works
```

**Then break it.** Let a use cost nothing, by writing `left: self.left` in the code and `left = state.left` in the spec. The two still agree, but the promise is gone, and the build fails:

```text
[FAILED] promo theorem 2.6s
24 | limited state command ok = grind_qf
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
| No more out than in | `covered` | The budget starts empty, and only income fills it |
| Silence after a command | `silent` | The command starts the silence, and no allowed command breaks it |
| Silence until a command | `still` | The same, from the start |
| A restart changes nothing | `resumes` | Nothing: it holds for every process |

They are in [`Promises.antt`](vow/lemmas/Promises.antt), with comments. The code side is in [`lib.rt`](vow/src/lib.rt): the trait `Process`, `run`, which turns a history into effects, and `recover`, which turns it into a state.

## Examples

| Example | What is proved |
|---|---|
| [`coupon`](examples/coupon) | A code gives no more discounts than its limit. |
| [`order`](examples/order) | Tickets are bought at most once. Refunds never exceed what was paid. |
| [`subscription`](examples/subscription) | Each period is charged at most once, and none between a cancellation and a resume. |
| [`refund`](examples/refund) | The bank is asked at most once, for no more than the price, and never before the ticket's provider agrees. |

In each, read `specs/Lib.antt` and the `ensures` lines in `src/main.rt`. The machine checks the rest.

## Using it from your service

`order`, `subscription` and `refund` are also programs that read commands as text and print effects, so any language can call them. There is a small [Python client](python/vow_client.py):

```python
from vow_client import Core

refund = Core("refund")
refund.decide("external 5000", ["next", "provider_accepted", "next"])          # ("send_back", 5000)
refund.decide("external 5000", ["next", "provider_accepted", "next", "next"])  # ("check_by_hand",)
```

In the second call the host died after `send_back`, and doesn't know whether the bank heard it. The core won't ask the bank again. It sends a person to look.

The host, which is your service, has to keep to one order: **store the command, ask the core, perform the effect.** This is the heart of [`example_host.py`](python/example_host.py), which you can run:

```python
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
```

If this dies at any point, call it again. The core picks up from the stored commands.

## What isn't proved

- **The host.** The core only decides. It can't know whether a command was stored or an effect was performed, so the host has to notice effects that a crash left undone.
- **What you didn't promise.** A weak promise proves too. Read the contracts, and break your code on purpose, as [`test_mutants.py`](tests/test_mutants.py) does.
- **The text around the core.** `host.rt` is proved memory safe. That it reads and prints the right thing is only tested.
- **Rattle.** You trust its front end, its proof checker and its model of x86, which [have known holes](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md), and here also the prebuilt compiler and its recorded proofs of the standard library.

## FAQ

**Can I use it in production?** Not to make decisions about real money. You can run it beside your own code, compare the two, and log where they differ.

**Do I have to know how to write proofs?** Less than you might fear. In the examples nearly every fact about a step is one call of a tactic, and the template has all the rest in place. The hard part is to choose the right promise and budget.

**Why not just write tests?** Do both. Tests check the histories that you thought of. A proof covers all of them, but only for what you promised.

**Is it fast?** A call from Python takes about half a millisecond on a laptop, most of it to start the program. Each call replays the whole history, so this suits an order with dozens of commands and not a log with millions.

**Can the state hold a list?** Not yet, since states and commands have to be `Copy`. Run one process for each item instead, as `refund` does for each ticket.

**What about macOS, Windows or ARM?** They aren't supported here.

**A proof fails, and I don't see why.** Read the values in the message first, since they often are a real bug. If they are impossible, the proof lacks a fact: put it in `Valid`, which is what is always true of the state. Rattle's own [skill for writing proofs](https://github.com/anthropics/rattle/blob/main/skills/rattle/SKILL.md) is a good reference.

## Layout

| Path | Contents |
|---|---|
| `vow/` | The library: code, specs, lemmas and proofs |
| `examples/`, `template/` | The processes above, and the start of yours |
| `python/` | The client and an example of a host |
| `tests/` | Random histories against plain models, malformed input, and planted bugs |
| `tools/` | The installer, the template tool, and a build without Bazel |

`./check.sh` proves and tests everything. `./check.sh --full` also plants bugs, each of which has to be refused.

## License

[Apache-2.0](LICENSE). This project is unofficial, and isn't affiliated with Anthropic.
