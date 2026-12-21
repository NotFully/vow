# Правила для хостов

[К README](README.ru.md) · [English](HOST.md) · **Русский** · [简体中文](HOST.zh-CN.md) · [Español](HOST.es.md) · [Português](HOST.pt-BR.md) · [Deutsch](HOST.de.md)

Ядро `vow` только решает. Команды сохраняет, ядро спрашивает и действия выполняет твой сервис, то есть хост. Обещания доказаны для ядра. Чтобы они выполнялись и для твоих пользователей, нужны шесть правил.

**1. Сохраняй команду и получай решение по ней в одной транзакции, под блокировкой.** Иначе два обработчика прочитают одну и ту же историю, и деньги отправят оба.

**2. Выполняй действие только своей команды.** Остальные принадлежат тем, кто их сохранил.

**3. Называй источник каждой входящей команды** и сохраняй её один раз: например, id вебхука, а перед ним вид отправителя, чтобы один отправитель не занял имя другого. Если команда уже была, это ещё не значит, что её действие выполнено.

**4. Реши, что означает падение между решением и действием.** Случаев три:

| Действие | После падения | Пример |
|---|---|---|
| Другая сторона не узнаёт повторный вызов | Никогда не повторяй, пусть посмотрит человек | `refund` |
| Короткий вызов с ключом идемпотентности | Повтори с тем же ключом: раньше всего нового и пока ключ не истёк | `order` |
| Работа, которая занимает время и которую можно сделать снова | Скажи ядру, что попытка не удалась, и пусть оно решает о следующей | `work` |

Не обращайся с работой как с коротким вызовом. Задача, которая убивает своего обработчика, запускалась бы снова и снова как одна и та же попытка, и лимит ничего бы не значил.

**5. Пусть остановка и отзыв обгоняют остальное.** Они не ждут старых действий, а отменяют те, что ещё не начаты. Начатое могло уже произойти, пусть посмотрит человек. Прямо перед действием спроси, в силе ли оно ещё.

**6. Реши, кто что может сказать.** Людей ядро не различает. Клиент, обработчик или агент только просит. Команду выбирает хост, он же говорит, который час, считает цену и позволяет согласовать, подтвердить или остановить только тому, кому можно. Подставляй в команду только числа, которые разобрал сам: перенос строки в чужом тексте стал бы ещё одной командой. Проверяй, что на каждую команду пришло ровно одно действие.

## Журнал

[`vow_journal.py`](../python/vow_journal.py) выполняет правила с 1 по 3 на SQLite и помогает с 4 и 5: `redo` говорит, можно ли повторить действие, `overtakes` нужен для остановки, а `begin` отвечает, в силе ли ещё действие.

```python
from vow_client import Core
from vow_journal import Journal

jobs = Journal("jobs.db", Core("job"), redo=False)  # each thread or program opens its own
jobs.tell("invoice 17", "job 3", "next").effect     # ("run", 1)
jobs.tell("invoice 17", None, "done 1").effect      # ("finished",)
```

Вот весь хост для задачи из [`example_host.py`](../python/example_host.py). Рядом лежат хосты для возврата и заказа.

```python
def work(journal, name, limit, do, lease):
    """Does a job, if it is free. Any number of workers may call it, as often as they like.

    `do(number)` does the work, and raises an exception if it can't. A worker that takes longer than `lease` seconds is
    taken for dead, and then somebody else may start while it is still at it. So give a lease that is long enough.
    """
    start = journal.started(name) or f"job {limit}"  # a new limit is only for new jobs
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
```

[`test_hosts.py`](../tests/test_hosts.py) убивает обработчиков этого хоста настоящими сигналами, устраивает им гонки и заставляет банк и магазин отказывать. Хосты проверены тестами, а не доказаны.

Человек, который подтверждает, что деньги не ушли, должен быть в этом уверен: медленный запрос в банк может ещё выполняться.
