"""Prepare and audit paired coding harness trials. No provider or project access."""
import argparse
from pathlib import Path
from . import example, plan, outcomes, metrics, analysis, series
from .records import load, save


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 -m scripts.pilot", description=__doc__)
    tasks = parser.add_subparsers(dest="command", required=True)
    sample = tasks.add_parser("example", help="Write a synthetic 24-task design with no real data or permissions")
    sample.add_argument("--comparator", choices=plan.EXTERNAL, default="codex",
                        help="agy is Antigravity, claude is Claude Code. FX always requires matched registrations.")
    sample.add_argument("--matched", action="store_true", help="Include release identities and model controls")
    sample.add_argument("--out", type=Path, required=True)
    simulate = tasks.add_parser("simulate", help="Write synthetic attempts and judgments for a matched simulation key")
    simulate.add_argument("registration", type=Path)
    simulate.add_argument("--out", type=Path, required=True, help="A fresh private output directory")
    audit = tasks.add_parser("series", help="Audit all registered harness and native-model comparisons")
    audit.add_argument("--study", action="append", nargs=4, required=True, type=Path,
                       metavar=("KEY", "ATTEMPTS", "GRADES", "REVIEWS"))
    audit.add_argument("--out", type=Path, required=True)
    start = tasks.add_parser("register", help="Freeze task selection and create a private randomized order")
    start.add_argument("design", type=Path)
    start.add_argument("--prior", action="append", type=Path, default=[])
    start.add_argument("--also", action="append", type=Path, default=[], metavar="DESIGN",
                       help="Other matched comparison sharing the error and power budget. Repeat for each.")
    start.add_argument("--forecast", type=Path, help="Freeze the pilot analysis before a confirmation study")
    start.add_argument("--out", type=Path, required=True)
    verify = tasks.add_parser("check", help="Check identity, mix, budgets and randomized order")
    verify.add_argument("registration", type=Path)
    for name, message in [("blind", "Prepare a randomized neutral human review queue"),
                          ("score", "Join independent grades and blinded reviews to complete trial records"),
                          ("analyze", "Estimate paired uncertainty and check the registered decision rules")]:
        action = tasks.add_parser(name, help=message)
        action.add_argument("registration", type=Path)
        action.add_argument("runs", type=Path)
        if name != "blind":
            action.add_argument("grades", type=Path)
            action.add_argument("reviews", type=Path)
        if name == "analyze":
            action.add_argument("--prior", action="append", type=Path, default=[])
            action.add_argument("--forecast", type=Path)
        action.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "example":
            save(args.out, example.example(args.comparator, matched=args.matched))
            print("Simulation only. These records provide no authorization or benchmark result.")
            return
        if args.command == "simulate":
            trials = example.simulate(load(args.registration))
            args.out.mkdir(mode=0o700)
            for name, rows in zip(("attempts", "grades", "reviews"), trials):
                save(args.out / (name + ".jsonl"), rows, lines=True)
            print("Simulation only. No actual model, task, grading, usage or billing evidence.")
            return
        if args.command == "series":
            result = series.audit((load(key), load(runs, lines=True), load(grading, lines=True),
                                   load(reviews, lines=True)) for key, runs, grading, reviews in args.study)
            save(args.out, result)
            print(f"{result['phase']} · {result['collected']}/{result['planned']} studies · "
                  f"{result['paired']} matched · {result['decisions']} registered bounds")
            print("Descriptive audit only. Run each registered analysis before drawing conclusions.")
            return
        if args.command in ("blind", "score", "analyze"):
            registration, runs = load(args.registration), load(args.runs, lines=True)
            if args.command == "blind":
                queue = outcomes.blind(registration, runs)
                save(args.out, queue, lines=True)
                print(f"Prepared {len(queue)} neutral references. Check renderings for product identifiers before sharing.")
            elif args.command == "analyze":
                result = analysis.assess(registration, runs, load(args.grades, lines=True),
                                         load(args.reviews, lines=True), [load(path) for path in args.prior],
                                         load(args.forecast) if args.forecast else None)
                save(args.out, result)
                print(f"{result['phase']} · {plan.EXTERNAL[result['comparator']]} · {result['families']} families · "
                      f"{result['comparison']} · {result['result']}")
                print("Planning estimate for new families", result["required_families"] or "unavailable")
                if result["blocks"]:
                    print("Open conditions", ", ".join(result["blocks"]))
            else:
                result = metrics.report(registration, runs, load(args.grades, lines=True), load(args.reviews, lines=True))
                save(args.out, result)
                print(f"{result['phase']} · {plan.EXTERNAL[result['comparator']]} · "
                      f"{len(result['rows'])} assignments · {result['comparison']}")
                print("Observed results only. Safety and independent confirmation are separate requirements.")
            return
        if args.command == "register":
            registration = plan.register(load(args.design), [load(path) for path in args.prior],
                                         load(args.forecast) if args.forecast else None,
                                         also=[load(path) for path in args.also])
            save(args.out, registration)
        else:
            registration = load(args.registration)
        design = plan.check(registration)
        print(f"{design['phase']} · {plan.EXTERNAL[plan.comparator(design)]} · "
              f"{len(design['tasks'])} tasks · {len(registration['samples'])} assignments")
        if plan.matched(design):
            selected = design["arms"][plan.comparator(design)]
            print(f"{selected['publisher']}/{selected['package']} {selected['version']} · "
                  f"{design['control']['model']} via {design['control']['route']} · "
                  f"{len(registration['series'])} registered comparisons")
        print(f"Private registration {registration['identity']}")
        print("Keep the assignment key private. No work was executed.")
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()
