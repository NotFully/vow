# vow

**Demuestra un paso. Obtén todas las historias.**

[![check](https://github.com/NotFully/vow/actions/workflows/check.yml/badge.svg)](https://github.com/NotFully/vow/actions/workflows/check.yml)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](../LICENSE)
![status](https://img.shields.io/badge/status-experiment-orange)

[English](../README.md) · [Русский](README.ru.md) · [简体中文](README.zh-CN.md) · **Español** · [Português](README.pt-BR.md) · [Deutsch](README.de.md)

`vow` es una biblioteca para [Rattle](https://github.com/anthropics/rattle), el lenguaje verificado de Anthropic, parecido a Rust. Sirve para procesos que deben cumplir una promesa: pedidos, reembolsos, suscripciones, cupones.

- Las entradas se compran **como máximo una vez**, por mucho que el banco repita su aviso.
- **No se devuelve más dinero** del que entró.
- Después de una cancelación **no se cobra nada**.

Tú demuestras que un solo paso cumple la promesa. La biblioteca demuestra que la cumple cualquier historia de comandos, con repeticiones, retrasos y reinicios, en cualquier orden.

> [!WARNING]
> Esto es un experimento. Rattle es una versión preliminar de investigación, sin mantenimiento ni auditoría. No le confíes dinero real.

**Contenido:** [Por qué](#por-qué) · [Cómo funciona](#cómo-funciona) · [Inicio rápido](#inicio-rápido) · [Tu primer proceso](#tu-primer-proceso) · [Promesas](#promesas) · [Ejemplos](#ejemplos) · [Usarlo desde tu servicio](#usarlo-desde-tu-servicio) · [Qué no está demostrado](#qué-no-está-demostrado) · [Preguntas frecuentes](#preguntas-frecuentes) · [Estructura](#estructura)

## Por qué

El código de pagos rara vez falla cuando todo va bien. Falla cuando el banco envía dos veces el mismo aviso, cuando una cancelación se adelanta a un pago o cuando un servidor se cae justo después de pedir un reembolso. Las pruebas ensayan algunos de esos órdenes, pero siempre hay más órdenes que pruebas.

Con `vow` escribes la regla una sola vez, como una promesa. El compilador la demuestra para cualquier orden de los eventos, o se niega a construir el programa y suele mostrar valores que la rompen.

## Cómo funciona

Un proceso es un **estado**, los **comandos** que llegan y los **efectos** que salen. Una función pura, el **paso**, toma un estado y un comando, y da el siguiente estado y un efecto.

```mermaid
flowchart LR
    C["Historia de comandos"] --> S["Paso (lo escribes tú)"]
    S --> E["Efectos"]
    S -- "siguiente estado" --> S
    P["Demostración de un paso (tú)"] --> V["vow"]
    V --> T["La promesa se cumple en toda historia"]
```

**Una promesa es un presupuesto.** Cada efecto gasta una parte, algunos pueden reponerlo y ningún paso puede dejarlo en números rojos. «Como máximo 3 descuentos» es un presupuesto de 3 que nada repone. «No devolver más de lo pagado» es un presupuesto vacío que solo repone un pago.

Si ningún paso puede agotarlo de más, ninguna historia puede. Ese es el teorema que `vow` demuestra por ti.

## Inicio rápido

Necesitas Linux x86-64 con AVX2, Python 3.9 o posterior, `curl`, `zstd`, unos 5 GB de disco y algunos GB de memoria libre.

```sh
git clone https://github.com/NotFully/vow && cd vow
tools/setup.sh
./check.sh
```

`setup.sh` descarga un compilador precompilado no oficial, ya que Anthropic no publica binarios, y compara su SHA-256 con el que obtuvieron varias personas al compilar por su cuenta el mismo commit. `check.sh` tarda alrededor de un minuto.

## Tu primer proceso

Vamos a crear un cupón que da un descuento solo tantas veces como permite su límite. Parte de la plantilla:

```sh
tools/new.sh promo
```

La versión terminada está en [`examples/coupon`](../examples/coupon), por si quieres comparar.

**1. Escribe el paso** en `src/main.rt`. Es código corriente, parecido a Rust.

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

Esto sustituye los tipos y el paso de la plantilla.

**2. Escribe la promesa** como contrato de una función del mismo archivo. Dice que, para cualquier límite y cualquier historia, los descuentos no suman más que el límite. `main` solo lo prueba una vez.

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

**3. Di lo mismo en la especificación**, en `specs/Lib.antt`. Este es el archivo que revisa una persona. Contiene otra vez el paso, esta vez como matemáticas, y lo que cuenta la promesa. La compilación demuestra que tu código hace exactamente eso.

```antt
-- The same step as `apply`, which the build compares with the code.
abbrev pub step : State → Command → State × Effect
step state types.Command.Use =
    cond (eqb state.left 0) (state, types.Effect.Nothing) (record { left = state.left - 1 }, types.Effect.Discount)

-- What the promise counts.
abbrev pub discounts : Effect → ℕ
discounts = elim [ types.Effect.Discount ↦ 1 | types.Effect.Nothing ↦ 0 ]
```

**4. Nombra el presupuesto y demuestra un paso** en `proofs/Lib.antt`. Aquí el presupuesto es simplemente lo que queda del límite. `grind_qf` es una táctica que recorre los casos por sí sola.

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

Las últimas líneas se lo entregan a `at_most`, uno de los teoremas de la biblioteca, que hace el resto.

Las importaciones del principio de este archivo conservan los nombres de la plantilla, así que cambia dos: `notices` → `discounts`, `decide-returns-clause-once-goal` → `decide-returns-clause-limited-goal`.

Ahora compílalo y ejecútalo:

```sh
tools/build.py examples/promo
bin/promo && echo works
```

**Y luego rómpelo.** Haz que usar el cupón no cueste nada: escribe `left: self.left` en el código y `left = state.left` en la especificación. Ambos siguen coincidiendo, pero la promesa ya no se cumple y la compilación falla:

```text
[FAILED] promo theorem 2.6s
24 | limited state command ok = grind_qf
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
| No sale más de lo que entra | `covered` | El presupuesto empieza vacío y solo lo reponen los ingresos |
| Silencio después de un comando | `silent` | El comando inicia el silencio y ningún comando permitido lo rompe |
| Silencio hasta un comando | `still` | Lo mismo, desde el principio |
| Un reinicio no cambia nada | `resumes` | Nada: se cumple en todo proceso |

Están en [`Promises.antt`](../vow/lemmas/Promises.antt), con comentarios en inglés. El código está en [`lib.rt`](../vow/src/lib.rt): el trait `Process`, `run`, que convierte una historia en efectos, y `recover`, que la convierte en un estado.

## Ejemplos

| Ejemplo | Qué está demostrado |
|---|---|
| [`coupon`](../examples/coupon) | Un código no da más descuentos que su límite. |
| [`order`](../examples/order) | Las entradas se compran como máximo una vez. Los reembolsos nunca superan lo pagado. |
| [`subscription`](../examples/subscription) | Cada periodo se cobra como máximo una vez, y ninguno entre una cancelación y una reanudación. |
| [`refund`](../examples/refund) | Se pide al banco como máximo una vez, por no más del precio, y nunca antes de que acepte el proveedor de la entrada. |

En cada uno, lee `specs/Lib.antt` y las líneas `ensures` de `src/main.rt`. Del resto se encarga la máquina.

## Usarlo desde tu servicio

`order`, `subscription` y `refund` son también programas que leen comandos como texto e imprimen efectos, así que puedes llamarlos desde cualquier lenguaje. Hay un pequeño [cliente de Python](../python/vow_client.py):

```python
from vow_client import Core

refund = Core("refund")
refund.decide("external 5000", ["next", "provider_accepted", "next"])          # ("send_back", 5000)
refund.decide("external 5000", ["next", "provider_accepted", "next", "next"])  # ("check_by_hand",)
```

En la segunda llamada, el anfitrión se cayó después de `send_back` y no sabe si el banco recibió la petición. El núcleo no vuelve a pedírselo al banco: hace que lo revise una persona.

El anfitrión, que es tu servicio, debe respetar un orden: **guardar el comando, preguntar al núcleo, ejecutar el efecto.** Esta es la parte central de [`example_host.py`](../python/example_host.py), que puedes ejecutar:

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

Si se cae en cualquier punto, vuelve a llamarla. El núcleo continúa a partir de los comandos guardados.

## Qué no está demostrado

- **El anfitrión.** El núcleo solo decide. No puede saber si se guardó un comando o se ejecutó un efecto, así que el anfitrión debe detectar los efectos que una caída dejó pendientes.
- **Lo que no prometiste.** Una promesa débil también se demuestra. Lee los contratos y rompe tu código a propósito, como hace [`test_mutants.py`](../tests/test_mutants.py).
- **El texto alrededor del núcleo.** De `host.rt` se demuestra que es seguro en memoria. Que lea e imprima lo correcto solo está comprobado con pruebas.
- **Rattle.** Confías en su front end, en su verificador y en su modelo de x86, que [tienen fallos conocidos](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md), y aquí también en el compilador precompilado y en las demostraciones de la biblioteca estándar que trae registradas.

## Preguntas frecuentes

**¿Puedo usarlo en producción?** No para decidir sobre dinero real. Puedes ejecutarlo junto a tu propio código, comparar ambos y registrar las diferencias.

**¿Tengo que saber escribir demostraciones?** Menos de lo que parece. En los ejemplos, casi cada hecho sobre un paso es una sola llamada a una táctica, y la plantilla ya trae el resto. Lo difícil es elegir bien la promesa y el presupuesto.

**¿Por qué no escribir solo pruebas?** Haz ambas cosas. Las pruebas comprueban las historias que se te ocurrieron. Una demostración las cubre todas, pero solo en lo que prometiste.

**¿Es rápido?** Una llamada desde Python tarda alrededor de medio milisegundo en un portátil, casi todo para arrancar el programa. Cada llamada repite toda la historia, así que sirve para un pedido con decenas de comandos y no para un registro con millones.

**¿Puede el estado contener una lista?** Todavía no, porque los estados y los comandos tienen que ser `Copy`. Usa un proceso por elemento, como hace `refund` con cada entrada.

**¿Y macOS, Windows o ARM?** Aquí no están soportados.

**Una demostración falla y no veo por qué.** Mira primero los valores del mensaje, porque a menudo son un error real. Si son imposibles, a la demostración le falta un hecho: ponlo en `Valid`, que es lo que siempre se cumple en el estado. La [guía de Rattle para escribir demostraciones](https://github.com/anthropics/rattle/blob/main/skills/rattle/SKILL.md) es una buena referencia.

## Estructura

| Ruta | Contenido |
|---|---|
| `vow/` | La biblioteca: código, especificaciones, lemas y demostraciones |
| `examples/`, `template/` | Los procesos anteriores y el comienzo del tuyo |
| `python/` | El cliente y un ejemplo de anfitrión |
| `tests/` | Historias aleatorias frente a modelos sencillos, entradas mal formadas y errores introducidos a propósito |
| `tools/` | El instalador, la herramienta de plantillas y una compilación sin Bazel |

`./check.sh` lo demuestra y lo prueba todo. `./check.sh --full` además introduce errores, y cada uno tiene que ser rechazado.

## Licencia

[Apache-2.0](../LICENSE). Este proyecto no es oficial ni está afiliado a Anthropic.
