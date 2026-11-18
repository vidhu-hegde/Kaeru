"""Run every test set and print one results table.

    python -m eval.run_all                 # all test sets, writes eval/results/latest.{md,json}
    python -m eval.run_all --only safety orchestration
    python -m eval.run_all --skip tests    # skip the slow pytest run
    python -m eval.run_all --strict        # a test set that is NOT READY also fails the run
    python -m eval.run_all --no-write      # do not touch eval/results/

Exit code 0 when nothing failed, 1 otherwise.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from .harness import exit_code, render_table, run_suites, utcnow, write_results
from .suites import SUITES


def main(argv: Sequence[str] | None = None) -> int:
    keys = [s.key for s in SUITES]
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", nargs="+", choices=keys, metavar="KEY")
    parser.add_argument("--skip", nargs="+", choices=keys, default=[], metavar="KEY")
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--no-write", action="store_true")
    args = parser.parse_args(argv)

    chosen = [
        s
        for s in SUITES
        if (not args.only or s.key in args.only) and s.key not in args.skip
    ]
    rows = run_suites(chosen)
    print(render_table(rows))
    if not args.no_write and not args.only and not args.skip:
        write_results(rows, utcnow())
    return exit_code(rows, args.strict)


if __name__ == "__main__":
    sys.exit(main())
