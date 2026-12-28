# vow

**Demuestra un paso. La promesa se cumple en todo historial.**

[![check](https://github.com/NotFully/vow/actions/workflows/check.yml/badge.svg)](https://github.com/NotFully/vow/actions/workflows/check.yml)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](../LICENSE)
![status](https://img.shields.io/badge/status-experiment-orange)

[English](../README.md) · [Русский](README.ru.md) · [简体中文](README.zh-CN.md) · **Español** · [Português](README.pt-BR.md) · [Deutsch](README.de.md)

- **¿Escribes en Rattle?** Usa `vow`, la biblioteca: el compilador demuestra que tu proceso cumple sus promesas.
- **¿Escribes en Python?** Usa [`vow-check`](CHECK.md), `pip install vow-check`: hace caer tu código, repite mensajes y provoca carreras para encontrar dónde falla. No necesitas Rattle.

`vow` es una biblioteca para [Rattle](https://github.com/anthropics/rattle), el lenguaje de Anthropic parecido a Rust cuyo compilador comprueba demostraciones sobre tu código. Sirve para procesos en los que algo no debe ocurrir nunca dos veces, demasiado a menudo, demasiado tarde o sin permiso: reservas, aprobaciones, tareas, pagos, las acciones de un agente de IA.

- Un asiento, una mesa o un nombre de usuario tiene **un solo titular a la vez**. A quien se le dijo «es tuyo hasta las ocho» puede confirmarlo hasta las ocho.
- Una acción peligrosa se ejecuta **solo después de un sí** a esa misma pregunta, y una vez.
- Una tarea se intenta **tantas veces como permitas** y no más, y nunca de nuevo cuando un worker dice que está hecha.
- **No se devuelve más dinero** del que se pagó, por mucho que el banco repita su aviso.

Tú demuestras que un solo paso cumple la promesa. La biblioteca demuestra que la cumple cualquier historial de comandos, con repeticiones, retrasos y reinicios, en cualquier orden.

> [!WARNING]
> Esto es un experimento. Rattle es una versión preliminar de investigación, sin mantenimiento ni auditoría. No le confíes dinero real.

**Contenido:** [Por qué](#por-qué) · [Cómo funciona](#cómo-funciona) · [Inicio rápido](#inicio-rápido) · [Comprueba tu propio código](#comprueba-tu-propio-código) · [Para qué sirve](#para-qué-sirve) · [Tu primer proceso](#tu-primer-proceso) · [Promesas](#promesas) · [Ejemplos](#ejemplos) · [Usarlo desde tu servicio](#usarlo-desde-tu-servicio) · [Compilar con Bazel](#compilar-con-bazel) · [Qué no está demostrado](#qué-no-está-demostrado) · [Preguntas frecuentes](#preguntas-frecuentes) · [Estructura](#estructura)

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

## Comprueba tu propio código

¿Sobrevive tu código a una caída, a un mensaje repetido y a una carrera? `vow-check` es un paquete de Python que lo averigua, y no tienes que escribir ninguna regla. Ejecuta **tu** código en varios workers, los detiene en cualquier línea y antes de las consultas a la base de datos, los hace caer y envía mensajes dos veces. Después compara el final con lo que dejan los mismos mensajes cuando nada sale mal. No necesitas Rattle, ni compilador, ni demostraciones.

```sh
pip install vow-check
```

```python
from vow_check import check_handler

def test_payments_survive_anything():
    def make(world):
        path = world.folder / "shop.db"
        wallet.set_up(path)                                    # empty storage, new for each run
        handle = lambda message: wallet.top_up(path, message.id)   # your code
        state = lambda: wallet.balances(path)                  # what your storage holds
        return handle, state

    check_handler(make)
```

```text
The end is one that no calm run gives.
  It is           [(200,)]
  One at a time:  [(100,)]

  1. worker 1 gets message-1
  2. worker 2 gets message-1 again
  3. worker 1 stands still
       at wallet.py:19  `db.execute("UPDATE wallet SET balance = balance + 100")`
  4. worker 2 comes to its end
  5. worker 1 ends with IntegrityError: UNIQUE constraint failed: seen.id
```

`check_handler` compara tu código consigo mismo, así que no ve lo que está mal incluso en un día tranquilo. Cuando hay dinero o reservas en juego, el juez es un núcleo **demostrado**: `check_job` para lo que no debe hacerse dos veces, como un correo o una llamada al banco, `check_refund` para el dinero que se devuelve, `check_order` para lo que se envía una vez pagado, `check_booking` para lo que solo puede tener un cliente a la vez, `check_approval` para lo que antes necesita el sí de una persona, `check_subscription` para lo que se cobra cada mes, `check_agent` para el presupuesto y la parada de un agente de IA y `check_limit` para lo que hay en cantidad limitada. `check_rule` acepta una regla tuya. `vow-check log events.jsonl` busca los mismos errores en un registro de lo que ya ocurrió, sea cual sea el lenguaje del servicio.

Por defecto los workers son hilos. Con `processes=True`, en `check_handler` y `check_rule`, son [procesos reales](CHECK.md#real-processes) que mueren por `kill -9`, lo que también encuentra un archivo de bloqueo que nadie elimina y un `threading.Lock` que protege un solo proceso.

`world.proxy("localhost:5432")` se coloca entre tu código y su base de datos y [corta la conexión](CHECK.md#cut-connections): antes de que llegue una petición, o después de que `COMMIT` se haya completado y antes de la respuesta. Funciona con Postgres, Redis y HTTP.

Recorre uno tras otro los lugares donde parar y prueba más al azar. «No se encontró nada» es buena señal, pero no una demostración. En macOS, Windows y ARM juzgan modelos normales de las mismas reglas. El resto está en [la guía](CHECK.md) (en inglés).

## Para qué sirve

Busca una frase con «nunca» o «como máximo» sobre una sola cosa que tenga vida propia.

| Tu caso | Empieza por |
|---|---|
| Un asiento numerado, una mesa, una habitación de hotel para una noche, una cita con el médico a hora fija, un nombre de usuario | [`booking`](../examples/booking) |
| Mercancía de un almacén, conexiones, licencias: muchas cosas iguales | [`stock`](../examples/stock) |
| Un despliegue, un pago o un borrado que necesita un sí cada vez | [`approval`](../examples/approval) |
| Una tarea en una cola, un webhook por entregar, un correo por enviar, cualquier cosa con reintentos | [`job`](../examples/job) |
| Un presupuesto y permisos de un solo uso para lo que un agente de IA o un script pide a tu host | [`agent`](../examples/agent) |
| Un límite de usos: cupones, invitaciones, pruebas gratuitas | [`coupon`](../examples/coupon) |
| Algo periódico que la gente puede detener: cobros, boletines, recordatorios | [`subscription`](../examples/subscription) |
| Dinero que entra y se devuelve | [`order`](../examples/order), [`refund`](../examples/refund) |

`tools/new.sh NOMBRE EJEMPLO` empieza el tuyo a partir de una copia de cualquiera de ellos.

No sirve para todo:

- **«Al final ocurrirá.»** Demuestra que una tarea no empieza más de cinco veces, no que alguna vez salga bien.
- **Reglas sobre muchas cosas a la vez.** El estado todavía no puede contener una lista. Cuatro asientos juntos son cuatro reservas, y tu host tiene que soltarlas todas si no consigue cada una.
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
29 | limited state command ok = grind_qf
      The hypotheses hold, and the goal fails, where it asks for
      `left (step state command).0 + discounts (step state command).1 ≤ left state + 0`,
      at `left (step state command).0` = `1`, `discounts (step state command).1` = `1`,
         `command` = `Use`, `state.left` = `1`, ...
```

Encontró el caso por sí solo: queda un uso, se da un descuento y sigue quedando un uso.

## Promesas

| Promesa | Teorema | Qué demuestras de un paso | Ver |
|---|---|---|---|
| Como máximo *N* veces | `at_most` | Cada efecto cabe en lo que queda de *N* | [`coupon`](../examples/coupon) |
| No sale más de lo que entra | `covered` | Los efectos solo gastan lo que aportaron los comandos | [`order`](../examples/order) |
| Lo mismo en cualquier parte del historial, con *N* al principio | `kept`, `within` | Lo mismo, y un límite a lo que puede quedar | [`refund`](../examples/refund) |
| Lo mismo, pero solo cuenta lo que se pidió **y** se concedió | `settled`, `spent`, `balanced` | Lo mismo, para un comando junto con su respuesta | [`stock`](../examples/stock) |
| Silencio después de un comando | `silent` | El comando inicia el silencio y ningún comando permitido lo rompe | [`subscription`](../examples/subscription) |
| Silencio hasta un comando | `until` | Lo mismo, desde el principio | [`refund`](../examples/refund) |
| Silencio después de una respuesta, como «es tuyo» | `since` | La respuesta inicia el silencio y ningún comando permitido lo rompe | [`booking`](../examples/booking) |
| Silencio para siempre después de un comando o una respuesta | `for_good`, `onward` | Lo mismo | [`agent`](../examples/agent) |
| Tras una respuesta, un comando posterior recibe lo que se prometió | `calm_since`, `remains` | Lo mismo, y cómo se responde a ese comando | [`booking`](../examples/booking) |
| Los comandos posteriores nunca cambian las respuestas anteriores | `earlier` | Nada: se cumple en todo proceso |  |
| Un reinicio no cambia nada | `resumes` | Nada: se cumple en todo proceso |  |

Están en [`Promises.antt`](../vow/lemmas/Promises.antt), con comentarios en inglés. El código está en [`lib.rt`](../vow/src/lib.rt): el trait `Process`, `run`, que convierte un historial en efectos, y `recover`, que lo convierte en un estado.

## Ejemplos

| Ejemplo | Qué está demostrado |
|---|---|
| [`coupon`](../examples/coupon) | Un código no da descuento más veces de las que permite su límite. |
| [`booking`](../examples/booking) | Lo tiene un solo cliente a la vez, hasta el plazo que se le comunicó, y hasta entonces puede confirmarlo. Ninguna reserva dura más que tu límite, por mucho que se pida. Pasado el plazo, la respuesta ya no es sí, salvo que lo haya confirmado o haya pedido más tiempo. Lo confirmado es suyo hasta que lo cancela. |
| [`stock`](../examples/stock) | En cualquier parte del historial no se entrega más de lo que hay, más lo que se devolvió. Las devoluciones rechazadas no cuentan. |
| [`approval`](../examples/approval) | Cada pregunta tiene un número. La acción necesita primero la pregunta y después un sí a ella, y se permite una vez. Una revocación cierra todas las preguntas anteriores. |
| [`job`](../examples/job) | Empieza como máximo tantas veces como dice el límite, y una más por cada vez que una persona lo permite. Mientras un intento está en marcha, nadie más empieza hasta que se diga que ha fallado. Cuando un worker al que se le encargó dice que está hecha, no vuelve a empezar. |
| [`agent`](../examples/agent) | Lo que obtiene no suma más que el presupuesto, y las acciones peligrosas cuentan al precio que se paga. Cada una de ellas necesita primero una pregunta y después un sí a ella, y ese sí vale para esa acción a ese coste, una sola vez. Después de una parada no obtiene nada. |
| [`order`](../examples/order) | Las entradas se compran como máximo una vez y cada reembolso se envía como máximo una vez. Los reembolsos nunca superan el precio ni lo que el banco comunicó como pagado, y no se compra ni se devuelve nada antes de un pago por el importe correcto. Una cancelación anterior a ese pago es definitiva. |
| [`subscription`](../examples/subscription) | Cada periodo se cobra como máximo una vez, y ninguno entre una cancelación y la siguiente reanudación. |
| [`refund`](../examples/refund) | Al banco se le pide el dinero como máximo una vez por intento, y un intento nuevo necesita que una persona confirme que el anterior no envió dinero. Nunca se le pide antes de que acepte el proveedor de la entrada. |

Para revisar un ejemplo, lee primero las líneas `ensures` de `src/main.rt` y luego `specs/Lib.antt`: qué cuentan las promesas y cómo es el paso. Que el código hace lo mismo lo comprueba la máquina.

## Usarlo desde tu servicio

Cada proceso es también un programa que lee comandos como texto e imprime efectos, así que puedes llamarlo desde cualquier lenguaje. Hay un pequeño [cliente de Python](../python/vow_core):

Los programas y un diario para Python, en Linux y macOS: `pip install vow-core`.

```python
from vow_core import Core

refund = Core("refund")
refund.decide("external 5000", ["next", "provider_accepted", "next"])          # ("send_back", 1, 5000)
refund.decide("external 5000", ["next", "provider_accepted", "next", "next"])  # ("check_by_hand", 1)
```

En la segunda llamada, el host, que es tu servicio, se cayó después de `send_back` y no sabe si el banco recibió la petición. El núcleo no vuelve a pedírselo al banco: hace que lo revise una persona.

Tu propio proceso funciona igual: compílalo y escribe `Core("promo").decide("coupon 2", ["use"])`. Las palabras son las de su `src/host.rt`.

**El núcleo solo es tan bueno como el host que lo rodea**, y ahí es donde suelen estar los fallos. Lee [las reglas para hosts](HOST.es.md) antes de escribir uno. [`vow_core.Journal`](../python/vow_core/journal.py) cumple la mayoría por ti, y [`example_host.py`](../python/example_host.py) contiene hosts completos para un reembolso, un pedido, una suscripción, una tarea, una aprobación, un agente, una reserva y unas existencias.

## Compilar con Bazel

`vow` también es un módulo de Bazel, para las reglas propias de Rattle. Rattle no está en ningún registro, así que necesitas una copia de su repositorio en el commit que indica `tools/setup.sh`, `3237c1496`, con el compilador en `rattle/build/rattle`. El módulo de Bazel de Rattle es la carpeta `rattle/` de esa copia, no su raíz, así que esa es la ruta que debes indicar. Después:

```sh
bazel build //... --override_module=rattle=/path/to/rattle/rattle
```

Esto demuestra la biblioteca y todos los ejemplos, y falla donde falla una demostración, igual que `tools/build.py`. Los programas están en `bazel-bin/examples/`, y `bazel-bin/examples/coupon/coupon` responde igual que `bin/coupon`. Un proceso creado con `tools/new.sh` se compila como `//examples/promo`.

En tu propio módulo, añade la dependencia de `vow` e indica dónde está Rattle, ya que solo tu módulo puede hacerlo:

```python
# MODULE.bazel
bazel_dep(name = "vow", version = "0.2.0")
bazel_dep(name = "rattle")
local_path_override(module_name = "rattle", path = "/path/to/rattle/rattle")
```

También sirve un `git_override` de Rattle en `3237c1496`, con `strip_prefix = "rattle"`, siempre que `--@rattle//bazel:rattle` apunte a un compilador, porque el compilador no está en git.

```python
# BUILD.bazel
load("@rattle//bazel:rules.bzl", "rattle_binary")

rattle_binary(
    name = "promo",
    deps = ["@vow//vow", "@rattle//library/std"],
)
```

Tu compilación vuelve a comprobar las demostraciones de `vow`, igual que las de la biblioteca estándar de Rattle. Nada más cambia: `tools/setup.sh`, `tools/build.py` y `./check.sh` funcionan como antes, sin Bazel.

## Qué no está demostrado

- **Que ocurra algo bueno.** Casi todas las promesas dicen lo que nunca ocurre. Un programa que lo rechazara todo cumpliría esas. En general solo `is` lo descarta, y vale lo que valga el paso de la especificación, así que léelo también.
- **El host.** El núcleo solo decide. Los hosts de ejemplo están probados con tests, no demostrados.
- **Lo que no prometiste.** Rompe tu código a propósito, como hace [`test_mutants.py`](../tests/test_mutants.py), y mira si alguna promesa lo nota.
- **El texto alrededor del núcleo.** De `host.rt` se demuestra que es seguro en memoria. Que lea e imprima lo correcto solo está comprobado con pruebas.
- **Rattle.** Confías en su front end, en su verificador y en su modelo de x86, que [tienen fallos conocidos](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md), y aquí también en el compilador precompilado y en las demostraciones de la biblioteca estándar que trae registradas.

Los ejemplos son pequeños a propósito. Las horas son las que indica el host. Unas existencias no saben quién tiene qué, así que tu host comprueba cada devolución. Un worker al que el host ha dejado de esperar puede seguir trabajando cuando empieza el siguiente. Un pedido pagado por partes pasa a una persona, y un periodo de cobro que llega después de otro posterior se da por perdido.

## Preguntas frecuentes

**¿Puedo usarlo en producción?** No para decidir sobre dinero real. Puedes ejecutarlo junto a tu propio código, comparar ambos y registrar las diferencias.

**¿Es una idea nueva?** No. Es inducción sobre una máquina de estados, como se hace desde hace mucho en TLA+, Dafny, Coq y Lean, y un proceso se parece al [decider](https://equinox-project.github.io/equinox-js/docs/core-concepts/decider) de event sourcing. `vow` lo empaqueta para que demuestres un paso y obtengas un programa.

**¿Por qué se escribe el paso dos veces?** Una para ejecutarlo y otra para leerlo. La compilación demuestra que coinciden, y así detecta descuidos. No puede detectar un error que esté en ambos, y para eso están las promesas.

**¿Tengo que saber escribir demostraciones?** Menos de lo que parece. En los ejemplos, casi cada hecho sobre un paso es una sola llamada a una táctica. Lo difícil es elegir bien la promesa y el presupuesto.

**¿Por qué no escribir solo pruebas?** Haz ambas cosas. Incluso las pruebas aleatorias comprueban solo algunos historiales. Una demostración los cubre todos, pero solo en lo que prometiste.

**¿Es rápido?** Una llamada desde Python tarda alrededor de un milisegundo, casi todo para arrancar el programa. Cada llamada repite todo el historial, así que sirve para un pedido con decenas de comandos y no para un registro con millones.

**¿Puede el estado contener una lista?** Todavía no, porque los estados y los comandos tienen que ser `Copy`. Usa un proceso por elemento, como hace `refund` con cada entrada.

**¿Y macOS, Windows o ARM?** Rattle solo demuestra programas para Linux x86-64, así que lo necesitas para escribir un proceso propio. El paquete [`vow-core`](../python/vow_core) también funciona en Mac y en Linux ARM. Allí solo está demostrada la lógica: el compilador normal de Rust construye los programas a partir del mismo código demostrado, y que respondan lo mismo que los demostrados está comprobado con pruebas. Windows no está soportado.

**Una demostración falla y no veo por qué.** Mira primero los valores del mensaje, porque a menudo son un error real. Si son imposibles, a la demostración le falta un hecho sobre el estado. Escríbelo en `Valid`, en la especificación, como hace [`job`](../examples/job) con `job.tries ≤ job.limit`. Entonces `stays` necesita `grind_qf` en lugar de `tt`, y las últimas demostraciones `omega` en lugar de su `tt`. La [guía de Rattle para escribir demostraciones](https://github.com/anthropics/rattle/blob/main/skills/rattle/SKILL.md) es una buena referencia.

## Estructura

| Ruta | Contenido |
|---|---|
| `vow/` | La biblioteca: código, especificaciones, lemas y demostraciones |
| `examples/`, `template/` | Los procesos anteriores y el comienzo del tuyo |
| `python/`, `docs/` | El cliente, el diario y los hosts de ejemplo, y las reglas para el tuyo |
| `tests/` | Historiales aleatorios frente a modelos sencillos, caídas y carreras, y errores introducidos a propósito |
| `tools/` | El instalador, la herramienta de plantillas y una compilación sin Bazel |
| `MODULE.bazel`, `BUILD.bazel` | La misma compilación [con Bazel](#compilar-con-bazel) |

`./check.sh` lo demuestra y lo prueba todo. `./check.sh --full` además introduce errores, y cada uno tiene que ser rechazado.

## Licencia

[Apache-2.0](../LICENSE). Este proyecto no es oficial ni está afiliado a Anthropic.
