# 宿主规则

[返回 README](README.zh-CN.md) · [English](HOST.md) · [Русский](HOST.ru.md) · **简体中文** · [Español](HOST.es.md) · [Português](HOST.pt-BR.md) · [Deutsch](HOST.de.md)

`vow` 核心只做决定。保存命令、询问核心和执行动作的是你的服务，也就是宿主。承诺是针对核心证明的。要让它们对你的用户同样成立，需要遵守六条规则。

**1. 在同一个事务中、持锁保存命令并取得它的决定。** 否则两个工作进程会读到相同的历史，并且都把钱转出去。

**2. 只执行你自己那条命令的动作。** 其他动作属于保存它们的一方。

**3. 为每条传入的命令标明来源**，并且只保存一次：例如 webhook 的 id，并在前面加上发送者的类型，这样一个发送者就不会占用另一个的名称。命令曾经来过，并不表示它的动作已经执行。

同一条消息可能在第一次投递仍在处理时再次到达。如果你的占用检查只问“占用者是不是这条消息？”，两次投递都会继续，付费调用就会发出两次。占用属于某一个工作进程，而不属于消息。`job` 核心的做法是对的：

```python
jobs.tell("message 42", "job 3", "next").effect  # ("run", 1): the first delivery makes the paid call
jobs.peek("message 42", "job 3", "next")         # ("busy", 1): the same message again, meanwhile
```

**4. 确定在决定与执行之间崩溃意味着什么。** 有四种情况：

| 动作 | 崩溃之后 | 示例 |
|---|---|---|
| 对方无法识别重复的调用 | 绝不重复，让人工核实 | `refund` |
| 带幂等键的短调用 | 用同一个键重复，要先于任何更新的动作，并且在键过期之前 | `order`、`bill` |
| 耗时且可以重做的工作 | 告诉核心这次尝试失败了，由它决定是否再试 | `work` |
| 无法重复、且直到最后一刻都可能被禁止的操作 | 只开始一次，绝不再来，让人工核实 | `act`、`guarded` |

**没有回应，不等于没有发生。** 超时或连接中断可能出现在钱已经转出之后。把它当作崩溃，按表中同一行处理。只有对方明确说“不”，才算是“不”。

绝不要把工作当作短调用。否则，一个会杀死工作进程的任务会作为同一次尝试反复启动，上限也就失去了意义。

**5. 让停止和撤销优先。** 它们不能等待较早的动作，而是取消尚未开始的动作。已经开始的可能已经发生，也可能仍会发生，因此要让人工核实。如果核心拒绝了停止，就什么都不会取消。在执行动作之前，先确认它是否仍然有效。

**6. 确定谁可以说什么。** 核心不认识任何人。顾客、工作进程或智能体只能提出请求。由你的宿主选择命令、给出时间、计算费用，并且只让合适的人批准、确认或停止。只把你自己解析过的数字放进命令。别人文本中的换行会变成另一条命令。还要检查每条命令是否恰好对应一个动作。

## 日志

[`vow_core.Journal`](../python/vow_core/journal.py) 用 SQLite 实现了规则 1 到 3，并为规则 4 和 5 提供帮助：`redo` 表示动作能否重复，`overtakes` 指明哪个回答表示同意停止，`performs` 列出由宿主执行的动作，这样即使在 `begin` 之前崩溃，`undone` 也会显示它们，`begin` 则回答现在是否应执行动作。`undone`、`overtaken` 和 `declined` 列出需要人工核实的内容。

用 `pip install vow-core` 安装，如需 Postgres 版本，则用 `pip install "vow-core[postgres]"`。

```python
from vow_core import Core, Journal

jobs = Journal("jobs.db", Core("job"), redo=False)  # each thread or program opens its own
jobs.tell("invoice 17", "job 3", "next").effect     # ("run", 1)
jobs.tell("invoice 17", None, "done 1").effect      # ("finished",)
```

SQLite 把日志放在一台机器上，并且会锁住整个文件。如果工作进程分布在多台机器上，[`vow_core.postgres`](../python/vow_core/postgres.py) 通过 psycopg 3 在 Postgres 中保存同样的日志，只锁住当前处理的那个任务或订单，其他的照常进行：

```python
import psycopg
from vow_core.postgres import PostgresJournal

db = psycopg.connect("postgresql://...", autocommit=True)  # each thread or program opens its own
jobs = PostgresJournal(db, Core("job"), redo=False)
```

如果连接断开，没有人知道最后一次调用是否已经保存。所以请捕获这个错误，打开一个新的日志，并让宿主从头开始，就像崩溃之后一样。日志会拒绝设置了 `synchronous_commit = off` 的 Postgres，因为它可能在钱已经转出之后忘记决定。异步副本接管时也可能发生同样的事。

下面是任务的完整宿主，取自 [`example_host.py`](../python/example_host.py)。退款、订单、订阅、审批、智能体、预订和库存的宿主也在其中。预订的宿主会同时保留多个座位，或者一个也不保留。

```python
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
```

[`test_hosts.py`](../tests/test_hosts.py) 用真实信号杀死该宿主的工作进程，让它们相互竞争，并让银行和商店出错。这些宿主经过测试，但没有被证明。

确认钱没有转出的人必须有把握：一个缓慢的银行请求可能仍在进行中。

任务的租期取决于时钟是否可靠。如果时钟向前跳，可能会有第二个工作进程与正常的那个同时启动；如果向后跳，死掉的进程会更晚被发现。
