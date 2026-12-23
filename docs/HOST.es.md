# Reglas para hosts

[Volver al README](README.es.md) · [English](HOST.md) · [Русский](HOST.ru.md) · [简体中文](HOST.zh-CN.md) · **Español** · [Português](HOST.pt-BR.md) · [Deutsch](HOST.de.md)

Un núcleo de `vow` solo decide. Tu servicio, el host, guarda los comandos, pregunta al núcleo y ejecuta los efectos. Las promesas están demostradas para el núcleo. Estas seis reglas hacen que también se cumplan para tus usuarios.

**1. Guarda el comando y obtén su decisión en una sola transacción, con un bloqueo.** Si no, dos workers leen el mismo historial y ambos envían el dinero.

**2. Ejecuta solo el efecto de tu propio comando.** Los demás pertenecen a quien los guardó.

**3. Indica el origen de cada comando que llega** y guárdalo una sola vez: el id de un webhook, precedido por el tipo de remitente, para que un remitente no pueda gastar el nombre de otro. Que ya hubiera llegado no significa que su efecto se ejecutara.

El mismo mensaje puede volver a llegar mientras su primera entrega sigue en curso. Si tu reserva solo pregunta «¿la tiene este mismo mensaje?», siguen las dos, y una llamada de pago sale dos veces. Una reserva pertenece a un worker, no a un mensaje. El núcleo `job` lo hace bien:

```python
jobs.tell("message 42", "job 3", "next").effect  # ("run", 1): the first delivery makes the paid call
jobs.peek("message 42", "job 3", "next")         # ("busy", 1): the same message again, meanwhile
```

**4. Decide qué significa una caída entre decidir y ejecutar.** Hay cuatro casos:

| El efecto | Después de una caída | Ejemplo |
|---|---|---|
| La otra parte no reconoce una llamada repetida | No lo repitas nunca. Que lo revise una persona. | `refund` |
| Una llamada corta con clave de idempotencia | Repítelo con la misma clave, antes que cualquier otro más reciente y antes de que la clave caduque | `order`, `bill` |
| Un trabajo que lleva tiempo y se puede rehacer | Dile al núcleo que el intento ha fallado y deja que decida sobre otro | `work` |
| Una acción que no se puede repetir y que alguien puede prohibir hasta el último momento | Empiézala una vez y nunca más. Que lo revise una persona. | `act`, `guarded` |

**Que no haya respuesta no significa que no haya ocurrido.** Un tiempo de espera agotado o una conexión cortada pueden llegar cuando el dinero ya ha salido. Trátalo como una caída, según la misma fila de la tabla. Solo un no claro de la otra parte es un no.

No trates nunca un trabajo como una llamada corta. Una tarea que mata a su worker empezaría una y otra vez como el mismo intento, y su límite no significaría nada.

**5. Deja que una parada o una revocación se adelante.** No debe esperar a efectos anteriores, y cancela los que no han empezado. Lo que ya empezó puede haber ocurrido, o puede ocurrir todavía, así que debe revisarlo una persona. Si el núcleo rechaza la parada, no se cancela nada. Justo antes de ejecutar un efecto, pregunta si sigue en pie.

**6. Decide quién puede decir qué.** El núcleo no conoce a nadie. Un cliente, un worker o un agente solo pide. Tu host elige el comando, dice qué hora es, mide el coste y deja que solo la persona adecuada apruebe, confirme o pare. Pon en un comando solo números que hayas analizado tú. Un salto de línea en el texto de alguien sería otro comando. Comprueba que hay un efecto por cada comando.

## El diario

[`vow_core.Journal`](../python/vow_core/journal.py) cumple las reglas 1 a 3 con SQLite y ayuda con la 4 y la 5: `redo` dice si un efecto se puede repetir, `overtakes` nombra la respuesta que significa sí a una parada, `performs` nombra los efectos que ejecuta tu host, para que `undone` los muestre aunque el fallo ocurra antes de `begin`, y `begin` dice si hay que ejecutar un efecto ahora. `undone`, `overtaken` y `declined` enumeran lo que debe revisar una persona.

Se instala con `pip install vow-core`, o con `pip install "vow-core[postgres]"` para el de Postgres.

```python
from vow_core import Core, Journal

jobs = Journal("jobs.db", Core("job"), redo=False)  # each thread or program opens its own
jobs.tell("invoice 17", "job 3", "next").effect     # ("run", 1)
jobs.tell("invoice 17", None, "done 1").effect      # ("finished",)
```

SQLite guarda el diario en una sola máquina y bloquea el archivo entero. Si los workers están en varias máquinas, [`vow_core.postgres`](../python/vow_core/postgres.py) guarda el mismo diario en Postgres, con psycopg 3, y bloquea solo la tarea o el pedido en curso, mientras los demás siguen:

```python
import psycopg
from vow_core.postgres import PostgresJournal

db = psycopg.connect("postgresql://...", autocommit=True)  # each thread or program opens its own
jobs = PostgresJournal(db, Core("job"), redo=False)
```

Si se pierde la conexión, nadie sabe si la última llamada quedó guardada. Por eso, captura el error, abre un diario nuevo y vuelve a empezar el host desde el principio, como después de una caída. Un Postgres con `synchronous_commit = off` se rechaza, porque puede olvidar una decisión cuando el dinero ya ha salido. Lo mismo puede pasar cuando una réplica asíncrona toma el relevo.

Este es el host completo de una tarea, tomado de [`example_host.py`](../python/example_host.py). Junto a él están los de un reembolso, un pedido, una suscripción, una aprobación, un agente, una reserva y unas existencias. El de la reserva retiene varios asientos juntos, o ninguno.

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

[`test_hosts.py`](../tests/test_hosts.py) mata a los workers de este host con señales reales, los enfrenta entre sí y hace fallar al banco y a la tienda. Los hosts están probados con tests, no demostrados.

Quien confirma que no se envió dinero tiene que estar seguro: una petición lenta al banco puede seguir en curso.

El plazo de una tarea vale lo que valga el reloj. Si salta hacia delante, puede empezar un segundo worker junto a uno sano, y si salta hacia atrás, uno muerto se detecta más tarde.
