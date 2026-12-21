# vow

**Beweise einen Schritt. Du bekommst jeden Verlauf.**

[![check](https://github.com/NotFully/vow/actions/workflows/check.yml/badge.svg)](https://github.com/NotFully/vow/actions/workflows/check.yml)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](../LICENSE)
![status](https://img.shields.io/badge/status-experiment-orange)

[English](../README.md) · [Русский](README.ru.md) · [简体中文](README.zh-CN.md) · [Español](README.es.md) · [Português](README.pt-BR.md) · **Deutsch**

`vow` ist eine Bibliothek für [Rattle](https://github.com/anthropics/rattle), die verifizierte, Rust-ähnliche Sprache von Anthropic. Sie ist für Prozesse gedacht, die ein Versprechen halten müssen: Bestellungen, Erstattungen, Abos, Gutscheine.

- Die Tickets werden **höchstens einmal** gekauft, egal wie oft die Bank ihre Meldung wiederholt.
- Es fließt **nicht mehr Geld** zurück, als hereinkam.
- Nach einer Kündigung wird **nichts** mehr abgebucht.

Du beweist, dass ein einzelner Schritt das Versprechen hält. Die Bibliothek beweist, dass jeder Verlauf von Befehlen es hält, mit Wiederholungen, Verspätungen und Neustarts, in beliebiger Reihenfolge.

> [!WARNING]
> Das ist ein Experiment. Rattle ist eine Forschungsvorschau, die weder gepflegt noch geprüft wird. Vertraue ihr kein echtes Geld an.

**Inhalt:** [Warum](#warum) · [So funktioniert es](#so-funktioniert-es) · [Schnellstart](#schnellstart) · [Dein erster Prozess](#dein-erster-prozess) · [Versprechen](#versprechen) · [Beispiele](#beispiele) · [Aus deinem Dienst nutzen](#aus-deinem-dienst-nutzen) · [Was nicht bewiesen ist](#was-nicht-bewiesen-ist) · [Häufige Fragen](#häufige-fragen) · [Aufbau](#aufbau)

## Warum

Zahlungscode geht selten kaputt, wenn alles nach Plan läuft. Er geht kaputt, wenn die Bank dieselbe Meldung zweimal schickt, wenn eine Stornierung die Zahlung überholt oder wenn ein Server direkt nach einer Erstattungsanfrage abstürzt. Tests probieren einige dieser Reihenfolgen aus. Es gibt aber immer mehr Reihenfolgen als Tests.

Mit `vow` schreibst du die Regel einmal auf, als Versprechen. Der Compiler beweist sie dann für jede mögliche Reihenfolge der Ereignisse, oder er weigert sich, das Programm zu bauen, und zeigt meist Werte, die sie brechen.

## So funktioniert es

Ein Prozess besteht aus einem **Zustand**, den eingehenden **Befehlen** und den ausgehenden **Aktionen**. Eine reine Funktion, der **Schritt**, nimmt einen Zustand und einen Befehl und liefert den nächsten Zustand und eine Aktion.

```mermaid
flowchart LR
    C["Verlauf der Befehle"] --> S["Schritt (schreibst du)"]
    S --> E["Aktionen"]
    S -- "nächster Zustand" --> S
    P["Beweis über einen Schritt (du)"] --> V["vow"]
    V --> T["Das Versprechen gilt für jeden Verlauf"]
```

**Ein Versprechen ist ein Budget.** Jede Aktion verbraucht etwas davon, manche füllen es wieder auf, und kein Schritt darf es überziehen. „Höchstens 3 Rabatte“ ist ein Budget von 3, das nichts auffüllt. „Nie mehr erstatten, als bezahlt wurde“ ist ein leeres Budget, das nur eine Zahlung auffüllt.

Kann kein einzelner Schritt das Budget überziehen, dann kann es auch kein Verlauf. Diesen Satz beweist `vow` für dich.

## Schnellstart

Du brauchst x86-64-Linux mit AVX2, Python 3.9 oder neuer, `curl`, `zstd`, etwa 5 GB Speicherplatz und einige GB freien Arbeitsspeicher.

```sh
git clone https://github.com/NotFully/vow && cd vow
tools/setup.sh
./check.sh
```

`setup.sh` lädt einen inoffiziellen, vorkompilierten Compiler herunter, da Anthropic keine Binärdateien veröffentlicht. Es vergleicht dessen SHA-256 mit dem Wert, den mehrere unabhängige Builds desselben Commits ergeben haben. `check.sh` dauert etwa eine Minute.

## Dein erster Prozess

Wir bauen einen Gutschein, der nur so oft Rabatt gibt, wie sein Limit erlaubt. Beginne mit der Vorlage:

```sh
tools/new.sh promo
```

Die fertige Fassung liegt zum Vergleichen in [`examples/coupon`](../examples/coupon).

**1. Schreib den Schritt** in `src/main.rt`. Das ist gewöhnlicher, Rust-ähnlicher Code.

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

Das ersetzt die Typen und den Schritt der Vorlage.

**2. Schreib das Versprechen** als Vertrag einer Funktion in derselben Datei. Er besagt: Für jedes Limit und jeden Verlauf ergeben die Rabatte zusammen nicht mehr als das Limit. `main` probiert es nur einmal aus.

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

**3. Sag dasselbe in der Spezifikation**, in `specs/Lib.antt`. Diese Datei prüft ein Mensch. Sie enthält den Schritt noch einmal, diesmal als Mathematik, und das, was das Versprechen zählt. Der Build beweist, dass dein Code genau das tut.

```antt
-- The same step as `apply`, which the build compares with the code.
abbrev pub step : State → Command → State × Effect
step state types.Command.Use =
    cond (eqb state.left 0) (state, types.Effect.Nothing) (record { left = state.left - 1 }, types.Effect.Discount)

-- What the promise counts.
abbrev pub discounts : Effect → ℕ
discounts = elim [ types.Effect.Discount ↦ 1 | types.Effect.Nothing ↦ 0 ]
```

**4. Benenne das Budget und beweise einen Schritt** in `proofs/Lib.antt`. Hier ist das Budget einfach der Rest des Limits. `grind_qf` ist eine Taktik, die die Fälle selbst durchgeht.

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

Die letzten Zeilen übergeben das an `at_most`, einen der Sätze der Bibliothek, der den Rest erledigt.

Die Importe am Anfang dieser Datei haben noch die Namen der Vorlage. Ändere zwei davon: `notices` → `discounts`, `decide-returns-clause-once-goal` → `decide-returns-clause-limited-goal`.

Jetzt bauen und starten:

```sh
tools/build.py examples/promo
bin/promo && echo works
```

**Dann mach es kaputt.** Lass eine Einlösung nichts kosten: Schreib `left: self.left` in den Code und `left = state.left` in die Spezifikation. Beide stimmen noch überein, aber das Versprechen gilt nicht mehr, und der Build schlägt fehl:

```text
[FAILED] promo theorem 2.6s
24 | limited state command ok = grind_qf
      The hypotheses hold, and the goal fails, where it asks for
      `left (step state command).0 + discounts (step state command).1 ≤ left state + 0`,
      at `left (step state command).0` = `1`, `discounts (step state command).1` = `1`,
         `command` = `Use`, `state.left` = `1`, ...
```

Den Fall hat er selbst gefunden: Eine Einlösung ist übrig, ein Rabatt wird gegeben, und es ist immer noch eine übrig.

## Versprechen

| Versprechen | Satz | Was du über einen Schritt beweist |
|---|---|---|
| Höchstens *N*-mal | `at_most` | Jede Aktion passt in den Rest von *N* |
| Nicht mehr hinaus als herein | `covered` | Das Budget ist anfangs leer, und nur Einnahmen füllen es auf |
| Stille nach einem Befehl | `silent` | Der Befehl beginnt die Stille, und kein erlaubter Befehl bricht sie |
| Stille bis zu einem Befehl | `still` | Dasselbe, von Anfang an |
| Ein Neustart ändert nichts | `resumes` | Nichts: Das gilt für jeden Prozess |

Sie stehen mit englischen Kommentaren in [`Promises.antt`](../vow/lemmas/Promises.antt). Der Code steht in [`lib.rt`](../vow/src/lib.rt): der Trait `Process`, `run`, das aus einem Verlauf Aktionen macht, und `recover`, das daraus einen Zustand macht.

## Beispiele

| Beispiel | Was bewiesen ist |
|---|---|
| [`coupon`](../examples/coupon) | Ein Code gibt nicht mehr Rabatte, als sein Limit erlaubt. |
| [`order`](../examples/order) | Tickets werden höchstens einmal gekauft. Erstattungen übersteigen nie das Bezahlte. |
| [`subscription`](../examples/subscription) | Jeder Zeitraum wird höchstens einmal abgebucht, und keiner zwischen Kündigung und Fortsetzung. |
| [`refund`](../examples/refund) | Die Bank wird höchstens einmal beauftragt, höchstens über den Preis, und nie, bevor der Ticketanbieter zustimmt. |

Lies jeweils `specs/Lib.antt` und die `ensures`-Zeilen in `src/main.rt`. Den Rest prüft die Maschine.

## Aus deinem Dienst nutzen

`order`, `subscription` und `refund` sind auch Programme, die Befehle als Text lesen und Aktionen ausgeben. Du kannst sie also aus jeder Sprache aufrufen. Es gibt einen kleinen [Python-Client](../python/vow_client.py):

```python
from vow_client import Core

refund = Core("refund")
refund.decide("external 5000", ["next", "provider_accepted", "next"])          # ("send_back", 5000)
refund.decide("external 5000", ["next", "provider_accepted", "next", "next"])  # ("check_by_hand",)
```

Beim zweiten Aufruf ist der Host nach `send_back` abgestürzt und weiß nicht, ob der Auftrag bei der Bank ankam. Der Kern beauftragt die Bank nicht noch einmal, sondern lässt einen Menschen nachsehen.

Der Host, also dein Dienst, muss eine Reihenfolge einhalten: **Befehl speichern, Kern fragen, Aktion ausführen.** Das ist der Kern von [`example_host.py`](../python/example_host.py), das du direkt starten kannst:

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

Stürzt das irgendwo ab, ruf es einfach noch einmal auf. Der Kern macht anhand der gespeicherten Befehle weiter.

## Was nicht bewiesen ist

- **Der Host.** Der Kern entscheidet nur. Er kann nicht wissen, ob ein Befehl gespeichert oder eine Aktion ausgeführt wurde. Aktionen, die nach einem Absturz offen sind, muss also der Host bemerken.
- **Was du nicht versprochen hast.** Auch ein schwaches Versprechen lässt sich beweisen. Lies die Verträge und mach deinen Code absichtlich kaputt, wie [`test_mutants.py`](../tests/test_mutants.py) es tut.
- **Der Text um den Kern herum.** Für `host.rt` ist Speichersicherheit bewiesen. Dass es das Richtige liest und ausgibt, ist nur getestet.
- **Rattle.** Du vertraust seinem Frontend, seinem Beweisprüfer und seinem x86-Modell, die [bekannte Lücken haben](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md), und hier auch dem vorkompilierten Compiler und den darin mitgelieferten Beweisen der Standardbibliothek.

## Häufige Fragen

**Kann ich das produktiv einsetzen?** Nicht, um über echtes Geld zu entscheiden. Du kannst es neben deinem eigenen Code laufen lassen, beide vergleichen und Abweichungen protokollieren.

**Muss ich Beweise schreiben können?** Weniger, als man befürchtet. In den Beispielen ist fast jede Aussage über einen Schritt ein einziger Taktikaufruf, und der Rest steht schon in der Vorlage. Schwierig ist, das richtige Versprechen und Budget zu wählen.

**Warum nicht einfach Tests?** Mach beides. Tests prüfen die Verläufe, an die du gedacht hast. Ein Beweis deckt alle ab, aber nur für das, was du versprochen hast.

**Ist das schnell?** Ein Aufruf aus Python dauert auf einem Laptop etwa eine halbe Millisekunde, fast nur für den Programmstart. Jeder Aufruf spielt den ganzen Verlauf erneut ab. Das passt also zu einer Bestellung mit Dutzenden Befehlen, nicht zu einem Protokoll mit Millionen.

**Kann der Zustand eine Liste enthalten?** Noch nicht, denn Zustände und Befehle müssen `Copy` sein. Nimm stattdessen einen Prozess pro Element, wie `refund` pro Ticket.

**Was ist mit macOS, Windows oder ARM?** Das wird hier nicht unterstützt.

**Ein Beweis schlägt fehl, und ich sehe nicht, warum.** Schau zuerst auf die Werte in der Meldung, denn oft sind sie ein echter Fehler. Sind sie unmöglich, fehlt dem Beweis eine Tatsache: Schreib sie in `Valid`, also in das, was für den Zustand immer gilt. Rattles eigene [Anleitung zum Beweisen](https://github.com/anthropics/rattle/blob/main/skills/rattle/SKILL.md) ist ein gutes Nachschlagewerk.

## Aufbau

| Pfad | Inhalt |
|---|---|
| `vow/` | Die Bibliothek: Code, Spezifikationen, Lemmata und Beweise |
| `examples/`, `template/` | Die Prozesse von oben und der Anfang für deinen |
| `python/` | Der Client und ein Beispiel für einen Host |
| `tests/` | Zufällige Verläufe gegen einfache Modelle, fehlerhafte Eingaben und eingebaute Fehler |
| `tools/` | Das Installationsskript, das Vorlagenwerkzeug und ein Build ohne Bazel |

`./check.sh` beweist und testet alles. `./check.sh --full` baut zusätzlich Fehler ein, von denen jeder abgelehnt werden muss.

## Lizenz

[Apache-2.0](../LICENSE). Dieses Projekt ist inoffiziell und steht in keiner Verbindung zu Anthropic.
