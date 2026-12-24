"""Prepare and audit paired Codex and Bolt trials. No provider or project access."""
import argparse
from pathlib import Path
from . import example, plan
from .records import load, save


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    tasks = parser.add_subparsers(dest="command", required=True)
    sample = tasks.add_parser("example", help="Write a synthetic 24-task design with no real data or permissions")
    sample.add_argument("--out", type=Path, required=True)
    start = tasks.add_parser("register", help="Freeze task selection and create a private randomized order")
    start.add_argument("design", type=Path)
    start.add_argument("--prior", action="append", type=Path, default=[])
    start.add_argument("--out", type=Path, required=True)
    verify = tasks.add_parser("check", help="Check identity, mix, budgets and randomized order")
    verify.add_argument("registration", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "example":
            save(args.out, example.example())
            print("Simulation only. These records provide no authorization or benchmark result.")
            return
        if args.command == "register":
            registration = plan.register(load(args.design), [load(path) for path in args.prior])
            save(args.out, registration)
        else:
            registration = load(args.registration)
        design = plan.check(registration)
        print(f"{design['phase']} · {len(design['tasks'])} tasks · {len(registration['samples'])} assignments")
        print(f"Private registration {registration['identity']}")
        print("Keep the assignment key private. No work was executed.")
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()
