# Regeln für Hosts

[Zurück zur README](README.de.md) · [English](HOST.md) · [Русский](HOST.ru.md) · [简体中文](HOST.zh-CN.md) · [Español](HOST.es.md) · [Português](HOST.pt-BR.md) · **Deutsch**

Ein `vow`-Kern entscheidet nur. Dein Dienst, der Host, speichert die Befehle, fragt den Kern und führt die Aktionen aus. Bewiesen sind die Versprechen für den Kern. Mit diesen sechs Regeln gelten sie auch für deine Nutzer.

**1. Speichere den Befehl und hole seine Entscheidung in einer Transaktion, unter einer Sperre.** Sonst lesen zwei Worker denselben Verlauf, und beide senden das Geld.

**2. Führe nur die Aktion deines eigenen Befehls aus.** Die anderen gehören denen, die sie gespeichert haben.

**3. Benenne die Quelle jedes eingehenden Befehls** und speichere ihn nur einmal: die ID eines Webhooks, mit der Art des Absenders davor, damit kein Absender den Namen eines anderen verbraucht. Dass ein Befehl schon einmal kam, heißt nicht, dass seine Aktion ausgeführt wurde.

Dieselbe Nachricht kann noch einmal kommen, während ihre erste Zustellung noch in Arbeit ist. Wenn deine Sperre nur fragt: „Hält sie dieselbe Nachricht?“, machen beide weiter, und ein bezahlter Aufruf geht zweimal hinaus. Eine Sperre gehört einem Worker und nicht einer Nachricht. Der Kern `job` macht es richtig:

```python
jobs.tell("message 42", "job 3", "next").effect  # ("run", 1): the first delivery makes the paid call
jobs.peek("message 42", "job 3", "next")         # ("busy", 1): the same message again, meanwhile
```

**4. Lege fest, was ein Absturz zwischen Entscheiden und Ausführen bedeutet.** Es gibt vier Fälle:

| Die Aktion | Nach einem Absturz | Beispiel |
|---|---|---|
| Die Gegenseite erkennt einen wiederholten Aufruf nicht | Nie wiederholen. Lass einen Menschen nachsehen. | `refund` |
| Ein kurzer Aufruf mit Idempotenzschlüssel | Mit demselben Schlüssel wiederholen, vor allem Neueren und bevor der Schlüssel abläuft | `order`, `bill` |
| Arbeit, die dauert und noch einmal gemacht werden darf | Sag dem Kern, dass der Versuch gescheitert ist, und lass ihn über den nächsten entscheiden | `work` |
| Eine Aktion, die sich nicht wiederholen lässt und bis zum letzten Moment verboten werden kann | Einmal beginnen und nie wieder. Lass einen Menschen nachsehen. | `act`, `guarded` |

**Keine Antwort heißt nicht, dass nichts geschehen ist.** Ein Timeout oder eine abgebrochene Verbindung kann kommen, nachdem das Geld schon weg ist. Behandle das wie einen Absturz, nach derselben Zeile der Tabelle. Nur ein klares Nein der Gegenseite ist ein Nein.

Behandle Arbeit nie wie einen kurzen Aufruf. Ein Auftrag, der seinen Worker umbringt, würde immer wieder als derselbe Versuch starten, und sein Limit wäre bedeutungslos.

**5. Lass einen Stopp oder einen Widerruf überholen.** Er darf nicht auf ältere Aktionen warten und sagt die ab, die noch nicht begonnen haben. Was begonnen hat, ist vielleicht schon geschehen oder geschieht noch, also lass einen Menschen nachsehen. Lehnt der Kern den Stopp ab, wird nichts abgesagt. Frag direkt vor dem Ausführen, ob die Aktion noch gilt.

**6. Lege fest, wer was sagen darf.** Der Kern kennt keine Menschen. Ein Kunde, ein Worker oder ein Agent bittet nur. Dein Host wählt den Befehl, sagt, wie spät es ist, misst die Kosten und lässt nur die richtige Person freigeben, bestätigen oder stoppen. Setz nur Zahlen in einen Befehl ein, die du selbst geparst hast. Ein Zeilenumbruch in fremdem Text wäre ein weiterer Befehl. Prüfe, dass es zu jedem Befehl genau eine Aktion gibt.

## Das Journal

[`vow_core.Journal`](../python/vow_core/journal.py) hält die Regeln 1 bis 3 mit SQLite ein und hilft bei 4 und 5: `redo` sagt, ob eine Aktion wiederholt werden darf, `overtakes` nennt die Antwort, die Ja zu einem Stopp bedeutet, `performs` nennt die Aktionen, die dein Host ausführt, damit `undone` sie auch nach einem Absturz vor `begin` zeigt, und `begin` sagt, ob eine Aktion jetzt auszuführen ist. `undone`, `overtaken` und `declined` listen auf, was sich ein Mensch ansehen muss.

Installiert wird es mit `pip install vow-core`, oder mit `pip install "vow-core[postgres]"` für das in Postgres.

```python
from vow_core import Core, Journal

jobs = Journal("jobs.db", Core("job"), redo=False)  # each thread or program opens its own
jobs.tell("invoice 17", "job 3", "next").effect     # ("run", 1)
jobs.tell("invoice 17", None, "done 1").effect      # ("finished",)
```

SQLite hält das Journal auf einem Rechner und sperrt die ganze Datei. Für Worker auf mehreren Rechnern führt [`vow_core.postgres`](../python/vow_core/postgres.py) dasselbe Journal in Postgres, mit psycopg 3, und sperrt nur den Auftrag oder die Bestellung, um die es gerade geht, alle anderen laufen weiter:

```python
import psycopg
from vow_core.postgres import PostgresJournal

db = psycopg.connect("postgresql://...", autocommit=True)  # each thread or program opens its own
jobs = PostgresJournal(db, Core("job"), redo=False)
```

Geht die Verbindung verloren, weiß niemand, ob der letzte Aufruf gespeichert wurde. Fang den Fehler also ab, öffne ein neues Journal und starte den Host von vorn, wie nach einem Absturz. Ein Postgres mit `synchronous_commit = off` wird abgelehnt, weil es eine Entscheidung vergessen kann, wenn das Geld schon weg ist. Dasselbe kann passieren, wenn eine asynchrone Replik übernimmt.

Das ist der ganze Host für einen Auftrag aus [`example_host.py`](../python/example_host.py). Daneben stehen die für eine Erstattung, eine Bestellung, ein Abonnement, eine Freigabe, einen Agenten, eine Buchung und einen Lagerbestand. Der für eine Buchung hält mehrere Plätze zusammen oder keinen.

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

[`test_hosts.py`](../tests/test_hosts.py) beendet die Worker dieses Hosts mit echten Signalen, lässt sie gegeneinander laufen und Bank und Shop scheitern. Die Hosts sind getestet, nicht bewiesen.

Wer bestätigt, dass kein Geld gesendet wurde, muss sicher sein: Ein langsamer Auftrag an die Bank kann noch laufen.

Die Frist eines Auftrags ist nur so gut wie die Uhr. Springt sie vor, kann neben einem gesunden Worker ein zweiter beginnen, und springt sie zurück, wird ein toter später bemerkt.
