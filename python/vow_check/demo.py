"""`vow-check` shows on a small example what the checker does."""
import sqlite3

from . import Broken, check_job, proved


def jobs(world, holder_of):
    """A queue handler as many of us write it: take a lease, do the work, mark it done."""
    def connect():
        return sqlite3.connect(world.folder / "jobs.db", isolation_level=None, timeout=5)

    with connect() as db:
        db.execute("CREATE TABLE jobs (id TEXT PRIMARY KEY, holder TEXT, until REAL, done INTEGER DEFAULT 0)")
        db.execute("INSERT INTO jobs VALUES ('report', NULL, 0, 0)")

    def deliver(message, work):
        db, now, me = connect(), world.clock(), holder_of(message)
        mine = db.execute(
            "UPDATE jobs SET holder = ?, until = ? WHERE id = 'report' AND done = 0 AND (until <= ? OR holder = ?)",
            (me, now + 3600, now, me),
        ).rowcount
        if mine:
            work()
            db.execute("UPDATE jobs SET done = 1 WHERE id = 'report'")

    return deliver


def main():
    print("A handler takes a lease on a job, does the work, and marks it done. First the lease belongs to the message:\n")
    from . import demo

    try:
        check_job(lambda world: jobs(world, lambda message: message.id), seconds=3, watch=[demo])
    except Broken as error:
        print("\n".join("    " + line for line in str(error).splitlines()))
    print("\nThe queue gave the message to a second worker while the first was still alive. It has the same id, so the")
    print("lease let it in. Now the lease belongs to one delivery of the message:\n")
    print("    " + str(check_job(lambda world: jobs(world, lambda message: message.delivery), seconds=3, watch=[demo])))
    print("\nTo check your own code: https://github.com/NotFully/vow/blob/main/docs/CHECK.md")
    if not proved():
        print("(The proved programs need x86-64 Linux. Here plain Python models of them were the judge.)")


if __name__ == "__main__":
    main()
