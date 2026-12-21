# vow

**Докажи один шаг и получи любую историю.**

[![check](https://github.com/NotFully/vow/actions/workflows/check.yml/badge.svg)](https://github.com/NotFully/vow/actions/workflows/check.yml)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](../LICENSE)
![status](https://img.shields.io/badge/status-experiment-orange)

[English](../README.md) · **Русский** · [简体中文](README.zh-CN.md) · [Español](README.es.md) · [Português](README.pt-BR.md) · [Deutsch](README.de.md)

`vow` — библиотека для [Rattle](https://github.com/anthropics/rattle), похожего на Rust языка Anthropic, в котором код проверяется доказательствами. Она для процессов, которые обязаны держать обещание: заказов, возвратов, подписок, промокодов.

- Билеты куплены **не больше одного раза**, сколько бы раз банк ни повторил уведомление.
- Возвращено **не больше**, чем оплачено.
- После отмены **ничего** не списывается.

Ты доказываешь, что обещание держит один шаг. Библиотека доказывает, что его держит любая история команд: с повторами, опозданиями и перезапусками, в любом порядке.

> [!WARNING]
> Это эксперимент. Rattle — исследовательское превью без поддержки и аудита. Настоящие деньги ему не доверяй.

**Содержание:** [Зачем](#зачем) · [Как это работает](#как-это-работает) · [Быстрый старт](#быстрый-старт) · [Первый процесс](#первый-процесс) · [Обещания](#обещания) · [Примеры](#примеры) · [Как вызвать из своего сервиса](#как-вызвать-из-своего-сервиса) · [Что не доказано](#что-не-доказано) · [Вопросы](#вопросы) · [Что где лежит](#что-где-лежит)

## Зачем

Платёжный код редко ломается, когда всё идёт по плану. Он ломается, когда банк дважды присылает одно уведомление, когда отмена обгоняет оплату или когда сервер падает сразу после запроса на возврат. Тесты проверяют некоторые из таких порядков событий, но порядков всегда больше, чем тестов.

С `vow` правило записывается один раз, как обещание. Дальше компилятор либо доказывает его для любого порядка событий, либо отказывается собирать программу и обычно показывает значения, на которых оно нарушается.

## Как это работает

Процесс — это **состояние**, входящие **команды** и исходящие **действия**. Одна чистая функция, **шаг**, берёт состояние и команду и возвращает новое состояние и действие.

```mermaid
flowchart LR
    C["История команд"] --> S["Шаг (пишешь ты)"]
    S --> E["Действия"]
    S -- "новое состояние" --> S
    P["Доказательство про один шаг (ты)"] --> V["vow"]
    V --> T["Обещание верно для любой истории"]
```

**Обещание — это бюджет.** Действия его тратят, некоторые пополняют, и ни один шаг не может увести его в минус. «Не больше 3 скидок» — бюджет 3, который ничем не пополняется. «Не вернуть больше, чем оплачено» — пустой бюджет, который пополняет только оплата.

Если в минус не уводит ни один шаг, то не уведёт и никакая история. Эту теорему `vow` доказывает за тебя.

## Быстрый старт

Нужны x86-64 Linux с AVX2, Python 3.9 или новее, `curl`, `zstd`, около 5 ГБ на диске и несколько ГБ свободной памяти.

```sh
git clone https://github.com/NotFully/vow && cd vow
tools/setup.sh
./check.sh
```

`setup.sh` скачивает неофициальную готовую сборку компилятора, потому что Anthropic бинарники не публикует, и сверяет её SHA-256 с тем, который получили несколько независимых сборщиков того же коммита. `check.sh` работает около минуты.

## Первый процесс

Сделаем промокод, который даёт скидку не чаще, чем позволяет лимит. Начинаем с заготовки:

```sh
tools/new.sh promo
```

Готовый вариант лежит в [`examples/coupon`](../examples/coupon), с ним можно сверяться.

**1. Напиши шаг** в `src/main.rt`. Это обычный код, похожий на Rust.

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

Этим заменяются типы и шаг из заготовки.

**2. Запиши обещание** контрактом функции в том же файле. Он говорит: для любого лимита и любой истории скидок в сумме не больше лимита. `main` просто пробует это один раз.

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

**3. Скажи то же самое в спецификации**, в `specs/Lib.antt`. Этот файл читает человек. В нём ещё раз записан шаг, но уже как математика, и то, что обещание считает. Сборка доказывает, что код делает ровно это.

```antt
-- The same step as `apply`, which the build compares with the code.
abbrev pub step : State → Command → State × Effect
step state types.Command.Use =
    cond (eqb state.left 0) (state, types.Effect.Nothing) (record { left = state.left - 1 }, types.Effect.Discount)

-- What the promise counts.
abbrev pub discounts : Effect → ℕ
discounts = elim [ types.Effect.Discount ↦ 1 | types.Effect.Nothing ↦ 0 ]
```

**4. Назови бюджет и докажи один шаг** в `proofs/Lib.antt`. Здесь бюджет — просто остаток лимита. `grind_qf` — тактика, которая сама перебирает случаи.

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

Последние строки передают это теореме `at_most` из библиотеки, остальное делает она.

В импортах в начале этого файла остались имена из заготовки, поменяй два из них: `notices` → `discounts`, `decide-returns-clause-once-goal` → `decide-returns-clause-limited-goal`.

Собираем и запускаем:

```sh
tools/build.py examples/promo
bin/promo && echo works
```

**А теперь сломай.** Пусть использование ничего не стоит: напиши `left: self.left` в коде и `left = state.left` в спецификации. Между собой они по-прежнему совпадают, но обещание нарушено, и сборка падает:

```text
[FAILED] promo theorem 2.6s
24 | limited state command ok = grind_qf
      The hypotheses hold, and the goal fails, where it asks for
      `left (step state command).0 + discounts (step state command).1 ≤ left state + 0`,
      at `left (step state command).0` = `1`, `discounts (step state command).1` = `1`,
         `command` = `Use`, `state.left` = `1`, ...
```

Случай найден сам: осталось одно использование, скидка выдана, и всё ещё осталось одно использование.

## Обещания

| Обещание | Теорема | Что доказать про один шаг |
|---|---|---|
| Не больше *N* раз | `at_most` | Действие укладывается в остаток от *N* |
| Ушло не больше, чем пришло | `covered` | Бюджет сначала пуст, пополняет его только приход |
| Тишина после команды | `silent` | Команда включает тишину, разрешённые команды её не нарушают |
| Тишина до команды | `still` | То же самое, но с самого начала |
| Перезапуск ничего не меняет | `resumes` | Ничего: это верно для любого процесса |

Они лежат в [`Promises.antt`](../vow/lemmas/Promises.antt), с комментариями. Код — в [`lib.rt`](../vow/src/lib.rt): трейт `Process`, функция `run`, которая превращает историю в действия, и `recover`, которая превращает её в состояние.

## Примеры

| Пример | Что доказано |
|---|---|
| [`coupon`](../examples/coupon) | Скидок по коду не больше лимита. |
| [`order`](../examples/order) | Билеты куплены максимум раз. Возвратов не больше, чем оплачено. |
| [`subscription`](../examples/subscription) | Каждый период списан максимум раз, а от отмены до возобновления списаний нет. |
| [`refund`](../examples/refund) | Банк спрошен максимум раз, на сумму не больше цены и не раньше, чем согласится поставщик билета. |

В каждом читай `specs/Lib.antt` и строки `ensures` в `src/main.rt`. Остальное проверяет машина.

## Как вызвать из своего сервиса

`order`, `subscription` и `refund` — ещё и программы: они читают команды текстом и печатают действия, так что вызвать их можно из любого языка. Для Python есть небольшой [клиент](../python/vow_client.py):

```python
from vow_client import Core

refund = Core("refund")
refund.decide("external 5000", ["next", "provider_accepted", "next"])          # ("send_back", 5000)
refund.decide("external 5000", ["next", "provider_accepted", "next", "next"])  # ("check_by_hand",)
```

Во втором вызове хост упал после `send_back` и не знает, дошёл ли запрос до банка. Второй раз ядро банк не спросит, а позовёт человека.

Хост, то есть твой сервис, должен соблюдать один порядок: **сохранить команду, спросить ядро, выполнить действие.** Вот главное из [`example_host.py`](../python/example_host.py), его можно запустить:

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

Если всё упадёт в любом месте, просто вызови функцию ещё раз: ядро продолжит по сохранённым командам.

## Что не доказано

- **Хост.** Ядро только решает. Сохранена ли команда и выполнено ли действие, оно не знает, поэтому невыполненные после падения действия должен замечать хост.
- **То, что не обещано.** Слабое обещание тоже доказывается. Читай контракты и ломай код нарочно, как в [`test_mutants.py`](../tests/test_mutants.py).
- **Текст вокруг ядра.** Для `host.rt` доказана безопасность памяти. Что он правильно читает и печатает, проверяют только тесты.
- **Сам Rattle.** Приходится доверять его фронтенду, проверяющему и модели x86, у которых [есть известные дыры](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md), а здесь ещё готовой сборке компилятора и записанным в ней доказательствам стандартной библиотеки.

## Вопросы

**Можно в прод?** Решать судьбу настоящих денег — нет. Можно запустить рядом со своим кодом, сравнивать ответы и писать расхождения в лог.

**Надо уметь писать доказательства?** Меньше, чем кажется. В примерах почти каждый факт про шаг — это один вызов тактики, а остальное уже есть в заготовке. Трудное — выбрать правильное обещание и бюджет.

**Почему не просто тесты?** Нужно и то и другое. Тесты проверяют истории, которые ты придумал. Доказательство охватывает все, но только в том, что обещано.

**Это быстро?** Вызов из Python занимает около половины миллисекунды на ноутбуке, и почти всё это запуск программы. Каждый вызов проигрывает всю историю заново, поэтому это подходит для заказа с десятками команд, а не для журнала на миллионы.

**Можно хранить в состоянии список?** Пока нет: состояния и команды должны быть `Copy`. Заводи отдельный процесс на каждый элемент, как `refund` на каждый билет.

**А macOS, Windows, ARM?** Здесь не поддерживаются.

**Доказательство падает, и непонятно почему.** Сначала посмотри на значения в сообщении: часто это настоящая ошибка. Если таких значений быть не может, доказательству не хватает факта: добавь его в `Valid`, то есть в то, что всегда верно для состояния. Хороший справочник — [скилл самого Rattle](https://github.com/anthropics/rattle/blob/main/skills/rattle/SKILL.md).

## Что где лежит

| Путь | Что там |
|---|---|
| `vow/` | Библиотека: код, спецификации, леммы и доказательства |
| `examples/`, `template/` | Процессы из таблицы и начало для твоего |
| `python/` | Клиент и пример хоста |
| `tests/` | Случайные истории против простых моделей, кривой ввод и нарочные поломки |
| `tools/` | Установка, создание из заготовки и сборка без Bazel |

`./check.sh` доказывает и тестирует всё. `./check.sh --full` ещё и вносит ошибки, каждая из которых должна быть отклонена.

## Лицензия

[Apache-2.0](../LICENSE). Проект неофициальный, с Anthropic не связан.
