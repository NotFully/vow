# Правила для хостов

[К README](README.ru.md) · [English](HOST.md) · **Русский** · [简体中文](HOST.zh-CN.md) · [Español](HOST.es.md) · [Português](HOST.pt-BR.md) · [Deutsch](HOST.de.md)

Ядро `vow` только решает. Команды сохраняет, ядро спрашивает и действия выполняет твой сервис, то есть хост. Обещания доказаны для ядра. Чтобы они выполнялись и для твоих пользователей, нужны шесть правил.

**1. Сохраняй команду и получай решение по ней в одной транзакции, под блокировкой.** Иначе два обработчика прочитают одну и ту же историю, и деньги отправят оба.

**2. Выполняй действие только своей команды.** Остальные принадлежат тем, кто их сохранил.

**3. Называй источник каждой входящей команды** и сохраняй её один раз: например, id вебхука, а перед ним вид отправителя, чтобы один отправитель не занял имя другого. Если команда уже была, это ещё не значит, что её действие выполнено.

То же сообщение может прийти снова, пока его первая доставка ещё в работе. Если захват проверяет только «его держит это же сообщение?», дальше пройдут обе, и платный вызов уйдёт дважды. Захват принадлежит одному обработчику, а не сообщению. Ядро `job` делает это правильно:

```python
jobs.tell("message 42", "job 3", "next").effect  # ("run", 1): the first delivery makes the paid call
jobs.peek("message 42", "job 3", "next")         # ("busy", 1): the same message again, meanwhile
```

**4. Реши, что означает падение между решением и действием.** Случаев четыре:

| Действие | После падения | Пример |
|---|---|---|
| Другая сторона не узнаёт повторный вызов | Никогда не повторяй, пусть посмотрит человек | `refund` |
| Короткий вызов с ключом идемпотентности | Повтори с тем же ключом: раньше всего нового и пока ключ не истёк | `order`, `bill` |
| Работа, которая занимает время и которую можно сделать снова | Скажи ядру, что попытка не удалась, и пусть оно решает о следующей | `work` |
| Действие, которое нельзя повторить и которое могут запретить до последнего момента | Начни один раз и никогда больше, пусть посмотрит человек | `act`, `guarded` |

**Нет ответа — не значит, что ничего не произошло.** Таймаут или обрыв соединения может случиться, когда деньги уже ушли. Обращайся с этим как с падением, по той же строке таблицы. Отказ — это только ясное «нет» от другой стороны.

Не обращайся с работой как с коротким вызовом. Задача, которая убивает своего обработчика, запускалась бы снова и снова как одна и та же попытка, и лимит ничего бы не значил.

**5. Пусть остановка и отзыв обгоняют остальное.** Они не ждут старых действий, а отменяют те, что ещё не начаты. Начатое могло уже произойти или ещё произойдёт, пусть посмотрит человек. Если ядро остановке отказало, ничего не отменяется. Прямо перед действием спроси, в силе ли оно ещё.

**6. Реши, кто что может сказать.** Людей ядро не различает. Клиент, обработчик или агент только просит. Команду выбирает хост, он же говорит, который час, считает цену и позволяет согласовать, подтвердить или остановить только тому, кому можно. Подставляй в команду только числа, которые разобрал сам: перенос строки в чужом тексте стал бы ещё одной командой. Проверяй, что на каждую команду пришло ровно одно действие.

## Журнал

[`vow_core.Journal`](../python/vow_core/journal.py) выполняет правила с 1 по 3 на SQLite и помогает с 4 и 5: `redo` говорит, можно ли повторить действие, `overtakes` называет ответ, который означает согласие на остановку, `performs` перечисляет действия, которые выполняет хост, чтобы `undone` показывал их, даже если падение случилось до `begin`, а `begin` отвечает, выполнять ли действие сейчас. Что должен посмотреть человек, перечисляют `undone`, `overtaken` и `declined`.

Ставится он через `pip install vow-core`, а для Postgres — `pip install "vow-core[postgres]"`.

```python
from vow_core import Core, Journal

jobs = Journal("jobs.db", Core("job"), redo=False)  # each thread or program opens its own
jobs.tell("invoice 17", "job 3", "next").effect     # ("run", 1)
jobs.tell("invoice 17", None, "done 1").effect      # ("finished",)
```

SQLite держит журнал на одной машине и блокирует весь файл. Если обработчики работают на разных машинах, [`vow_core.postgres`](../python/vow_core/postgres.py) ведёт такой же журнал в Postgres через psycopg 3 и блокирует только ту задачу или заказ, с которыми сейчас работает, остальные идут дальше:

```python
import psycopg
from vow_core.postgres import PostgresJournal

db = psycopg.connect("postgresql://...", autocommit=True)  # each thread or program opens its own
jobs = PostgresJournal(db, Core("job"), redo=False)
```

Если соединение оборвалось, никто не знает, записался ли последний вызов. Поэтому поймай ошибку, открой новый журнал и запусти хост с начала, как после падения. С Postgres, где `synchronous_commit = off`, журнал работать откажется: такая база может забыть решение, когда деньги уже ушли. То же может случиться, если главным становится асинхронная реплика.

Вот весь хост для задачи из [`example_host.py`](../python/example_host.py). Рядом лежат хосты для возврата, заказа, подписки, согласования, агента, брони и склада. Хост для брони держит несколько мест сразу или ни одного.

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

[`test_hosts.py`](../tests/test_hosts.py) убивает обработчиков этого хоста настоящими сигналами, устраивает им гонки и заставляет банк и магазин отказывать. Хосты проверены тестами, а не доказаны.

Человек, который подтверждает, что деньги не ушли, должен быть в этом уверен: медленный запрос в банк может ещё выполняться.

Срок ожидания задачи хорош ровно настолько, насколько хороши часы. Если они прыгнут вперёд, рядом со здоровым обработчиком может начать второй, а если назад, умершего заметят позже.
