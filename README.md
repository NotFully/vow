# vow

**Prove one step. Get every history.**

[![check](https://github.com/NotFully/vow/actions/workflows/check.yml/badge.svg)](https://github.com/NotFully/vow/actions/workflows/check.yml)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
![status](https://img.shields.io/badge/status-experiment-orange)

[По-русски](README.ru.md)

`vow` is a library for [Rattle](https://github.com/anthropics/rattle), Anthropic's verified Rust-like language. It is
for processes that must keep a promise, such as orders, refunds and subscriptions:

- The tickets are bought **at most once**, however often the bank repeats itself.
- **No more money** goes back than came in.
- After a cancellation, **nothing** is charged.

You prove that a single step keeps the promise. The library proves that every history of commands does, with
repeats, late arrivals and restarts, in any order.

> [!WARNING]
> This is an experiment. Rattle is a research preview that is unmaintained and unaudited. Don't trust real money to it.

## What it looks like

A process is a state, its commands and its effects. This is from [`examples/refund`](examples/refund/src/main.rt),
which returns a ticket to its provider and then the money to its buyer:

```rust
#[total]
pub fn refund(price: u64, external: bool, history: &[Command]) -> Vec<Effect>
    ensures once { specs.total specs.asks_bank result ≤ 1 }
    ensures money { specs.total specs.sent result ≤ price }
    ensures provider_first { external ≡ true → specs.NeverAccepted history.now → specs.total specs.asks_bank result ≡ 0 }
{
    vow::run(Refund { price, stage: if external { Stage::New } else { Stage::Accepted } }, history)
}
```

And this is the part of [its proof](examples/refund/proofs/Lib.antt) that says the bank is asked once:

```antt
once : Affords step Valid (λ it. before_bank it.stage 1) asks_bank (λ _. 0)
once it command ok = grind_qf
```

The tactic goes through every stage and command. If you let a crashed refund ask the bank again, the build fails.

## The idea

**A promise is a budget.** Effects spend it, some may earn it, and no step can overdraw it.

| Promise | Theorem | What you prove of one step |
|---|---|---|
| At most *N* times | `at_most` | Each effect fits in what is left of *N* |
| No more out than in | `covered` | The budget starts empty, and only income fills it |
| Silence after a command | `silent` | The command starts the silence, and no allowed command breaks it |
| Silence until a command | `still` | The same, from the start |

They are in [`Promises.antt`](vow/lemmas/Promises.antt), with `resumes`: going on from a recovered state gives the same
effects as never stopping. The code is in [`lib.rt`](vow/src/lib.rt): the trait `Process`, `run` and `recover`.

## Getting started

You need x86-64 Linux with AVX2, Python 3.9 or later, `curl`, `zstd`, about 5 GB of disk and a few GB of free memory.

```sh
git clone https://github.com/NotFully/vow && cd vow
tools/setup.sh      # downloads an unofficial prebuilt compiler, and checks its SHA-256
./check.sh          # proves the library and the examples, and tests them
```

To write your own process, start from the template, which already proves:

```sh
tools/new.sh promo
tools/build.py examples/promo
```

Then change its state, commands and effects in `src/main.rt`, the same step in `specs/Lib.antt`, and the budget in
`proofs/Lib.antt`. When a proof fails, the compiler often shows values that break it.

## Examples

| Example | What is proved |
|---|---|
| [`order`](examples/order) | Tickets are bought at most once. Refunds never exceed what was paid. |
| [`subscription`](examples/subscription) | Each period is charged at most once, and none between a cancellation and a resume. |
| [`refund`](examples/refund) | The bank is asked at most once, for no more than the price, and never before the provider agrees. |

Each is also a program that reads commands and prints effects as text, so any language can use it:

```python
from vow_client import Core  # python/vow_client.py

refund = Core("refund")
refund.decide("external 5000", ["next", "provider_accepted", "next"])          # ("send_back", 5000)
refund.decide("external 5000", ["next", "provider_accepted", "next", "next"])  # ("check_by_hand",)
```

In the second call, the host died after `send_back` and doesn't know whether the bank heard it. The core won't ask again.

**The host has to keep to one order:** store the command, ask the core, and then perform the effect.

## What isn't proved

- **The host.** The core only decides. It can't know whether a command was stored or an effect was performed, so the
  host has to notice effects that a crash left undone.
- **What you didn't promise.** A weak promise proves too. Read `specs/Lib.antt` and each `ensures`, and break your code
  on purpose, as [`test_mutants.py`](tests/test_mutants.py) does.
- **The text around the core.** `host.rt` is proved memory safe. That it reads and prints the right thing is only tested.
- **Rattle.** You trust its front end, its proof checker and its model of x86, which
  [have known holes](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md), and here also the
  prebuilt compiler and its recorded proofs of the standard library.

States and commands have to be `Copy` for now, so a process can't hold a `Vec`. Run one process for each ticket instead,
as `refund` does.

## Layout

| Path | Contents |
|---|---|
| `vow/` | The library: code, specs, lemmas and proofs |
| `examples/`, `template/` | The processes above, and the start of yours |
| `python/` | The client |
| `tests/` | Random histories against plain models, malformed input, and planted bugs |
| `tools/` | The installer, the template tool, and a build without Bazel |

## License

[Apache-2.0](LICENSE). This project is unofficial, and isn't affiliated with Anthropic.
