"""Prepare and audit paired Codex and Bolt trials. No provider or project access."""
import argparse
from pathlib import Path
from . import example, plan, outcomes, metrics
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
    for name, message in [("blind", "Prepare a randomized neutral human review queue"),
                          ("score", "Join independent grades and blinded reviews to complete trial records")]:
        action = tasks.add_parser(name, help=message)
        action.add_argument("registration", type=Path)
        action.add_argument("runs", type=Path)
        if name == "score":
            action.add_argument("grades", type=Path)
            action.add_argument("reviews", type=Path)
        action.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "example":
            save(args.out, example.example())
            print("Simulation only. These records provide no authorization or benchmark result.")
            return
        if args.command in ("blind", "score"):
            registration, runs = load(args.registration), load(args.runs, lines=True)
            if args.command == "blind":
                queue = outcomes.blind(registration, runs)
                save(args.out, queue, lines=True)
                print(f"Prepared {len(queue)} neutral references. Check renderings for product identifiers before sharing.")
            else:
                result = metrics.report(registration, runs, load(args.grades, lines=True), load(args.reviews, lines=True))
                save(args.out, result)
                print(f"{result['phase']} · {len(result['rows'])} assignments · {result['comparison']}")
                print("Observed results only. Safety and independent confirmation are separate requirements.")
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
