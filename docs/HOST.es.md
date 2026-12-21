# Reglas para hosts

[Volver al README](README.es.md) · [English](HOST.md) · [Русский](HOST.ru.md) · [简体中文](HOST.zh-CN.md) · **Español** · [Português](HOST.pt-BR.md) · [Deutsch](HOST.de.md)

Un núcleo de `vow` solo decide. Tu servicio, el host, guarda los comandos, pregunta al núcleo y ejecuta los efectos. Las promesas están demostradas para el núcleo. Estas seis reglas hacen que también se cumplan para tus usuarios.

**1. Guarda el comando y obtén su decisión en una sola transacción, con un bloqueo.** Si no, dos workers leen el mismo historial y ambos envían el dinero.

**2. Ejecuta solo el efecto de tu propio comando.** Los demás pertenecen a quien los guardó.

**3. Indica el origen de cada comando que llega** y guárdalo una sola vez: el id de un webhook, precedido por el tipo de remitente, para que un remitente no pueda gastar el nombre de otro. Que ya hubiera llegado no significa que su efecto se ejecutara.

**4. Decide qué significa una caída entre decidir y ejecutar.** Hay tres casos:

| El efecto | Después de una caída | Ejemplo |
|---|---|---|
| La otra parte no reconoce una llamada repetida | No lo repitas nunca. Que lo revise una persona. | `refund` |
| Una llamada corta con clave de idempotencia | Repítelo con la misma clave, antes que cualquier otro más reciente y antes de que la clave caduque | `order` |
| Un trabajo que lleva tiempo y se puede rehacer | Dile al núcleo que el intento ha fallado y deja que decida sobre otro | `work` |

No trates nunca un trabajo como una llamada corta. Una tarea que mata a su worker empezaría una y otra vez como el mismo intento, y su límite no significaría nada.

**5. Deja que una parada o una revocación se adelante.** No debe esperar a efectos anteriores, y cancela los que no han empezado. Lo que ya empezó puede haber ocurrido, así que debe revisarlo una persona. Justo antes de ejecutar un efecto, pregunta si sigue en pie.

**6. Decide quién puede decir qué.** El núcleo no conoce a nadie. Un cliente, un worker o un agente solo pide. Tu host elige el comando, dice qué hora es, mide el coste y deja que solo la persona adecuada apruebe, confirme o pare. Pon en un comando solo números que hayas analizado tú. Un salto de línea en el texto de alguien sería otro comando. Comprueba que hay un efecto por cada comando.

## El diario

[`vow_journal.py`](../python/vow_journal.py) cumple las reglas 1 a 3 con SQLite y ayuda con la 4 y la 5: `redo` dice si un efecto se puede repetir, `overtakes` es para una parada y `begin` dice si un efecto sigue en pie.

```python
from vow_client import Core
from vow_journal import Journal

jobs = Journal("jobs.db", Core("job"), redo=False)  # each thread or program opens its own
jobs.tell("invoice 17", "job 3", "next").effect     # ("run", 1)
jobs.tell("invoice 17", None, "done 1").effect      # ("finished",)
```

Este es el host completo de una tarea, tomado de [`example_host.py`](../python/example_host.py). Junto a él están los de un reembolso y un pedido.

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

[`test_hosts.py`](../tests/test_hosts.py) mata a los workers de este host con señales reales, los enfrenta entre sí y hace fallar al banco y a la tienda. Los hosts están probados con tests, no demostrados.

Quien confirma que no se envió dinero tiene que estar seguro: una petición lenta al banco puede seguir en curso.
