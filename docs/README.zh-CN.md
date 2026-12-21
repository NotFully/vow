# vow

**证明一步，承诺对所有历史都成立。**

[![check](https://github.com/NotFully/vow/actions/workflows/check.yml/badge.svg)](https://github.com/NotFully/vow/actions/workflows/check.yml)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](../LICENSE)
![status](https://img.shields.io/badge/status-experiment-orange)

[English](../README.md) · [Русский](README.ru.md) · **简体中文** · [Español](README.es.md) · [Português](README.pt-BR.md) · [Deutsch](README.de.md)

`vow` 是一个用于 [Rattle](https://github.com/anthropics/rattle) 的库。Rattle 是 Anthropic 推出的类 Rust 语言，它的编译器会检查关于代码的证明。`vow` 面向这样的流程：某件事绝不能发生两次、过于频繁、为时过晚或未经许可，例如预订、审批、任务、支付，以及 AI 智能体的操作。

- 一个座位、一张餐桌或一把锁**同一时刻只有一个持有者**，过期的预留无法确认。
- 危险操作**只有在获得同意后**才会执行，每次同意只执行一次。
- 一个任务**最多**尝试五次，完成后绝不会再次启动。
- 无论银行重复通知多少次，退回的钱都**不会多于**已支付的钱。

你只需证明单独一步遵守承诺。库会证明任何命令历史都遵守它，无论是重复、迟到还是重启，也无论顺序如何。

> [!WARNING]
> 这是一个实验。Rattle 是研究预览版，无人维护，也未经审计。请不要把真实资金交给它。

**目录：** [为什么](#为什么) · [工作原理](#工作原理) · [快速开始](#快速开始) · [适用范围](#适用范围) · [第一个流程](#第一个流程) · [承诺](#承诺) · [示例](#示例) · [在你的服务中使用](#在你的服务中使用) · [哪些没有被证明](#哪些没有被证明) · [常见问题](#常见问题) · [目录结构](#目录结构)

## 为什么

这类代码很少在一切顺利时出错。出错的时候，往往是通知来了两次，是取消抢在了付款之前，是两位顾客想要同一个座位，或者是服务器中途崩溃了。测试只能尝试其中一部分事件顺序，而可能的顺序总比测试多。

使用 `vow`，你把规则作为承诺写下一次。编译器要么证明它对任何事件顺序都成立，要么拒绝构建程序，并且常常会给出使它失效的具体数值。

## 工作原理

一个流程由**状态**、传入的**命令**和传出的**动作**组成。一个纯函数，即**步骤**，接收状态和命令，给出下一个状态和一个动作。

```text
命令历史        →  你编写的步骤  →  动作
你对一步的证明  →  vow           →  承诺对所有历史成立
```

**承诺就是预算。** 动作会消耗预算，命令可以补充预算，任何一步都不能透支。“最多 3 次折扣”是一笔 3 的预算，没有任何东西能补充它。“退款不超过已付金额”是一笔空预算，只有付款才能补充。

如果任何单独一步都不能透支，那么任何历史也不能。这就是 `vow` 替你证明的定理。

## 快速开始

需要支持 AVX2 的 x86-64 Linux、Python 3.9 或更高版本、`curl`、`zstd`、约 5 GB 磁盘空间和几 GB 空闲内存。

```sh
git clone https://github.com/NotFully/vow && cd vow
tools/setup.sh
./check.sh
```

Anthropic 没有发布二进制文件，因此 `setup.sh` 会从 [rattleup](https://github.com/mikamika06/rattleup) 下载非官方构建的编译器，并核对其 SHA-256。[多位用户](https://github.com/anthropics/rattle/issues/13)自行构建同一提交后报告了相同的值。`check.sh` 需要几分钟。

## 适用范围

请寻找含有“绝不”或“最多”的句子，它说的是一件有自己生命周期的事物。

| 你的场景 | 从哪里开始 |
|---|---|
| 座位、餐桌、某一晚的酒店房间、门诊时段、用户名、文件锁 | [`booking`](../examples/booking) |
| 仓库里的货物、不对号的门票、连接数、许可证 | [`stock`](../examples/stock) |
| 需要审批的部署、付款或删除，可以撤销的访问权限 | [`approval`](../examples/approval) |
| 队列中的任务、待投递的 webhook、待发送的邮件，以及一切需要重试的事 | [`job`](../examples/job) |
| AI 智能体或脚本可以花费多少、可以做什么 | [`agent`](../examples/agent) |
| 使用次数限制：优惠码、登录验证码、邀请、免费试用 | [`coupon`](../examples/coupon) |
| 人们可以停止的定期事项：扣款、邮件订阅、提醒 | [`subscription`](../examples/subscription) |
| 收进来又退回去的钱 | [`order`](../examples/order)、[`refund`](../examples/refund) |

它并不适用于一切：

- **“最终一定会发生。”** 它证明邮件不会发送两次，而不是邮件一定送达。
- **同时涉及许多事物的规则。** 状态暂时不能存放列表，因此每个座位对应一个流程，而“不超过半个大厅”这样的规则无法表达。
- **计算、报表和搜索。** 它们既没有命令，也没有承诺。

## 第一个流程

我们来做一个优惠码，它给出折扣的次数不超过上限。从模板开始：

```sh
tools/new.sh promo
```

模板有四个文件。每个文件都保留开头，替换结尾。特殊符号请直接从这里复制。完成后的版本在 [`examples/coupon`](../examples/coupon)。

**1. 编写步骤。** 在 `src/main.rt` 中，把 `use vow::Process;` 以下的全部内容替换为下面这一段和它之后的一段。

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

**2. 写下承诺**，作为函数的契约。`is` 表示程序遵循规约，并从正确的状态开始。`limited` 表示：对任何上限和任何历史，折扣总次数都不超过上限。`main` 把它作为程序运行，所用的词在第 5 步给出。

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

**3. 说明什么是正确的。** 在 `specs/Lib.antt` 中，替换 `Valid _ = ⊤` 以下的全部内容。这里用数学形式再次写出起始状态和步骤，并说明承诺统计的是什么。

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

**4. 指定预算并证明一步。** 在 `proofs/Lib.antt` 中，替换 `stays _ _ _ = tt` 以下的全部内容。这里的预算就是剩余的次数。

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

该文件开头的导入仍是模板中的名称，需要修改其中两个：`notices` → `discounts`, `decide-returns-clause-once-goal` → `decide-returns-clause-limited-goal`。

**5. 为它定义词汇**，让任何语言都能使用它。在 `src/host.rt` 中，替换以 `use crate::` 开头的那一行以下的全部内容。其余的读取和输出由库完成。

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

| 你输入的内容 | 含义 |
|---|---|
| `ensures` | 函数每次返回时都成立的事实 |
| `#[total]` | 函数总会结束，并且从不 panic |
| `ghost` | 只用于证明，不会进入程序 |
| `Affords step Valid left discounts (λ _. 0)` | 任何一步消耗的 `discounts` 都不超过 `left` 所剩，并且没有命令会补充它 |
| `grind_qf`、`omega`、`tt` | “请自己找到证明”：逐一检查各种情况、做算术，或者根本无需证明 |
| `known.run.ensures.value` | `vow::run` 的契约对这次调用所作的保证 |
| `at_most` | 库中的定理，它把一步推广到所有历史 |

现在构建它，并询问上限为 2 的优惠码被使用三次会怎样：

```sh
tools/build.py examples/promo
printf 'coupon 2\nuse\nuse\nuse\n\n' | bin/promo   # discount, discount, used_up
```

**然后弄坏它。** 让使用不消耗次数：在代码中写 `left: self.left`，在规约中写 `left = state.left`。两者仍然一致，但承诺已被破坏，构建失败。节选如下：

```text
[FAILED] promo theorem 4.2s
23 | limited state command ok = grind_qf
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
| 支出不超过收入 | `covered` | 动作只消耗命令带来的预算 |
| 最多 *N* 次，外加命令所允许的次数 | `kept` | 同上，但起初就有剩余 |
| 在历史的任何一段中同样成立 | `within` | 同上，并给出剩余量的上限 |
| 某命令之后保持沉默 | `silent` | 该命令开启沉默，允许的命令都不会打破它 |
| 某命令之前保持沉默 | `until` | 同上，但从一开始就沉默 |
| 某个回答之后保持沉默，例如“它归你了” | `since` | 该回答开启沉默，允许的命令都不会打破它 |
| 同上两项，但一直持续到历史结束 | `for_good`、`onward` | 同上 |
| 后来的命令不会改变先前的回答 | `earlier` | 无需证明：它对所有流程成立 |
| 重启不改变任何结果 | `resumes` | 无需证明：它对所有流程成立 |

它们位于 [`Promises.antt`](../vow/lemmas/Promises.antt)，并带有英文注释。代码部分在 [`lib.rt`](../vow/src/lib.rt)：trait `Process`、把历史变成动作的 `run`，以及把历史变成状态的 `recover`。

## 示例

| 示例 | 证明了什么 |
|---|---|
| [`coupon`](../examples/coupon) | 一个优惠码给出折扣的次数不超过其上限。 |
| [`booking`](../examples/booking) | 同一时刻只有一位顾客持有它，直到告知的期限为止。过期的预留无法确认。它只会被订出一次，每次释放后可再订一次。 |
| [`stock`](../examples/stock) | 在历史的任何一段中，发出的数量都不超过现有数量加上归还的数量。 |
| [`approval`](../examples/approval) | 只有在获得同意后才会执行，每次同意执行一次。连点两次“同意”也只允许一次，撤销之后什么都不会执行。 |
| [`job`](../examples/job) | 同一时刻只有一个工作进程持有它。启动次数不超过上限，完成后绝不会再次启动。 |
| [`agent`](../examples/agent) | 它的花费绝不超过预算。每个危险操作每次都需要单独的同意。停止之后它什么也不做。 |
| [`order`](../examples/order) | 票最多买一次，每笔退款最多发送一次。退款既不超过价格，也不超过银行报告的已付金额，并且在收到金额正确的付款之前，既不会买票也不会退款。在此之前的取消是最终的。 |
| [`subscription`](../examples/subscription) | 每个周期最多扣款一次，从取消到下一次恢复之间没有扣款。 |
| [`refund`](../examples/refund) | 每次尝试最多向银行请求一次，而新的尝试需要有人确认上一次没有转出钱。在票务供应商同意之前绝不会请求。 |

审阅示例时，先读 `src/main.rt` 中的 `ensures` 行，再读 `specs/Lib.antt`：承诺统计的是什么，以及步骤应当如何。代码是否与之一致，由机器检查。

## 在你的服务中使用

每个流程同时也是一个程序，它以文本读取命令并输出动作，因此任何语言都能调用。这里有一个小巧的 [Python 客户端](../python/vow_client.py)：

```python
from vow_client import Core

refund = Core("refund")
refund.decide("external 5000", ["next", "provider_accepted", "next"])          # ("send_back", 1, 5000)
refund.decide("external 5000", ["next", "provider_accepted", "next", "next"])  # ("check_by_hand", 1)
```

在第二次调用中，宿主（也就是你的服务）在 `send_back` 之后崩溃，不知道银行是否收到了请求。核心不会再次请求银行，而是让人工去核实。

**核心再好，也取决于它外面的宿主。** 要让承诺在核心之外同样成立，需要遵守四条规则：

1. **在同一个事务中、持锁保存命令并取得它的决定。** 否则两个工作进程会读到相同的历史，并且都把钱转出去。
2. **只执行你自己那条命令的动作。** 其他动作属于保存它们的一方。
3. **为每条传入的命令标明来源**，例如 webhook 的 id，并且只保存一次。命令曾经来过，并不表示它的动作已经执行。
4. **为决定与执行之间的崩溃或超时做好准备。** 如果对方支持幂等键，就用同一个键再次执行，要先于任何更新的动作，并且在键过期之前。如果不支持，就绝不重复，而是让人工核实。

[`vow_journal.py`](../python/vow_journal.py) 用 SQLite 实现了前三条。下面是一个完整的退款宿主，取自 [`example_host.py`](../python/example_host.py)，该文件展示了第四条的两种做法：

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

[`test_hosts.py`](../tests/test_hosts.py) 会在每个位置让这些宿主崩溃，让两个工作进程相互竞争，并让银行和商店出错。本 README 的早期版本没有加锁，结果钱被转出了两次。确认钱没有转出的人必须有把握：一个缓慢的银行请求可能仍在进行中。

## 哪些没有被证明

- **会有好事发生。** 承诺说的是什么绝不会发生。一个拒绝一切的程序也能遵守它们。只有 `is` 能排除这种情况，而它的可靠程度取决于规约中的步骤，所以也请阅读步骤。
- **宿主。** 核心只做决定。示例宿主经过测试，但没有被证明。
- **你没有承诺的事。** 请像 [`test_mutants.py`](../tests/test_mutants.py) 那样故意弄坏代码，看看是否有承诺能发现。
- **核心外围的文本处理。** `host.rt` 只被证明是内存安全的。读取和输出是否正确，仅由测试检查。
- **Rattle 本身。** 你需要信任它的前端、证明检查器和 x86 模型，而它们[存在已知漏洞](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md)。在这里还需要信任预编译的编译器及其附带的标准库证明记录。

这些示例有意保持简单。分期支付的订单会转交人工处理。晚于后续周期到达的周期会被放弃。迟到的恢复命令会恢复订阅，除非它的来源已经出现过。时间以宿主所说的为准，而宿主已放弃等待的工作进程，在下一个开始时可能仍在运行。

## 常见问题

**能用于生产环境吗？** 不能用它来决定真实资金的去向。你可以让它与自己的代码并行运行，比较两者，并记录差异。

**这是新想法吗？** 不是。它就是状态机上的归纳不变式，人们早已在 TLA+、Dafny、Coq 和 Lean 中证明这类性质，而流程的形式接近事件溯源中的 [decider](https://equinox-project.github.io/equinox-js/docs/core-concepts/decider)。在 Rattle 中，[pest](https://github.com/elecnix/pest) 为自己的恢复日志证明了“只询问一次”，[rattle-ledger](https://github.com/asdat/rattle-ledger) 用 Z3 检查退款。`vow` 把这项技术打包，让你只证明一步就得到一个程序。

**为什么步骤要写两遍？** 一遍用来运行，一遍用来阅读。构建过程会证明两者一致，从而发现笔误。如果两处都有同样的错误，它就发现不了，这正是承诺的作用。

**我必须会写证明吗？** 要求比想象的低。在示例中，关于一步的事实几乎都只需调用一次策略。真正的难点是选择正确的承诺和预算。

**为什么不直接写测试？** 两者都要。即使是随机测试，也只检查一部分历史。证明覆盖所有历史，但仅限于你承诺的内容。

**如何从 Python 调用我自己的流程？** 构建它，然后写 `Core("promo").decide("coupon 2", ["use"])`。所用的词就是它的 `src/host.rt` 中定义的词。

**速度快吗？** 从 Python 调用一次约需一毫秒，大部分时间用于启动程序。每次调用都会重放整个历史，因此它适合有几十条命令的订单，而不适合有数百万条记录的日志。

**状态里可以放列表吗？** 暂时不行，因为状态和命令必须是 `Copy`。请为每个条目运行一个流程，就像 `refund` 对每张票所做的那样。

**macOS、Windows 或 ARM 呢？** 这里不支持。

**证明失败了，我看不出原因。** 先看消息中的数值，它们往往就是真正的错误。如果这些数值不可能出现，说明证明缺少一个事实。请用它代替 `Valid`，就像 [`refund` 的证明](../examples/refund/proofs/Lib.antt)中的 `Costs` 那样。Rattle 自带的[编写证明的技能文档](https://github.com/anthropics/rattle/blob/main/skills/rattle/SKILL.md)是很好的参考。

## 目录结构

| 路径 | 内容 |
|---|---|
| `vow/` | 库：代码、规约、引理和证明 |
| `examples/`、`template/` | 上述流程，以及你自己流程的起点 |
| `python/` | 客户端、日志和宿主示例 |
| `tests/` | 与简单模型对比的随机历史、崩溃与竞争，以及故意植入的错误 |
| `tools/` | 安装脚本、模板工具，以及不依赖 Bazel 的构建脚本 |

`./check.sh` 证明并测试所有内容。`./check.sh --full` 还会植入错误，每一个都必须被拒绝。

## 许可证

[Apache-2.0](../LICENSE)。本项目为非官方项目，与 Anthropic 无关。
