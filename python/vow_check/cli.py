"""The command `vow-check`."""
import argparse
import sys


def main(arguments=None):
    parser = argparse.ArgumentParser(
        prog="vow-check", description="Without a command it shows on a small example what the checker does.",
        epilog="How to check your own code: https://github.com/NotFully/vow/blob/main/docs/CHECK.md",
    )
    commands = parser.add_subparsers(dest="command")
    log = commands.add_parser("log", help="check a log of what really happened",
                              description="Checks a log. It ends with 0 if all is fine, 1 if not, and 2 if it can't read the log.")
    log.add_argument("file", help="one JSON object on each line, or CSV. `-` reads what is piped in")
    log.add_argument("--limit", type=int, help="no job may have more tries than this")
    chosen = parser.parse_args(arguments)
    if chosen.command is None:
        from .demo import main as demo

        demo()
        return 0

    from .log import LogError, check_log, read

    if chosen.limit is not None and chosen.limit < 1:
        log.error("--limit is a whole number from 1")
    try:
        with open(0 if chosen.file == "-" else chosen.file, encoding="utf-8-sig", newline="") as file:
            report = check_log(read(file), limit=chosen.limit)
    except (LogError, OSError, UnicodeDecodeError) as error:
        print(f"vow-check: {error}", file=sys.stderr)
        return 2
    if not report.events:
        print("vow-check: the log is empty", file=sys.stderr)
        return 2
    print(report)
    return 1 if report.findings else 0


if __name__ == "__main__":
    sys.exit(main())
