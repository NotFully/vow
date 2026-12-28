# vow

**Beweise einen Schritt. Das Versprechen gilt für jeden Verlauf.**

[![check](https://github.com/NotFully/vow/actions/workflows/check.yml/badge.svg)](https://github.com/NotFully/vow/actions/workflows/check.yml)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](../LICENSE)
![status](https://img.shields.io/badge/status-experiment-orange)

[English](../README.md) · [Русский](README.ru.md) · [简体中文](README.zh-CN.md) · [Español](README.es.md) · [Português](README.pt-BR.md) · **Deutsch**

- **Du schreibst Rattle?** Nimm `vow`, die Bibliothek: Der Compiler beweist, dass dein Prozess seine Versprechen hält.
- **Du schreibst Python?** Nimm [`vow-check`](CHECK.md), `pip install vow-check`: Es lässt deinen Code abstürzen, wiederholt Nachrichten, provoziert Wettrennen und findet so, wo er bricht. Rattle brauchst du dafür nicht.

`vow` ist eine Bibliothek für [Rattle](https://github.com/anthropics/rattle), die Rust-ähnliche Sprache von Anthropic, deren Compiler Beweise über deinen Code prüft. Sie ist für Prozesse gedacht, in denen etwas nie zweimal, zu oft, zu spät oder ohne Erlaubnis geschehen darf: Buchungen, Freigaben, Aufträge, Zahlungen, die Aktionen eines KI-Agenten.

- Ein Sitzplatz, ein Tisch oder ein Benutzername hat **immer nur einen Inhaber**. Wem gesagt wurde „bis acht Uhr gehört es dir“, der kann es bis acht Uhr bestätigen.
- Eine gefährliche Aktion läuft **nur nach einem Ja** auf genau diese Frage, und einmal.
- Ein Auftrag wird **so oft versucht, wie du erlaubst**, und nie wieder, sobald ein Worker sagt, dass er erledigt ist.
- Es fließt **nicht mehr Geld** zurück, als bezahlt wurde, egal wie oft die Bank ihre Meldung wiederholt.

Du beweist, dass ein einzelner Schritt das Versprechen hält. Die Bibliothek beweist, dass jeder Verlauf von Befehlen es hält, mit Wiederholungen, Verspätungen und Neustarts, in beliebiger Reihenfolge.

> [!WARNING]
> Das ist ein Experiment. Rattle ist eine Forschungsvorschau, die weder gepflegt noch geprüft wird. Vertraue ihr kein echtes Geld an.

**Inhalt:** [Warum](#warum) · [So funktioniert es](#so-funktioniert-es) · [Schnellstart](#schnellstart) · [Eigenen Code prüfen](#eigenen-code-prüfen) · [Wofür es passt](#wofür-es-passt) · [Dein erster Prozess](#dein-erster-prozess) · [Versprechen](#versprechen) · [Beispiele](#beispiele) · [Aus deinem Dienst nutzen](#aus-deinem-dienst-nutzen) · [Mit Bazel bauen](#mit-bazel-bauen) · [Was nicht bewiesen ist](#was-nicht-bewiesen-ist) · [Häufige Fragen](#häufige-fragen) · [Aufbau](#aufbau)

## Warum

Solcher Code geht selten kaputt, wenn alles nach Plan läuft. Er geht kaputt, wenn eine Meldung zweimal kommt, wenn eine Stornierung die Zahlung überholt, wenn zwei Kunden denselben Platz wollen oder wenn ein Server mittendrin abstürzt. Tests probieren einige dieser Reihenfolgen aus. Es gibt aber immer mehr Reihenfolgen als Tests.

Mit `vow` schreibst du die Regel einmal auf, als Versprechen. Der Compiler beweist sie dann für jede mögliche Reihenfolge der Ereignisse, oder er weigert sich, das Programm zu bauen, und zeigt oft Werte, die sie brechen.

## So funktioniert es

Ein Prozess besteht aus einem **Zustand**, den eingehenden **Befehlen** und den ausgehenden **Aktionen** (`Effect`). Eine reine Funktion, der **Schritt**, nimmt einen Zustand und einen Befehl und liefert den nächsten Zustand und eine Aktion.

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

## Eigenen Code prüfen

Übersteht dein Code einen Absturz, eine doppelte Nachricht und ein Wettrennen? `vow-check` ist ein Python-Paket, das es herausfindet, und du schreibst dafür keine Regeln. Es lässt **deinen** Code in mehreren Workern laufen, hält sie an jeder Zeile und vor Datenbankabfragen an, lässt sie abstürzen und schickt Nachrichten doppelt. Dann vergleicht es das Ende mit dem, was dieselben Nachrichten hinterlassen, wenn nichts schiefgeht. Du brauchst kein Rattle, keinen Compiler und keine Beweise.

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

`check_handler` vergleicht deinen Code mit sich selbst. Was auch an ruhigen Tagen falsch ist, sieht es also nicht. Wo es um Geld und Buchungen geht, urteilt ein **bewiesener** Kern: `check_job` für das, was nicht zweimal passieren darf, etwa eine E-Mail oder ein Aufruf bei der Bank, `check_refund` für Geld, das zurückgeht, `check_order` für das, was nach der Bezahlung verschickt wird, `check_booking` für das, was immer nur ein Kunde haben darf, `check_approval` für das, wozu erst ein Mensch Ja sagen muss, `check_subscription` für das, was jeden Monat abgebucht wird, `check_agent` für das Budget und den Stopp eines KI-Agenten und `check_limit` für das, wovon es nur eine bestimmte Menge gibt. `check_rule` nimmt eine eigene Regel. `vow-check log events.jsonl` sucht dieselben Fehler in einem Log dessen, was schon passiert ist, egal in welcher Sprache der Dienst geschrieben ist.

Worker sind normalerweise Threads. Mit `processes=True`, in `check_handler` und `check_rule`, sind sie [echte Prozesse](CHECK.md#real-processes), die durch `kill -9` sterben. Das findet auch eine Sperrdatei, die niemand entfernt, und ein `threading.Lock`, das nur einen Prozess schützt.

`world.proxy("localhost:5432")` steht zwischen deinem Code und seiner Datenbank und [trennt die Verbindung](CHECK.md#cut-connections): bevor eine Anfrage ankommt, oder nachdem `COMMIT` durchging und bevor die Antwort da ist. Das funktioniert mit Postgres, Redis und HTTP.

Es geht die Haltestellen der Reihe nach durch und probiert weitere zufällig aus. „Nichts gefunden“ ist ein gutes Zeichen und kein Beweis. Auf macOS, Windows und ARM urteilen einfache Modelle derselben Regeln. Den Rest erklärt [die Anleitung](CHECK.md) (auf Englisch).

## Wofür es passt

Such nach einem Satz mit „nie“ oder „höchstens“ über eine einzelne Sache mit eigenem Lebenszyklus.

| Dein Fall | Beginne mit |
|---|---|
| Ein nummerierter Sitzplatz, ein Tisch, ein Hotelzimmer für eine Nacht, ein fester Arzttermin, ein Benutzername | [`booking`](../examples/booking) |
| Ware im Lager, Verbindungen, Lizenzen: viele gleiche Dinge | [`stock`](../examples/stock) |
| Ein Deployment, eine Auszahlung oder eine Löschung, die jedes Mal ein Ja braucht | [`approval`](../examples/approval) |
| Eine Aufgabe in einer Warteschlange, ein Webhook, eine E-Mail, alles mit Wiederholungen | [`job`](../examples/job) |
| Ein Budget und einmalige Erlaubnisse für das, worum ein KI-Agent oder ein Skript deinen Host bittet | [`agent`](../examples/agent) |
| Eine Grenze für die Nutzung: Gutscheine, Einladungen, kostenlose Testphasen | [`coupon`](../examples/coupon) |
| Etwas Regelmäßiges, das man beenden kann: Abbuchungen, Newsletter, Erinnerungen | [`subscription`](../examples/subscription) |
| Geld, das hereinkommt und zurückgeht | [`order`](../examples/order), [`refund`](../examples/refund) |

`tools/new.sh NAME BEISPIEL` beginnt deinen Prozess mit einer Kopie von einem davon.

Es passt nicht für alles:

- **„Irgendwann passiert es.“** Bewiesen wird, dass ein Auftrag höchstens fünfmal startet, nicht, dass er je gelingt.
- **Regeln über vieles zugleich.** Der Zustand kann noch keine Liste enthalten. Vier Plätze nebeneinander sind vier Buchungen, und dein Host muss alle wieder freigeben, wenn er nicht jede bekommt.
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
29 | limited state command ok = grind_qf
      The hypotheses hold, and the goal fails, where it asks for
      `left (step state command).0 + discounts (step state command).1 ≤ left state + 0`,
      at `left (step state command).0` = `1`, `discounts (step state command).1` = `1`,
         `command` = `Use`, `state.left` = `1`, ...
```

Den Fall hat er selbst gefunden: Eine Einlösung ist übrig, ein Rabatt wird gegeben, und es ist immer noch eine übrig.

## Versprechen

| Versprechen | Satz | Was du über einen Schritt beweist | Siehe |
|---|---|---|---|
| Höchstens *N*-mal | `at_most` | Jede Aktion passt in den Rest von *N* | [`coupon`](../examples/coupon) |
| Nicht mehr hinaus als herein | `covered` | Aktionen verbrauchen nur, was Befehle eingebracht haben | [`order`](../examples/order) |
| Dasselbe in jedem Teil des Verlaufs, mit *N* zu Beginn | `kept`, `within` | Dasselbe, und eine Grenze für den möglichen Rest | [`refund`](../examples/refund) |
| Dasselbe, aber nur was verlangt **und** gewährt wurde, zählt | `settled`, `spent`, `balanced` | Dasselbe, für einen Befehl zusammen mit seiner Antwort | [`stock`](../examples/stock) |
| Stille nach einem Befehl | `silent` | Der Befehl beginnt die Stille, und kein erlaubter Befehl bricht sie | [`subscription`](../examples/subscription) |
| Stille bis zu einem Befehl | `until` | Dasselbe, von Anfang an | [`refund`](../examples/refund) |
| Stille nach einer Antwort, etwa „es gehört dir“ | `since` | Die Antwort beginnt die Stille, und kein erlaubter Befehl bricht sie | [`booking`](../examples/booking) |
| Stille für immer nach einem Befehl oder einer Antwort | `for_good`, `onward` | Dasselbe | [`agent`](../examples/agent) |
| Nach einer Antwort bekommt ein späterer Befehl, was versprochen wurde | `calm_since`, `remains` | Dasselbe, und wie dieser Befehl beantwortet wird | [`booking`](../examples/booking) |
| Spätere Befehle ändern frühere Antworten nie | `earlier` | Nichts: Das gilt für jeden Prozess |  |
| Ein Neustart ändert nichts | `resumes` | Nichts: Das gilt für jeden Prozess |  |

Sie stehen mit englischen Kommentaren in [`Promises.antt`](../vow/lemmas/Promises.antt). Der Code steht in [`lib.rt`](../vow/src/lib.rt): der Trait `Process`, `run`, das aus einem Verlauf Aktionen macht, und `recover`, das daraus einen Zustand macht.

## Beispiele

| Beispiel | Was bewiesen ist |
|---|---|
| [`coupon`](../examples/coupon) | Ein Code gibt nicht öfter Rabatt, als sein Limit erlaubt. |
| [`booking`](../examples/booking) | Immer nur ein Kunde hält es, bis zu der Frist, die ihm genannt wurde, und bis dahin kann er es bestätigen. Keine Reservierung dauert länger als dein Limit, egal wie oft er fragt. Nach der Frist lautet die Antwort nicht mehr Ja, außer er hat bestätigt oder um mehr Zeit gebeten. Was bestätigt ist, gehört ihm, bis er es storniert. |
| [`stock`](../examples/stock) | In jedem Teil des Verlaufs wird nicht mehr ausgegeben, als da ist, plus was zurückkam. Abgelehnte Rückgaben zählen nicht. |
| [`approval`](../examples/approval) | Jede Frage hat eine Nummer. Die Aktion braucht zuerst die Frage und danach ein Ja darauf, und erlaubt ist sie einmal. Ein Widerruf beendet alle Fragen, die davor gestellt wurden. |
| [`job`](../examples/job) | Er startet höchstens so oft, wie das Limit sagt, und einmal mehr für jedes Mal, das ein Mensch erlaubt. Solange ein Versuch läuft, beginnt niemand sonst, bis er als gescheitert gemeldet wird. Sobald ein Worker, der ihn ausführen sollte, sagt, dass er erledigt ist, startet nichts mehr. |
| [`agent`](../examples/agent) | Was er bekommt, ergibt zusammen nicht mehr als das Budget, und gefährliche Aktionen zählen zu dem Preis, der gezahlt wird. Jede davon braucht zuerst eine Frage und danach ein Ja darauf, und das Ja gilt für diese Aktion zu diesen Kosten, einmal. Nach einem Stopp bekommt er nichts. |
| [`order`](../examples/order) | Tickets werden höchstens einmal gekauft, und jede Erstattung wird höchstens einmal gesendet. Erstattungen übersteigen weder den Preis noch das, was die Bank als bezahlt gemeldet hat, und vor einer Zahlung in richtiger Höhe wird nichts gekauft oder erstattet. Eine Stornierung davor ist endgültig. |
| [`subscription`](../examples/subscription) | Jeder Zeitraum wird höchstens einmal abgebucht, und keiner zwischen einer Kündigung und der nächsten Fortsetzung. |
| [`refund`](../examples/refund) | Die Bank wird pro Versuch höchstens einmal beauftragt, und ein neuer Versuch braucht die Bestätigung eines Menschen, dass der letzte kein Geld gesendet hat. Nie wird sie beauftragt, bevor der Ticketanbieter zustimmt. |

Um ein Beispiel zu prüfen, lies zuerst die `ensures`-Zeilen in `src/main.rt` und dann `specs/Lib.antt`: was die Versprechen zählen, und den Schritt. Dass der Code dasselbe tut, prüft die Maschine.

## Aus deinem Dienst nutzen

Jeder Prozess ist auch ein Programm, das Befehle als Text liest und Aktionen ausgibt. Du kannst ihn also aus jeder Sprache aufrufen. Es gibt einen kleinen [Python-Client](../python/vow_core):

Die Programme und ein Journal für Python, auf Linux und macOS: `pip install vow-core`.

```python
from vow_core import Core

refund = Core("refund")
refund.decide("external 5000", ["next", "provider_accepted", "next"])          # ("send_back", 1, 5000)
refund.decide("external 5000", ["next", "provider_accepted", "next", "next"])  # ("check_by_hand", 1)
```

Beim zweiten Aufruf ist der Host, also dein Dienst, nach `send_back` abgestürzt und weiß nicht, ob der Auftrag bei der Bank ankam. Der Kern beauftragt die Bank nicht noch einmal, sondern lässt einen Menschen nachsehen.

Dein eigener Prozess funktioniert genauso: Bau ihn und schreib `Core("promo").decide("coupon 2", ["use"])`. Die Wörter sind die aus seinem `src/host.rt`.

**Der Kern ist nur so gut wie der Host um ihn herum**, und dort geht meist etwas schief. Lies [die Regeln für Hosts](HOST.de.md), bevor du einen schreibst. [`vow_core.Journal`](../python/vow_core/journal.py) hält die meisten davon für dich ein, und in [`example_host.py`](../python/example_host.py) stehen vollständige Hosts für eine Erstattung, eine Bestellung, ein Abonnement, einen Auftrag, eine Freigabe, einen Agenten, eine Buchung und einen Lagerbestand.

## Mit Bazel bauen

`vow` ist auch ein Bazel-Modul, für die eigenen Regeln von Rattle. Rattle steht in keiner Registry, deshalb brauchst du einen Checkout von dem Commit, den `tools/setup.sh` nennt, `3237c1496`, mit dem Compiler in `rattle/build/rattle`. Das Bazel-Modul von Rattle ist der Ordner `rattle/` in diesem Checkout, nicht dessen Wurzel, also gib diesen Pfad an. Dann:

```sh
bazel build //... --override_module=rattle=/path/to/rattle/rattle
```

Das beweist die Bibliothek und alle Beispiele und schlägt fehl, wo ein Beweis fehlschlägt, genau wie `tools/build.py`. Die Programme liegen in `bazel-bin/examples/`, und `bazel-bin/examples/coupon/coupon` antwortet wie `bin/coupon`. Ein Prozess, den `tools/new.sh` anlegt, wird als `//examples/promo` gebaut.

In deinem eigenen Modul trägst du `vow` als Abhängigkeit ein und sagst, wo Rattle liegt, denn das kann nur dein Modul:

```python
# MODULE.bazel
bazel_dep(name = "vow", version = "0.2.0")
bazel_dep(name = "rattle")
local_path_override(module_name = "rattle", path = "/path/to/rattle/rattle")
```

Ein `git_override` von Rattle auf `3237c1496` geht auch, mit `strip_prefix = "rattle"`, solange `--@rattle//bazel:rattle` auf einen Compiler zeigt, denn der Compiler liegt nicht in Git.

```python
# BUILD.bazel
load("@rattle//bazel:rules.bzl", "rattle_binary")

rattle_binary(
    name = "promo",
    deps = ["@vow//vow", "@rattle//library/std"],
)
```

Dein Build prüft die Beweise von `vow` noch einmal, ebenso wie die der Standardbibliothek von Rattle. Sonst ändert sich nichts: `tools/setup.sh`, `tools/build.py` und `./check.sh` funktionieren wie bisher, ohne Bazel.

## Was nicht bewiesen ist

- **Dass etwas Gutes geschieht.** Fast alle Versprechen sagen, was nie geschieht. Ein Programm, das alles ablehnt, würde diese halten. Meist schließt nur `is` das aus, und es ist so gut wie der Schritt in der Spezifikation. Lies also auch den.
- **Der Host.** Der Kern entscheidet nur. Die Beispiel-Hosts sind getestet, nicht bewiesen.
- **Was du nicht versprochen hast.** Mach deinen Code absichtlich kaputt, wie [`test_mutants.py`](../tests/test_mutants.py) es tut, und sieh nach, ob ein Versprechen es bemerkt.
- **Der Text um den Kern herum.** Für `host.rt` ist Speichersicherheit bewiesen. Dass es das Richtige liest und ausgibt, ist nur getestet.
- **Rattle.** Du vertraust seinem Frontend, seinem Beweisprüfer und seinem x86-Modell, die [bekannte Lücken haben](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md), und hier auch dem vorkompilierten Compiler und den darin mitgelieferten Beweisen der Standardbibliothek.

Die Beispiele sind mit Absicht klein. Uhrzeiten sind die, die der Host nennt. Ein Lager weiß nicht, wer was hat, also prüft dein Host jede Rückgabe. Ein Worker, auf den der Host nicht mehr wartet, arbeitet vielleicht noch, wenn der nächste beginnt. Eine in Teilen bezahlte Bestellung geht an einen Menschen, und ein Abrechnungszeitraum, der nach einem späteren eintrifft, wird aufgegeben.

## Häufige Fragen

**Kann ich das produktiv einsetzen?** Nicht, um über echtes Geld zu entscheiden. Du kannst es neben deinem eigenen Code laufen lassen, beide vergleichen und Abweichungen protokollieren.

**Ist das eine neue Idee?** Nein. Es ist Induktion über einen Zustandsautomaten, wie man sie seit Langem in TLA+, Dafny, Coq und Lean macht, und ein Prozess ähnelt dem [Decider](https://equinox-project.github.io/equinox-js/docs/core-concepts/decider) aus dem Event Sourcing. `vow` verpackt das so, dass du einen Schritt beweist und ein Programm bekommst.

**Warum steht der Schritt zweimal da?** Einmal zum Ausführen und einmal zum Lesen. Der Build beweist, dass beide übereinstimmen, und fängt so Flüchtigkeitsfehler ab. Einen Fehler, der in beiden steckt, findet er nicht. Dafür sind die Versprechen da.

**Muss ich Beweise schreiben können?** Weniger, als man befürchtet. In den Beispielen ist fast jede Aussage über einen Schritt ein einziger Taktikaufruf. Schwierig ist, das richtige Versprechen und Budget zu wählen.

**Warum nicht einfach Tests?** Mach beides. Auch Zufallstests prüfen nur einige Verläufe. Ein Beweis deckt alle ab, aber nur für das, was du versprochen hast.

**Ist das schnell?** Ein Aufruf aus Python dauert etwa eine Millisekunde, fast nur für den Programmstart. Jeder Aufruf spielt den ganzen Verlauf erneut ab. Das passt also zu einer Bestellung mit Dutzenden Befehlen, nicht zu einem Protokoll mit Millionen.

**Kann der Zustand eine Liste enthalten?** Noch nicht, denn Zustände und Befehle müssen `Copy` sein. Nimm stattdessen einen Prozess pro Element, wie `refund` pro Ticket.

**Was ist mit macOS, Windows oder ARM?** Rattle beweist nur Programme für Linux mit x86-64. Das brauchst du also, um einen eigenen Prozess zu schreiben. Das Paket [`vow-core`](../python/vow_core) läuft auch auf dem Mac und auf Linux mit ARM. Dort ist nur die Logik bewiesen: Der gewöhnliche Rust-Compiler baut die Programme aus demselben bewiesenen Code, und dass sie dasselbe antworten wie die bewiesenen, ist getestet. Windows wird nicht unterstützt.

**Ein Beweis schlägt fehl, und ich sehe nicht, warum.** Schau zuerst auf die Werte in der Meldung, denn oft sind sie ein echter Fehler. Sind sie unmöglich, fehlt dem Beweis eine Tatsache über den Zustand. Schreib sie in der Spezifikation in `Valid`, wie [`job`](../examples/job) es mit `job.tries ≤ job.limit` tut. Dann braucht `stays` statt `tt` ein `grind_qf`, und die letzten Beweise brauchen statt ihres `tt` ein `omega`. Rattles eigene [Anleitung zum Beweisen](https://github.com/anthropics/rattle/blob/main/skills/rattle/SKILL.md) ist ein gutes Nachschlagewerk.

## Aufbau

| Pfad | Inhalt |
|---|---|
| `vow/` | Die Bibliothek: Code, Spezifikationen, Lemmata und Beweise |
| `examples/`, `template/` | Die Prozesse von oben und der Anfang für deinen |
| `python/`, `docs/` | Der Client, das Journal, die Beispiel-Hosts und die Regeln für deinen |
| `tests/` | Zufällige Verläufe gegen einfache Modelle, Abstürze und Wettläufe, eingebaute Fehler |
| `tools/` | Das Installationsskript, das Vorlagenwerkzeug und ein Build ohne Bazel |
| `MODULE.bazel`, `BUILD.bazel` | Derselbe Build [mit Bazel](#mit-bazel-bauen) |

`./check.sh` beweist und testet alles. `./check.sh --full` baut zusätzlich Fehler ein, von denen jeder abgelehnt werden muss.

## Lizenz

[Apache-2.0](../LICENSE). Dieses Projekt ist inoffiziell und steht in keiner Verbindung zu Anthropic.
