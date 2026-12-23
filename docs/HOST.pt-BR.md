# Regras para hosts

[Voltar ao README](README.pt-BR.md) · [English](HOST.md) · [Русский](HOST.ru.md) · [简体中文](HOST.zh-CN.md) · [Español](HOST.es.md) · **Português** · [Deutsch](HOST.de.md)

Um núcleo de `vow` só decide. O seu serviço, o host, guarda os comandos, pergunta ao núcleo e executa os efeitos. As promessas são provadas para o núcleo. Estas seis regras fazem com que elas valham também para os seus usuários.

**1. Guarde o comando e obtenha a decisão sobre ele em uma única transação, com uma trava.** Senão, dois workers leem o mesmo histórico, e os dois enviam o dinheiro.

**2. Execute só o efeito do seu próprio comando.** Os outros pertencem a quem os guardou.

**3. Informe a origem de cada comando que chega** e guarde-o uma única vez: o id de um webhook, com o tipo de remetente na frente, para que um remetente não gaste o nome de outro. Já ter chegado antes não quer dizer que o efeito foi executado.

A mesma mensagem pode chegar de novo enquanto a primeira entrega ainda está em andamento. Se a sua reserva só pergunta "quem a segura é esta mesma mensagem?", as duas seguem, e uma chamada paga sai duas vezes. Uma reserva pertence a um worker, e não a uma mensagem. O núcleo `job` faz isso certo:

```python
jobs.tell("message 42", "job 3", "next").effect  # ("run", 1): the first delivery makes the paid call
jobs.peek("message 42", "job 3", "next")         # ("busy", 1): the same message again, meanwhile
```

**4. Decida o que significa uma queda entre decidir e executar.** Há quatro casos:

| O efeito | Depois de uma queda | Exemplo |
|---|---|---|
| O outro lado não reconhece uma chamada repetida | Nunca repita. Deixe uma pessoa verificar. | `refund` |
| Uma chamada curta com chave de idempotência | Repita com a mesma chave, antes de qualquer outro mais novo e antes que a chave expire | `order`, `bill` |
| Um trabalho que leva tempo e pode ser refeito | Diga ao núcleo que a tentativa falhou e deixe que ele decida sobre outra | `work` |
| Uma ação que não pode ser repetida e que alguém pode proibir até o último momento | Comece uma vez e nunca mais. Deixe uma pessoa verificar. | `act`, `guarded` |

**Não ter resposta não significa que nada aconteceu.** Um timeout ou uma conexão cortada pode vir depois que o dinheiro já saiu. Trate isso como uma queda, pela mesma linha da tabela. Só um não claro do outro lado é um não.

Nunca trate um trabalho como uma chamada curta. Uma tarefa que mata o seu worker começaria de novo e de novo como a mesma tentativa, e o limite não significaria nada.

**5. Deixe uma parada ou uma revogação passar na frente.** Ela não pode esperar por efeitos mais antigos, e cancela os que não começaram. O que já começou pode ter acontecido, ou ainda pode acontecer, então deixe uma pessoa verificar. Se o núcleo recusar a parada, nada é cancelado. Logo antes de executar um efeito, pergunte se ele ainda está valendo.

**6. Decida quem pode dizer o quê.** O núcleo não conhece ninguém. Um cliente, um worker ou um agente só pede. O seu host escolhe o comando, diz que horas são, mede o custo e deixa que só a pessoa certa aprove, confirme ou pare. Coloque em um comando apenas números que você mesmo interpretou. Uma quebra de linha no texto de alguém seria outro comando. Confira se há um efeito para cada comando.

## O diário

[`vow_core.Journal`](../python/vow_core/journal.py) cumpre as regras 1 a 3 com SQLite e ajuda com a 4 e a 5: `redo` diz se um efeito pode ser repetido, `overtakes` nomeia a resposta que significa sim a uma parada, `performs` nomeia os efeitos que o seu host executa, para que `undone` os mostre mesmo se a falha ocorrer antes de `begin`, e `begin` diz se é para executar um efeito agora. `undone`, `overtaken` e `declined` listam o que uma pessoa precisa verificar.

Instale com `pip install vow-core`, ou com `pip install "vow-core[postgres]"` para o do Postgres.

```python
from vow_core import Core, Journal

jobs = Journal("jobs.db", Core("job"), redo=False)  # each thread or program opens its own
jobs.tell("invoice 17", "job 3", "next").effect     # ("run", 1)
jobs.tell("invoice 17", None, "done 1").effect      # ("finished",)
```

O SQLite mantém o diário em uma só máquina e bloqueia o arquivo inteiro. Se os workers estão em várias máquinas, [`vow_core.postgres`](../python/vow_core/postgres.py) mantém o mesmo diário no Postgres, com psycopg 3, e bloqueia só a tarefa ou o pedido em questão, enquanto os outros seguem:

```python
import psycopg
from vow_core.postgres import PostgresJournal

db = psycopg.connect("postgresql://...", autocommit=True)  # each thread or program opens its own
jobs = PostgresJournal(db, Core("job"), redo=False)
```

Se a conexão cair, ninguém sabe se a última chamada foi gravada. Por isso, capture o erro, abra um novo diário e recomece o host do início, como depois de uma falha. Um Postgres com `synchronous_commit = off` é recusado, porque pode esquecer uma decisão depois que o dinheiro já saiu. O mesmo pode acontecer quando uma réplica assíncrona assume.

Este é o host completo de uma tarefa, tirado de [`example_host.py`](../python/example_host.py). Ao lado dele estão os de um reembolso, de um pedido, de uma assinatura, de uma aprovação, de um agente, de uma reserva e de um estoque. O da reserva segura vários lugares juntos, ou nenhum.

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

[`test_hosts.py`](../tests/test_hosts.py) mata os workers deste host com sinais de verdade, coloca-os para competir e faz o banco e a loja falharem. Os hosts são testados, não provados.

Quem confirma que nenhum dinheiro foi enviado precisa ter certeza: um pedido lento ao banco ainda pode estar em andamento.

O prazo de uma tarefa vale tanto quanto o relógio. Se ele pular para a frente, um segundo worker pode começar ao lado de um saudável, e se pular para trás, um worker morto é percebido mais tarde.
