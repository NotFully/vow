# vow

**证明一步，得到所有历史。**

[![check](https://github.com/NotFully/vow/actions/workflows/check.yml/badge.svg)](https://github.com/NotFully/vow/actions/workflows/check.yml)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](../LICENSE)
![status](https://img.shields.io/badge/status-experiment-orange)

[English](../README.md) · [Русский](README.ru.md) · **简体中文** · [Español](README.es.md) · [Português](README.pt-BR.md) · [Deutsch](README.de.md)

`vow` 是一个用于 [Rattle](https://github.com/anthropics/rattle) 的库。Rattle 是 Anthropic 推出的类 Rust 语言，代码可以被形式化验证。`vow` 面向必须信守承诺的流程：订单、退款、订阅、优惠码。

- 无论银行重复通知多少次，票**最多只买一次**。
- 退回的钱**不会多于**收到的钱。
- 取消之后**不再扣款**。

你只需证明单独一步遵守承诺。库会证明任何命令历史都遵守它，无论是重复、迟到还是重启，也无论顺序如何。

> [!WARNING]
> 这是一个实验。Rattle 是研究预览版，无人维护，也未经审计。请不要把真实资金交给它。

**目录：** [为什么](#为什么) · [工作原理](#工作原理) · [快速开始](#快速开始) · [第一个流程](#第一个流程) · [承诺](#承诺) · [示例](#示例) · [在你的服务中使用](#在你的服务中使用) · [哪些没有被证明](#哪些没有被证明) · [常见问题](#常见问题) · [目录结构](#目录结构)

## 为什么

支付代码很少在一切顺利时出错。出错的时候，往往是银行把同一条通知发了两次，是取消抢在了付款之前，或者是服务器刚发出退款请求就崩溃了。测试只能尝试其中一部分事件顺序，而可能的顺序总比测试多。

使用 `vow`，你把规则作为承诺写下一次。编译器要么证明它对任何事件顺序都成立，要么拒绝构建程序，并且通常会给出使它失效的具体数值。

## 工作原理

一个流程由**状态**、传入的**命令**和传出的**动作**组成。一个纯函数，即**步骤**，接收状态和命令，给出下一个状态和一个动作。

```mermaid
flowchart LR
    C["命令历史"] --> S["步骤（由你编写）"]
    S --> E["动作"]
    S -- "下一个状态" --> S
    P["关于一步的证明（由你编写）"] --> V["vow"]
    V --> T["承诺对所有历史成立"]
```

**承诺就是预算。** 动作会消耗预算，有些动作可以补充预算，任何一步都不能透支。“最多 3 次折扣”是一笔 3 的预算，没有任何东西能补充它。“退款不超过已付金额”是一笔空预算，只有付款才能补充。

如果任何单独一步都不能透支，那么任何历史也不能。这就是 `vow` 替你证明的定理。

## 快速开始

需要支持 AVX2 的 x86-64 Linux、Python 3.9 或更高版本、`curl`、`zstd`、约 5 GB 磁盘空间和几 GB 空闲内存。

```sh
git clone https://github.com/NotFully/vow && cd vow
tools/setup.sh
./check.sh
```

Anthropic 没有发布二进制文件，因此 `setup.sh` 会下载一个非官方的预编译编译器，并核对其 SHA-256。多位独立构建者从同一提交得到了相同的值。`check.sh` 大约需要一分钟。

## 第一个流程

我们来做一个优惠码，它给出折扣的次数不超过上限。从模板开始：

```sh
tools/new.sh promo
```

完成后的版本在 [`examples/coupon`](../examples/coupon)，可以随时对照。

**1. 编写步骤**，位于 `src/main.rt`。这是普通的类 Rust 代码。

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

用它替换模板中的类型和步骤。

**2. 写下承诺**，作为同一文件中某个函数的契约。它表示：对任何上限和任何历史，折扣总数都不超过上限。`main` 只是试运行一次。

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

**3. 在规约中再说一遍**，位于 `specs/Lib.antt`。这是给人审阅的文件。它把步骤再写一次，但用的是数学形式，并说明承诺统计的是什么。构建过程会证明你的代码恰好做了这些事。

```antt
-- The same step as `apply`, which the build compares with the code.
abbrev pub step : State → Command → State × Effect
step state types.Command.Use =
    cond (eqb state.left 0) (state, types.Effect.Nothing) (record { left = state.left - 1 }, types.Effect.Discount)

-- What the promise counts.
abbrev pub discounts : Effect → ℕ
discounts = elim [ types.Effect.Discount ↦ 1 | types.Effect.Nothing ↦ 0 ]
```

**4. 指定预算并证明一步**，位于 `proofs/Lib.antt`。这里的预算就是剩余的次数。`grind_qf` 是一个会自动逐一检查各种情况的策略。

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

最后几行把它交给库中的定理 `at_most`，其余的由它完成。

该文件开头的导入仍是模板中的名称，需要修改其中两个：`notices` → `discounts`, `decide-returns-clause-once-goal` → `decide-returns-clause-limited-goal`。

现在构建并运行：

```sh
tools/build.py examples/promo
bin/promo && echo works
```

**然后弄坏它。** 让使用不消耗次数：在代码中写 `left: self.left`，在规约中写 `left = state.left`。两者仍然一致，但承诺已被破坏，构建失败：

```text
[FAILED] promo theorem 2.6s
24 | limited state command ok = grind_qf
      The hypotheses hold, and the goal fails, where it asks for
      `left (step state command).0 + discounts (step state command).1 ≤ left state + 0`,
      at `left (step state command).0` = `1`, `discounts (step state command).1` = `1`,
         `command` = `Use`, `state.left` = `1`, ...
```

它自己找到了这种情况：还剩一次，给出了折扣，结果仍然剩一次。

## 承诺

| 承诺 | 定理 | 你需要对一步证明什么 |
|---|---|---|
| 最多 *N* 次 | `at_most` | 每个动作都不超出 *N* 的剩余部分 |
| 支出不超过收入 | `covered` | 预算起初为空，只有收入能补充 |
| 某命令之后保持沉默 | `silent` | 该命令开启沉默，允许的命令都不会打破它 |
| 某命令之前保持沉默 | `still` | 同上，但从一开始就沉默 |
| 重启不改变任何结果 | `resumes` | 无需证明：它对所有流程成立 |

它们位于 [`Promises.antt`](../vow/lemmas/Promises.antt)，并带有注释（英文）。代码部分在 [`lib.rt`](../vow/src/lib.rt)：trait `Process`、把历史变成动作的 `run`，以及把历史变成状态的 `recover`。

## 示例

| 示例 | 证明了什么 |
|---|---|
| [`coupon`](../examples/coupon) | 一个优惠码给出的折扣不超过上限。 |
| [`order`](../examples/order) | 票最多买一次。退款不超过已付金额。 |
| [`subscription`](../examples/subscription) | 每个周期最多扣款一次，从取消到恢复之间没有扣款。 |
| [`refund`](../examples/refund) | 最多向银行请求一次，金额不超过票价，并且不会早于票务供应商同意。 |

每个示例只需阅读 `specs/Lib.antt` 和 `src/main.rt` 中的 `ensures` 行，其余由机器检查。

## 在你的服务中使用

`order`、`subscription` 和 `refund` 同时也是程序，它们以文本读取命令并输出动作，因此任何语言都能调用。这里有一个小巧的 [Python 客户端](../python/vow_client.py)：

```python
from vow_client import Core

refund = Core("refund")
refund.decide("external 5000", ["next", "provider_accepted", "next"])          # ("send_back", 5000)
refund.decide("external 5000", ["next", "provider_accepted", "next", "next"])  # ("check_by_hand",)
```

在第二次调用中，宿主在 `send_back` 之后崩溃，不知道银行是否收到了请求。核心不会再次请求银行，而是让人工去核实。

宿主就是你的服务，它必须遵守一个顺序：**保存命令，询问核心，执行动作。** 下面是 [`example_host.py`](../python/example_host.py) 的核心部分，你可以直接运行它：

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

无论在哪里崩溃，再调用一次即可。核心会根据已保存的命令继续。

## 哪些没有被证明

- **宿主。** 核心只做决定。它无法知道命令是否已保存、动作是否已执行，因此宿主必须自己发现崩溃后未完成的动作。
- **你没有承诺的事。** 弱的承诺同样能被证明。请阅读契约，并像 [`test_mutants.py`](../tests/test_mutants.py) 那样故意弄坏代码。
- **核心外围的文本处理。** `host.rt` 只被证明是内存安全的。读取和输出是否正确，仅由测试检查。
- **Rattle 本身。** 你需要信任它的前端、证明检查器和 x86 模型，而它们[存在已知漏洞](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md)。在这里还需要信任预编译的编译器及其附带的标准库证明记录。

## 常见问题

**能用于生产环境吗？** 不能用它来决定真实资金。你可以让它与自己的代码并行运行，比较两者，并记录差异。

**我必须会写证明吗？** 要求比想象的低。在示例中，关于一步的事实几乎都只需调用一次策略，其余部分模板里已经写好。真正的难点是选择正确的承诺和预算。

**为什么不直接写测试？** 两者都要。测试检查你想到的历史。证明覆盖所有历史，但仅限于你承诺的内容。

**速度快吗？** 在笔记本电脑上，从 Python 调用一次约需半毫秒，大部分时间用于启动程序。每次调用都会重放整个历史，因此它适合有几十条命令的订单，而不适合有数百万条记录的日志。

**状态里可以放列表吗？** 暂时不行，因为状态和命令必须是 `Copy`。请为每个条目运行一个流程，就像 `refund` 对每张票所做的那样。

**macOS、Windows 或 ARM 呢？** 这里不支持。

**证明失败了，我看不出原因。** 先看消息中的数值，它们往往就是真正的错误。如果这些数值不可能出现，说明证明缺少一个事实：把它写进 `Valid`，也就是状态始终满足的条件。Rattle 自带的[编写证明的技能文档](https://github.com/anthropics/rattle/blob/main/skills/rattle/SKILL.md)是很好的参考。

## 目录结构

| 路径 | 内容 |
|---|---|
| `vow/` | 库：代码、规约、引理和证明 |
| `examples/`、`template/` | 上述流程，以及你自己流程的起点 |
| `python/` | 客户端和宿主示例 |
| `tests/` | 与简单模型对比的随机历史、格式错误的输入，以及故意植入的错误 |
| `tools/` | 安装脚本、模板工具，以及不依赖 Bazel 的构建脚本 |

`./check.sh` 证明并测试所有内容。`./check.sh --full` 还会植入错误，每一个都必须被拒绝。

## 许可证

[Apache-2.0](../LICENSE)。本项目为非官方项目，与 Anthropic 无关。
