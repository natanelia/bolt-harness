from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]/"formal"))
from check import engines, run, require

spec = (HERE/"Recheck.tla").read_text()
cfg = (HERE/"Recheck.cfg").read_text()
mutants = {
    "lost_group": ("s.done = Groups", "s.next >= 5", "Full"),
    "wrong_answer": ('IF s.kind = "live" THEN "preview"', 'IF FALSE THEN "preview"', "Full"),
    "lost_result": ("!.valid = s.valid /\\ ok", "!.valid = s.valid", "Full"),
    "overbook": ("Cardinality(Pending) < 4", "Cardinality(Pending) <= 4", "Bounded"),
}
if __name__ == "__main__":
    graph = None
    for tool, command, version in engines(Path(sys.argv[1]) if len(sys.argv)>1 else None):
        counts = run(command, "Recheck", spec, cfg)
        require(graph is None or graph == counts, "Model checkers disagree")
        graph = counts
        counterexamples = {}
        for key,(claim, mutant, invariant) in mutants.items():
            require(spec.count(claim)==1, "Mutation no longer precise")
            counterexamples[key] = run(command,"Recheck",spec.replace(claim,mutant),cfg,invariant)
        print(json.dumps(dict(engine=tool, version=version, counts=counts, mutants=counterexamples)), flush=True)
