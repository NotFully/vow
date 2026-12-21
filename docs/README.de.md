# vow

**Beweise einen Schritt. Das Versprechen gilt für jeden Verlauf.**

[![check](https://github.com/NotFully/vow/actions/workflows/check.yml/badge.svg)](https://github.com/NotFully/vow/actions/workflows/check.yml)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](../LICENSE)
![status](https://img.shields.io/badge/status-experiment-orange)

[English](../README.md) · [Русский](README.ru.md) · [简体中文](README.zh-CN.md) · [Español](README.es.md) · [Português](README.pt-BR.md) · **Deutsch**

`vow` ist eine Bibliothek für [Rattle](https://github.com/anthropics/rattle), die Rust-ähnliche Sprache von Anthropic, deren Compiler Beweise über deinen Code prüft. Sie ist für Prozesse gedacht, in denen etwas nie zweimal, zu oft, zu spät oder ohne Erlaubnis geschehen darf: Buchungen, Freigaben, Aufträge, Zahlungen, die Aktionen eines KI-Agenten.

- Ein Sitzplatz, ein Tisch oder eine Sperre hat **immer nur einen Inhaber**, und eine abgelaufene Reservierung lässt sich nicht bestätigen.
- Eine gefährliche Aktion läuft **nur nach einem Ja**, und einmal für jedes Ja.
- Ein Auftrag wird **höchstens** fünfmal versucht und nie wieder, sobald er erledigt ist.
- Es fließt **nicht mehr Geld** zurück, als bezahlt wurde, egal wie oft die Bank ihre Meldung wiederholt.

Du beweist, dass ein einzelner Schritt das Versprechen hält. Die Bibliothek beweist, dass jeder Verlauf von Befehlen es hält, mit Wiederholungen, Verspätungen und Neustarts, in beliebiger Reihenfolge.

> [!WARNING]
> Das ist ein Experiment. Rattle ist eine Forschungsvorschau, die weder gepflegt noch geprüft wird. Vertraue ihr kein echtes Geld an.

**Inhalt:** [Warum](#warum) · [So funktioniert es](#so-funktioniert-es) · [Schnellstart](#schnellstart) · [Wofür es passt](#wofür-es-passt) · [Dein erster Prozess](#dein-erster-prozess) · [Versprechen](#versprechen) · [Beispiele](#beispiele) · [Aus deinem Dienst nutzen](#aus-deinem-dienst-nutzen) · [Was nicht bewiesen ist](#was-nicht-bewiesen-ist) · [Häufige Fragen](#häufige-fragen) · [Aufbau](#aufbau)

## Warum

Solcher Code geht selten kaputt, wenn alles nach Plan läuft. Er geht kaputt, wenn eine Meldung zweimal kommt, wenn eine Stornierung die Zahlung überholt, wenn zwei Kunden denselben Platz wollen oder wenn ein Server mittendrin abstürzt. Tests probieren einige dieser Reihenfolgen aus. Es gibt aber immer mehr Reihenfolgen als Tests.

Mit `vow` schreibst du die Regel einmal auf, als Versprechen. Der Compiler beweist sie dann für jede mögliche Reihenfolge der Ereignisse, oder er weigert sich, das Programm zu bauen, und zeigt oft Werte, die sie brechen.

## So funktioniert es

Ein Prozess besteht aus einem **Zustand**, den eingehenden **Befehlen** und den ausgehenden **Aktionen**. Eine reine Funktion, der **Schritt**, nimmt einen Zustand und einen Befehl und liefert den nächsten Zustand und eine Aktion.

```text
Verlauf der Befehle             →  dein Schritt  →  Aktionen
dein Beweis über einen Schritt  →  vow           →  das Versprechen gilt für jeden Verlauf
```

**Ein Versprechen ist ein Budget.** Jede Aktion verbraucht etwas davon, ein Befehl kann es auffüllen, und kein Schritt darf es überziehen. „Höchstens 3 Rabatte“ ist ein Budget von 3, das nichts auffüllt. „Nie mehr erstatten, als bezahlt wurde“ ist ein leeres Budget, das nur Zahlungen auffüllen.

Kann kein einzelner Schritt das Budget überziehen, dann kann es auch kein Verlauf. Diesen Satz beweist `vow` für dich.

## Schnellstart

Du brauchst x86-64-Linux mit AVX2, Python 3.9 oder neuer, `curl`, `zstd`, etwa 5 GB Speicherplatz und einige GB freien Arbeitsspeicher.

```sh
git clone https://github.com/NotFully/vow && cd vow
tools/setup.sh
./check.sh
```

Anthropic veröffentlicht keine Binärdateien. Deshalb lädt `setup.sh` den Compiler von [rattleup](https://github.com/mikamika06/rattleup), einem inoffiziellen Build. Es prüft den SHA-256, den [mehrere Leute](https://github.com/anthropics/rattle/issues/13) gemeldet haben, nachdem sie denselben Commit selbst gebaut hatten. `check.sh` dauert ein paar Minuten.

## Wofür es passt

Such nach einem Satz mit „nie“ oder „höchstens“ über eine einzelne Sache mit eigenem Lebenslauf.

| Dein Fall | Beginne mit |
|---|---|
| Ein Sitzplatz, ein Tisch, ein Hotelzimmer für eine Nacht, ein Arzttermin, ein Benutzername, eine Dateisperre | [`booking`](../examples/booking) |
| Ware im Lager, Tickets ohne Platznummer, Verbindungen, Lizenzen | [`stock`](../examples/stock) |
| Ein Deployment, eine Auszahlung oder eine Löschung mit Freigabe, ein Zugriff, der sich entziehen lässt | [`approval`](../examples/approval) |
| Eine Aufgabe in einer Warteschlange, ein Webhook, eine E-Mail, alles mit Wiederholungen | [`job`](../examples/job) |
| Was ein KI-Agent oder ein Skript ausgeben und tun darf | [`agent`](../examples/agent) |
| Eine Grenze für die Nutzung: Gutscheine, Anmeldecodes, Einladungen, Probezeiten | [`coupon`](../examples/coupon) |
| Etwas Regelmäßiges, das man beenden kann: Abbuchungen, Newsletter, Erinnerungen | [`subscription`](../examples/subscription) |
| Geld, das hereinkommt und zurückgeht | [`order`](../examples/order), [`refund`](../examples/refund) |

Es passt nicht für alles:

- **„Irgendwann passiert es.“** Bewiesen wird, dass eine E-Mail nicht zweimal gesendet wird, nicht, dass sie ankommt.
- **Regeln über vieles zugleich.** Der Zustand kann noch keine Liste enthalten. Es gibt also einen Prozess pro Platz und keinen für „höchstens der halbe Saal“.
- **Berechnungen, Berichte und Suche.** Dort gibt es weder Befehle noch Versprechen.

## Dein erster Prozess

Wir bauen einen Gutschein, der nur so oft Rabatt gibt, wie sein Limit erlaubt. Beginne mit der Vorlage:

```sh
tools/new.sh promo
```

Sie hat vier Dateien. In jeder behältst du den Anfang und ersetzt das Ende. Die ungewohnten Zeichen kopierst du am besten von hier. Die fertige Fassung liegt in [`examples/coupon`](../examples/coupon).

**1. Schreib den Schritt.** Ersetze in `src/main.rt` alles unterhalb von `use vow::Process;` durch diesen Block und den darauf folgenden.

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

**2. Schreib die Versprechen** als Vertrag einer Funktion. `is` besagt, dass das Programm der Spezifikation folgt und im richtigen Zustand beginnt. `limited` besagt: Für jedes Limit und jeden Verlauf ergeben die Rabatte zusammen nicht mehr als das Limit. `main` startet es als Programm, mit den Wörtern aus Schritt 5.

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

**3. Sag, was richtig ist.** Ersetze in `specs/Lib.antt` alles unterhalb von `Valid _ = ⊤`. Hier stehen Anfang und Schritt noch einmal, diesmal als Mathematik, und das, was das Versprechen zählt.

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

**4. Benenne das Budget und beweise einen Schritt.** Ersetze in `proofs/Lib.antt` alles unterhalb von `stays _ _ _ = tt`. Hier ist das Budget einfach der Rest des Limits.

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

Die Importe am Anfang dieser Datei haben noch die Namen der Vorlage. Ändere zwei davon: `notices` → `discounts`, `decide-returns-clause-once-goal` → `decide-returns-clause-limited-goal`.

**5. Gib ihm Wörter**, damit jede Sprache es nutzen kann. Ersetze in `src/host.rt` alles unterhalb der Zeile, die mit `use crate::` beginnt. Das übrige Lesen und Ausgeben erledigt die Bibliothek.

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

| Du hast geschrieben | Es bedeutet |
|---|---|
| `ensures` | Was immer gilt, wenn die Funktion zurückkehrt |
| `#[total]` | Die Funktion endet immer und gerät nie in Panik |
| `ghost` | Nur für Beweise, es landet nicht im Programm |
| `Affords step Valid left discounts (λ _. 0)` | Kein Schritt verbraucht mehr `discounts`, als in `left` übrig ist, und kein Befehl füllt etwas auf |
| `grind_qf`, `omega`, `tt` | „Finde den Beweis selbst“: durch Fallunterscheidung, durch Rechnen oder weil nichts zu zeigen ist |
| `known.run.ensures.value` | Was der Vertrag von `vow::run` über diesen Aufruf zusagt |
| `at_most` | Der Satz der Bibliothek, der von einem Schritt zu jedem Verlauf führt |

Jetzt bauen und nach drei Einlösungen eines Gutscheins mit Limit 2 fragen:

```sh
tools/build.py examples/promo
printf 'coupon 2\nuse\nuse\nuse\n\n' | bin/promo   # discount, discount, used_up
```

**Dann mach es kaputt.** Lass eine Einlösung nichts kosten: Schreib `left: self.left` in den Code und `left = state.left` in die Spezifikation. Beide stimmen noch überein, aber das Versprechen gilt nicht mehr, und der Build schlägt fehl. Gekürzt:

```text
[FAILED] promo theorem 4.2s
23 | limited state command ok = grind_qf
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
| Nicht mehr hinaus als herein | `covered` | Aktionen verbrauchen nur, was Befehle eingebracht haben |
| Höchstens *N*, plus was Befehle erlauben | `kept` | Dasselbe, aber am Anfang ist schon etwas da |
| Dasselbe in jedem Teil des Verlaufs | `within` | Dasselbe, und eine Grenze für den möglichen Rest |
| Stille nach einem Befehl | `silent` | Der Befehl beginnt die Stille, und kein erlaubter Befehl bricht sie |
| Stille bis zu einem Befehl | `until` | Dasselbe, von Anfang an |
| Stille nach einer Antwort, etwa „es gehört dir“ | `since` | Die Antwort beginnt die Stille, und kein erlaubter Befehl bricht sie |
| Die beiden, bis zum Ende des Verlaufs | `for_good`, `onward` | Dasselbe |
| Spätere Befehle ändern frühere Antworten nie | `earlier` | Nichts: Das gilt für jeden Prozess |
| Ein Neustart ändert nichts | `resumes` | Nichts: Das gilt für jeden Prozess |

Sie stehen mit englischen Kommentaren in [`Promises.antt`](../vow/lemmas/Promises.antt). Der Code steht in [`lib.rt`](../vow/src/lib.rt): der Trait `Process`, `run`, das aus einem Verlauf Aktionen macht, und `recover`, das daraus einen Zustand macht.

## Beispiele

| Beispiel | Was bewiesen ist |
|---|---|
| [`coupon`](../examples/coupon) | Ein Code gibt nicht öfter Rabatt, als sein Limit erlaubt. |
| [`booking`](../examples/booking) | Immer nur ein Kunde hält es, bis zu der Frist, die ihm genannt wurde. Eine abgelaufene Reservierung lässt sich nicht bestätigen. Gebucht wird einmal, und einmal mehr nach jeder Freigabe. |
| [`stock`](../examples/stock) | In jedem Teil des Verlaufs wird nicht mehr ausgegeben, als da ist, plus was zurückkommt. |
| [`approval`](../examples/approval) | Sie läuft nur nach einem Ja, und einmal für jedes. Zwei Klicks auf „Freigeben“ erlauben sie einmal, und nach einem Widerruf läuft nichts. |
| [`job`](../examples/job) | Immer nur ein Worker hat ihn. Er startet höchstens so oft, wie sein Limit erlaubt, und nie wieder, sobald er erledigt ist. |
| [`agent`](../examples/agent) | Er gibt nie mehr aus als sein Budget. Jede gefährliche Aktion braucht jedes Mal ihr eigenes Ja. Nach einem Stopp tut er nichts. |
| [`order`](../examples/order) | Tickets werden höchstens einmal gekauft, und jede Erstattung wird höchstens einmal gesendet. Erstattungen übersteigen weder den Preis noch das, was die Bank als bezahlt gemeldet hat, und vor einer Zahlung in richtiger Höhe wird nichts gekauft oder erstattet. Eine Stornierung davor ist endgültig. |
| [`subscription`](../examples/subscription) | Jeder Zeitraum wird höchstens einmal abgebucht, und keiner zwischen einer Kündigung und der nächsten Fortsetzung. |
| [`refund`](../examples/refund) | Die Bank wird pro Versuch höchstens einmal beauftragt, und ein neuer Versuch braucht die Bestätigung eines Menschen, dass der letzte kein Geld gesendet hat. Nie wird sie beauftragt, bevor der Ticketanbieter zustimmt. |

Um ein Beispiel zu prüfen, lies zuerst die `ensures`-Zeilen in `src/main.rt` und dann `specs/Lib.antt`: was die Versprechen zählen, und den Schritt. Dass der Code dasselbe tut, prüft die Maschine.

## Aus deinem Dienst nutzen

Jeder Prozess ist auch ein Programm, das Befehle als Text liest und Aktionen ausgibt. Du kannst ihn also aus jeder Sprache aufrufen. Es gibt einen kleinen [Python-Client](../python/vow_client.py):

```python
from vow_client import Core

refund = Core("refund")
refund.decide("external 5000", ["next", "provider_accepted", "next"])          # ("send_back", 1, 5000)
refund.decide("external 5000", ["next", "provider_accepted", "next", "next"])  # ("check_by_hand", 1)
```

Beim zweiten Aufruf ist der Host, also dein Dienst, nach `send_back` abgestürzt und weiß nicht, ob der Auftrag bei der Bank ankam. Der Kern beauftragt die Bank nicht noch einmal, sondern lässt einen Menschen nachsehen.

**Der Kern ist nur so gut wie der Host um ihn herum.** Vier Regeln sorgen dafür, dass die Versprechen auch außerhalb gelten:

1. **Speichere den Befehl und hole seine Entscheidung in einer Transaktion, unter einer Sperre.** Sonst lesen zwei Worker denselben Verlauf, und beide senden das Geld.
2. **Führe nur die Aktion deines eigenen Befehls aus.** Die anderen gehören denen, die sie gespeichert haben.
3. **Benenne die Quelle jedes eingehenden Befehls**, etwa die ID eines Webhooks, und speichere ihn nur einmal. Dass er schon einmal kam, heißt nicht, dass seine Aktion ausgeführt wurde.
4. **Plane einen Absturz oder eine Zeitüberschreitung zwischen Entscheiden und Ausführen ein.** Nimmt die Gegenseite einen Idempotenzschlüssel an, führe die Aktion mit demselben Schlüssel noch einmal aus, vor allem Neueren und bevor der Schlüssel abläuft. Wenn nicht, wiederhole sie nie und lass einen Menschen nachsehen.

[`vow_journal.py`](../python/vow_journal.py) erledigt die ersten drei mit SQLite. Das ist ein vollständiger Host für Erstattungen aus [`example_host.py`](../python/example_host.py), das beide Antworten auf die vierte Regel zeigt:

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

[`test_hosts.py`](../tests/test_hosts.py) lässt diese Hosts an jeder Stelle abstürzen, lässt zwei Worker gegeneinander laufen und Bank und Shop scheitern. Frühere Fassungen dieser README hatten keine Sperre und sendeten das Geld zweimal. Wer bestätigt, dass kein Geld gesendet wurde, muss sicher sein: Ein langsamer Auftrag an die Bank kann noch laufen.

## Was nicht bewiesen ist

- **Dass etwas Gutes geschieht.** Die Versprechen sagen, was nie geschieht. Ein Programm, das alles ablehnt, würde sie halten. Nur `is` schließt das aus, und es ist so gut wie der Schritt in der Spezifikation. Lies also auch den.
- **Der Host.** Der Kern entscheidet nur. Die Beispiel-Hosts sind getestet, nicht bewiesen.
- **Was du nicht versprochen hast.** Mach deinen Code absichtlich kaputt, wie [`test_mutants.py`](../tests/test_mutants.py) es tut, und sieh nach, ob ein Versprechen es bemerkt.
- **Der Text um den Kern herum.** Für `host.rt` ist Speichersicherheit bewiesen. Dass es das Richtige liest und ausgibt, ist nur getestet.
- **Rattle.** Du vertraust seinem Frontend, seinem Beweisprüfer und seinem x86-Modell, die [bekannte Lücken haben](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md), und hier auch dem vorkompilierten Compiler und den darin mitgelieferten Beweisen der Standardbibliothek.

Die Beispiele sind mit Absicht klein. Eine in Teilen bezahlte Bestellung geht an einen Menschen. Ein Zeitraum, der nach einem späteren eintrifft, wird aufgegeben. Eine verspätete Fortsetzung setzt das Abo fort, wenn ihre Quelle noch nicht bekannt ist. Uhrzeiten sind die, die der Host nennt, und ein Worker, auf den der Host nicht mehr wartet, arbeitet vielleicht noch, wenn der nächste beginnt.

## Häufige Fragen

**Kann ich das produktiv einsetzen?** Nicht, um über echtes Geld zu entscheiden. Du kannst es neben deinem eigenen Code laufen lassen, beide vergleichen und Abweichungen protokollieren.

**Ist das eine neue Idee?** Nein. Es ist eine induktive Invariante über einem Zustandsautomaten. So etwas beweist man seit Langem in TLA+, Dafny, Coq und Lean, und die Form eines Prozesses ähnelt dem [Decider](https://equinox-project.github.io/equinox-js/docs/core-concepts/decider) aus dem Event Sourcing. In Rattle beweist [pest](https://github.com/elecnix/pest) „nur einmal gefragt“ für sein eigenes Journal, und [rattle-ledger](https://github.com/asdat/rattle-ledger) prüft Erstattungen mit Z3. `vow` verpackt die Technik so, dass du einen Schritt beweist und ein Programm bekommst.

**Warum steht der Schritt zweimal da?** Einmal zum Ausführen und einmal zum Lesen. Der Build beweist, dass beide übereinstimmen, und fängt so Flüchtigkeitsfehler ab. Einen Fehler, der in beiden steckt, findet er nicht. Dafür sind die Versprechen da.

**Muss ich Beweise schreiben können?** Weniger, als man befürchtet. In den Beispielen ist fast jede Aussage über einen Schritt ein einziger Taktikaufruf. Schwierig ist, das richtige Versprechen und Budget zu wählen.

**Warum nicht einfach Tests?** Mach beides. Auch Zufallstests prüfen nur einige Verläufe. Ein Beweis deckt alle ab, aber nur für das, was du versprochen hast.

**Wie rufe ich meinen eigenen Prozess aus Python auf?** Bau ihn und schreib `Core("promo").decide("coupon 2", ["use"])`. Die Wörter sind die aus seinem `src/host.rt`.

**Ist das schnell?** Ein Aufruf aus Python dauert etwa eine Millisekunde, fast nur für den Programmstart. Jeder Aufruf spielt den ganzen Verlauf erneut ab. Das passt also zu einer Bestellung mit Dutzenden Befehlen, nicht zu einem Protokoll mit Millionen.

**Kann der Zustand eine Liste enthalten?** Noch nicht, denn Zustände und Befehle müssen `Copy` sein. Nimm stattdessen einen Prozess pro Element, wie `refund` pro Ticket.

**Was ist mit macOS, Windows oder ARM?** Das wird hier nicht unterstützt.

**Ein Beweis schlägt fehl, und ich sehe nicht, warum.** Schau zuerst auf die Werte in der Meldung, denn oft sind sie ein echter Fehler. Sind sie unmöglich, fehlt dem Beweis eine Tatsache. Setz sie an die Stelle von `Valid`, wie `Costs` im [Beweis von `refund`](../examples/refund/proofs/Lib.antt). Rattles eigene [Anleitung zum Beweisen](https://github.com/anthropics/rattle/blob/main/skills/rattle/SKILL.md) ist ein gutes Nachschlagewerk.

## Aufbau

| Pfad | Inhalt |
|---|---|
| `vow/` | Die Bibliothek: Code, Spezifikationen, Lemmata und Beweise |
| `examples/`, `template/` | Die Prozesse von oben und der Anfang für deinen |
| `python/` | Der Client, das Journal und die Beispiel-Hosts |
| `tests/` | Zufällige Verläufe gegen einfache Modelle, Abstürze und Wettläufe, eingebaute Fehler |
| `tools/` | Das Installationsskript, das Vorlagenwerkzeug und ein Build ohne Bazel |

`./check.sh` beweist und testet alles. `./check.sh --full` baut zusätzlich Fehler ein, von denen jeder abgelehnt werden muss.

## Lizenz

[Apache-2.0](../LICENSE). Dieses Projekt ist inoffiziell und steht in keiner Verbindung zu Anthropic.
