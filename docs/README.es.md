# vow

**Demuestra un paso. La promesa se cumple en todo historial.**

[![check](https://github.com/NotFully/vow/actions/workflows/check.yml/badge.svg)](https://github.com/NotFully/vow/actions/workflows/check.yml)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](../LICENSE)
![status](https://img.shields.io/badge/status-experiment-orange)

[English](../README.md) · [Русский](README.ru.md) · [简体中文](README.zh-CN.md) · **Español** · [Português](README.pt-BR.md) · [Deutsch](README.de.md)

`vow` es una biblioteca para [Rattle](https://github.com/anthropics/rattle), el lenguaje de Anthropic parecido a Rust cuyo compilador comprueba demostraciones sobre tu código. Sirve para procesos en los que algo no debe ocurrir nunca dos veces, demasiado a menudo, demasiado tarde o sin permiso: reservas, aprobaciones, tareas, pagos, las acciones de un agente de IA.

- Un asiento, una mesa o un bloqueo tiene **un solo titular a la vez**, y una reserva vencida no se puede confirmar.
- Una acción peligrosa se ejecuta **solo después de un sí**, y una vez por cada sí.
- Una tarea se intenta **como máximo** cinco veces, y nunca más una vez hecha.
- **No se devuelve más dinero** del que se pagó, por mucho que el banco repita su aviso.

Tú demuestras que un solo paso cumple la promesa. La biblioteca demuestra que la cumple cualquier historial de comandos, con repeticiones, retrasos y reinicios, en cualquier orden.

> [!WARNING]
> Esto es un experimento. Rattle es una versión preliminar de investigación, sin mantenimiento ni auditoría. No le confíes dinero real.

**Contenido:** [Por qué](#por-qué) · [Cómo funciona](#cómo-funciona) · [Inicio rápido](#inicio-rápido) · [Para qué sirve](#para-qué-sirve) · [Tu primer proceso](#tu-primer-proceso) · [Promesas](#promesas) · [Ejemplos](#ejemplos) · [Usarlo desde tu servicio](#usarlo-desde-tu-servicio) · [Qué no está demostrado](#qué-no-está-demostrado) · [Preguntas frecuentes](#preguntas-frecuentes) · [Estructura](#estructura)

## Por qué

Este tipo de código rara vez falla cuando todo va bien. Falla cuando un aviso llega dos veces, cuando una cancelación se adelanta a un pago, cuando dos clientes quieren el mismo asiento o cuando un servidor se cae a medias. Las pruebas ensayan algunos de esos órdenes, pero siempre hay más órdenes que pruebas.

Con `vow` escribes la regla una sola vez, como una promesa. El compilador la demuestra para cualquier orden de los eventos, o se niega a compilar el programa y a menudo muestra valores que la rompen.

## Cómo funciona

Un proceso es un **estado**, los **comandos** que llegan y los **efectos** que salen. Una función pura, el **paso**, toma un estado y un comando, y da el siguiente estado y un efecto.

```text
historial de comandos       →  tu paso  →  efectos
tu demostración de un paso  →  vow      →  la promesa se cumple en todo historial
```

**Una promesa es un presupuesto.** Cada efecto gasta una parte, un comando puede reponerlo y ningún paso puede dejarlo en números rojos. «Como máximo 3 descuentos» es un presupuesto de 3 que nada repone. «No devolver más de lo pagado» es un presupuesto vacío que solo reponen los pagos.

Si ningún paso puede gastar más de lo que queda, ningún historial puede. Ese es el teorema que `vow` demuestra por ti.

## Inicio rápido

Necesitas Linux x86-64 con AVX2, Python 3.9 o posterior, `curl`, `zstd`, unos 5 GB de disco y algunos GB de memoria libre.

```sh
git clone https://github.com/NotFully/vow && cd vow
tools/setup.sh
./check.sh
```

Anthropic no publica binarios, así que `setup.sh` descarga el compilador de [rattleup](https://github.com/mikamika06/rattleup), una compilación no oficial. Comprueba el SHA-256 que [varias personas](https://github.com/anthropics/rattle/issues/13) obtuvieron al compilar por su cuenta el mismo commit. `check.sh` tarda unos minutos.

## Para qué sirve

Busca una frase con «nunca» o «como máximo» sobre una sola cosa que tenga vida propia.

| Tu caso | Empieza por |
|---|---|
| Un asiento, una mesa, una habitación de hotel para una noche, una cita con el médico, un nombre de usuario, un bloqueo de archivo | [`booking`](../examples/booking) |
| Mercancía de un almacén, entradas sin asiento, conexiones, licencias | [`stock`](../examples/stock) |
| Un despliegue, un pago o un borrado que necesita aprobación, un acceso que se puede revocar | [`approval`](../examples/approval) |
| Una tarea en una cola, un webhook por entregar, un correo por enviar, cualquier cosa con reintentos | [`job`](../examples/job) |
| Lo que un agente de IA o un script puede gastar y hacer | [`agent`](../examples/agent) |
| Un límite de usos: cupones, códigos de acceso, invitaciones, pruebas gratuitas | [`coupon`](../examples/coupon) |
| Algo periódico que la gente puede detener: cobros, boletines, recordatorios | [`subscription`](../examples/subscription) |
| Dinero que entra y se devuelve | [`order`](../examples/order), [`refund`](../examples/refund) |

No sirve para todo:

- **«Al final ocurrirá.»** Demuestra que un correo no se envía dos veces, no que llegue.
- **Reglas sobre muchas cosas a la vez.** El estado todavía no puede contener una lista, así que hay un proceso por asiento y ninguno para «no más de media sala».
- **Cálculos, informes y búsquedas.** No tienen comandos ni promesas.

## Tu primer proceso

Vamos a crear un cupón que da un descuento solo tantas veces como permite su límite. Parte de la plantilla:

```sh
tools/new.sh promo
```

Tiene cuatro archivos. En cada uno conservas el principio y sustituyes el final. Copia de aquí los símbolos poco habituales. La versión terminada está en [`examples/coupon`](../examples/coupon).

**1. Escribe el paso.** En `src/main.rt`, sustituye todo lo que hay debajo de `use vow::Process;` por este bloque y el siguiente.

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

**2. Escribe las promesas** como contrato de una función. `is` dice que el programa sigue la especificación y empieza en el estado correcto. `limited` dice que, para cualquier límite y cualquier historial, los descuentos no suman más que el límite. `main` la ejecuta como programa, con las palabras del paso 5.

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

**3. Di qué es lo correcto.** En `specs/Lib.antt`, sustituye todo lo que hay debajo de `Valid _ = ⊤`. Aquí están otra vez el estado inicial y el paso, ahora como matemáticas, y lo que cuenta la promesa.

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

**4. Nombra el presupuesto y demuestra un paso.** En `proofs/Lib.antt`, sustituye todo lo que hay debajo de `stays _ _ _ = tt`. Aquí el presupuesto es simplemente lo que queda del límite.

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

Las importaciones del principio de este archivo conservan los nombres de la plantilla, así que cambia dos: `notices` → `discounts`, `decide-returns-clause-once-goal` → `decide-returns-clause-limited-goal`.

**5. Dale palabras**, para que cualquier lenguaje pueda usarlo. En `src/host.rt`, sustituye todo lo que hay debajo de la línea que empieza por `use crate::`. La biblioteca se ocupa del resto de la lectura y la escritura.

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

| Has escrito | Significa |
|---|---|
| `ensures` | Lo que se cumple siempre que la función devuelve un resultado |
| `#[total]` | La función siempre termina y nunca entra en pánico |
| `ghost` | Solo para las demostraciones: no está en el programa |
| `Affords step Valid left discounts (λ _. 0)` | Ningún paso gasta más `discounts` de lo que queda en `left`, y ningún comando repone nada |
| `grind_qf`, `omega`, `tt` | «Busca tú la demostración»: por casos, con aritmética o porque no hay nada que demostrar |
| `known.run.ensures.value` | Lo que el contrato de `vow::run` garantiza sobre esta llamada |
| `at_most` | El teorema de la biblioteca que lleva de un paso a cualquier historial |

Ahora compílalo y pregúntale por tres usos de un cupón con límite 2:

```sh
tools/build.py examples/promo
printf 'coupon 2\nuse\nuse\nuse\n\n' | bin/promo   # discount, discount, used_up
```

**Y luego rómpelo.** Haz que usar el cupón no cueste nada: escribe `left: self.left` en el código y `left = state.left` en la especificación. Ambos siguen coincidiendo, pero la promesa ya no se cumple y la compilación falla. Resumido:

```text
[FAILED] promo theorem 4.2s
23 | limited state command ok = grind_qf
      The hypotheses hold, and the goal fails, where it asks for
      `left (step state command).0 + discounts (step state command).1 ≤ left state + 0`,
      at `left (step state command).0` = `1`, `discounts (step state command).1` = `1`,
         `command` = `Use`, `state.left` = `1`, ...
```

Encontró el caso por sí solo: queda un uso, se da un descuento y sigue quedando un uso.

## Promesas

| Promesa | Teorema | Qué demuestras de un paso |
|---|---|---|
| Como máximo *N* veces | `at_most` | Cada efecto cabe en lo que queda de *N* |
| No sale más de lo que entra | `covered` | Los efectos solo gastan lo que aportaron los comandos |
| Como máximo *N*, más lo que permitan los comandos | `kept` | Lo mismo, pero con algo disponible desde el principio |
| Lo mismo en cualquier parte del historial | `within` | Lo mismo, y un límite a lo que puede quedar |
| Silencio después de un comando | `silent` | El comando inicia el silencio y ningún comando permitido lo rompe |
| Silencio hasta un comando | `until` | Lo mismo, desde el principio |
| Silencio después de una respuesta, como «es tuyo» | `since` | La respuesta inicia el silencio y ningún comando permitido lo rompe |
| Los dos anteriores, hasta el final del historial | `for_good`, `onward` | Lo mismo |
| Los comandos posteriores nunca cambian las respuestas anteriores | `earlier` | Nada: se cumple en todo proceso |
| Un reinicio no cambia nada | `resumes` | Nada: se cumple en todo proceso |

Están en [`Promises.antt`](../vow/lemmas/Promises.antt), con comentarios en inglés. El código está en [`lib.rt`](../vow/src/lib.rt): el trait `Process`, `run`, que convierte un historial en efectos, y `recover`, que lo convierte en un estado.

## Ejemplos

| Ejemplo | Qué está demostrado |
|---|---|
| [`coupon`](../examples/coupon) | Un código no da descuento más veces de las que permite su límite. |
| [`booking`](../examples/booking) | Lo tiene un solo cliente a la vez, hasta el plazo que se le comunicó. Una reserva vencida no se puede confirmar. Se reserva una vez, y una más por cada liberación. |
| [`stock`](../examples/stock) | En cualquier parte del historial no se entrega más de lo que hay, más lo que se devuelve. |
| [`approval`](../examples/approval) | Solo se ejecuta después de un sí, y una vez por cada uno. Dos clics en «aprobar» la permiten una vez, y nada se ejecuta tras una revocación. |
| [`job`](../examples/job) | La tiene un solo proceso a la vez. Empieza como máximo tantas veces como permite su límite, y nunca más una vez hecha. |
| [`agent`](../examples/agent) | Nunca gasta más que su presupuesto. Cada acción peligrosa necesita su propio sí, cada vez. Después de una parada no hace nada. |
| [`order`](../examples/order) | Las entradas se compran como máximo una vez y cada reembolso se envía como máximo una vez. Los reembolsos nunca superan el precio ni lo que el banco comunicó como pagado, y no se compra ni se devuelve nada antes de un pago por el importe correcto. Una cancelación anterior a ese pago es definitiva. |
| [`subscription`](../examples/subscription) | Cada periodo se cobra como máximo una vez, y ninguno entre una cancelación y la siguiente reanudación. |
| [`refund`](../examples/refund) | Al banco se le pide el dinero como máximo una vez por intento, y un intento nuevo necesita que una persona confirme que el anterior no envió dinero. Nunca se le pide antes de que acepte el proveedor de la entrada. |

Para revisar un ejemplo, lee primero las líneas `ensures` de `src/main.rt` y luego `specs/Lib.antt`: qué cuentan las promesas y cómo es el paso. Que el código hace lo mismo lo comprueba la máquina.

## Usarlo desde tu servicio

Cada proceso es también un programa que lee comandos como texto e imprime efectos, así que puedes llamarlo desde cualquier lenguaje. Hay un pequeño [cliente de Python](../python/vow_client.py):

```python
from vow_client import Core

refund = Core("refund")
refund.decide("external 5000", ["next", "provider_accepted", "next"])          # ("send_back", 1, 5000)
refund.decide("external 5000", ["next", "provider_accepted", "next", "next"])  # ("check_by_hand", 1)
```

En la segunda llamada, el host, que es tu servicio, se cayó después de `send_back` y no sabe si el banco recibió la petición. El núcleo no vuelve a pedírselo al banco: hace que lo revise una persona.

**El núcleo solo es tan bueno como el host que lo rodea.** Cuatro reglas mantienen las promesas también fuera de él:

1. **Guarda el comando y obtén su decisión en una sola transacción, con un bloqueo.** Si no, dos procesos leen el mismo historial y ambos envían el dinero.
2. **Ejecuta solo el efecto de tu propio comando.** Los demás pertenecen a quien los guardó.
3. **Indica el origen de cada comando que llega**, como el id de un webhook, y guárdalo una sola vez. Que ya hubiera llegado no significa que su efecto se ejecutara.
4. **Prevé una caída o un tiempo de espera agotado entre decidir y ejecutar.** Si la otra parte acepta una clave de idempotencia, ejecuta el efecto otra vez con la misma clave, antes que cualquier otro más reciente y antes de que la clave caduque. Si no, no lo repitas nunca y deja que lo revise una persona.

[`vow_journal.py`](../python/vow_journal.py) se ocupa de las tres primeras con SQLite. Este es un host completo para reembolsos, tomado de [`example_host.py`](../python/example_host.py), que muestra las dos respuestas a la cuarta:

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

[`test_hosts.py`](../tests/test_hosts.py) hace caer estos hosts en cada punto, enfrenta a dos procesos y hace fallar al banco y a la tienda. Las versiones anteriores de este README no tenían bloqueo y enviaban el dinero dos veces. Quien confirma que no se envió dinero tiene que estar seguro: una petición lenta al banco puede seguir en curso.

## Qué no está demostrado

- **Que ocurra algo bueno.** Las promesas dicen lo que nunca ocurre. Un programa que lo rechazara todo las cumpliría. Solo `is` lo descarta, y vale lo que valga el paso de la especificación, así que léelo también.
- **El host.** El núcleo solo decide. Los hosts de ejemplo están probados con tests, no demostrados.
- **Lo que no prometiste.** Rompe tu código a propósito, como hace [`test_mutants.py`](../tests/test_mutants.py), y mira si alguna promesa lo nota.
- **El texto alrededor del núcleo.** De `host.rt` se demuestra que es seguro en memoria. Que lea e imprima lo correcto solo está comprobado con pruebas.
- **Rattle.** Confías en su front end, en su verificador y en su modelo de x86, que [tienen fallos conocidos](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md), y aquí también en el compilador precompilado y en las demostraciones de la biblioteca estándar que trae registradas.

Los ejemplos son pequeños a propósito. Un pedido pagado por partes pasa a una persona. Un periodo que llega después de otro posterior se da por perdido. Una reanudación que llega tarde reanuda la suscripción, salvo que su origen ya se conozca. Las horas son las que indica el host, y un proceso al que el host ha dejado de esperar puede seguir trabajando cuando empieza el siguiente.

## Preguntas frecuentes

**¿Puedo usarlo en producción?** No para decidir sobre dinero real. Puedes ejecutarlo junto a tu propio código, comparar ambos y registrar las diferencias.

**¿Es una idea nueva?** No. Es un invariante inductivo sobre una máquina de estados, algo que se demuestra desde hace mucho en TLA+, Dafny, Coq y Lean, y la forma de un proceso se parece al [decider](https://equinox-project.github.io/equinox-js/docs/core-concepts/decider) de event sourcing. En Rattle, [pest](https://github.com/elecnix/pest) demuestra «preguntado una sola vez» para su propio diario de recuperación, y [rattle-ledger](https://github.com/asdat/rattle-ledger) comprueba reembolsos con Z3. `vow` empaqueta la técnica para que demuestres un paso y obtengas un programa.

**¿Por qué se escribe el paso dos veces?** Una para ejecutarlo y otra para leerlo. La compilación demuestra que coinciden, y así detecta descuidos. No puede detectar un error que esté en ambos, y para eso están las promesas.

**¿Tengo que saber escribir demostraciones?** Menos de lo que parece. En los ejemplos, casi cada hecho sobre un paso es una sola llamada a una táctica. Lo difícil es elegir bien la promesa y el presupuesto.

**¿Por qué no escribir solo pruebas?** Haz ambas cosas. Incluso las pruebas aleatorias comprueban solo algunos historiales. Una demostración los cubre todos, pero solo en lo que prometiste.

**¿Cómo llamo a mi propio proceso desde Python?** Compílalo y escribe `Core("promo").decide("coupon 2", ["use"])`. Las palabras son las de su `src/host.rt`.

**¿Es rápido?** Una llamada desde Python tarda alrededor de un milisegundo, casi todo para arrancar el programa. Cada llamada repite todo el historial, así que sirve para un pedido con decenas de comandos y no para un registro con millones.

**¿Puede el estado contener una lista?** Todavía no, porque los estados y los comandos tienen que ser `Copy`. Usa un proceso por elemento, como hace `refund` con cada entrada.

**¿Y macOS, Windows o ARM?** Aquí no están soportados.

**Una demostración falla y no veo por qué.** Mira primero los valores del mensaje, porque a menudo son un error real. Si son imposibles, a la demostración le falta un hecho. Ponlo en lugar de `Valid`, como `Costs` en [la demostración de `refund`](../examples/refund/proofs/Lib.antt). La [guía de Rattle para escribir demostraciones](https://github.com/anthropics/rattle/blob/main/skills/rattle/SKILL.md) es una buena referencia.

## Estructura

| Ruta | Contenido |
|---|---|
| `vow/` | La biblioteca: código, especificaciones, lemas y demostraciones |
| `examples/`, `template/` | Los procesos anteriores y el comienzo del tuyo |
| `python/` | El cliente, el diario y los hosts de ejemplo |
| `tests/` | Historiales aleatorios frente a modelos sencillos, caídas y carreras, y errores introducidos a propósito |
| `tools/` | El instalador, la herramienta de plantillas y una compilación sin Bazel |

`./check.sh` lo demuestra y lo prueba todo. `./check.sh --full` además introduce errores, y cada uno tiene que ser rechazado.

## Licencia

[Apache-2.0](../LICENSE). Este proyecto no es oficial ni está afiliado a Anthropic.
