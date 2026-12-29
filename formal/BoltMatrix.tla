------------------------- MODULE BoltMatrix -------------------------------
EXTENDS Naturals, FiniteSets, Measured

\* The 44 cases collapse to six distinct sets of edge classes for a pure,
\* order-preserving filter. Numbers denote neither, destination, origin, both.
\* This independent grouping is fixed here, outside the recorded runs.
Classes == 0..3
Languages == {"python","javascript","typescript"}
Inventories == {{}, {0}, {0,1,2}, {0,1,3}, {0,3}, {0,1,2,3}}
Covered(g) ==
    CASE g = {} -> {2,3}
      [] g = {0} -> {1,4,9,10,14,17,22,24,26,28,33,36,40,41}
      [] g = {0,1,2} -> {0,6,12,13,16,18,20,21,29,30,32,34,37,38}
      [] g = {0,1,3} -> {5}
      [] g = {0,3} -> {8,11,15,19,23,25,27,31,35,39,42,43}
      [] g = {0,1,2,3} -> {7}

Agrees(rule, g) == (rule \cap g) = ({0} \cap g)
Passing(rule) == UNION {Covered(g) : g \in {g \in Inventories : Agrees(rule,g)}}
\* The sentinel 44 follows every possible failing index.
FirstMiss(rule) ==
    LET misses == (0..43 \ Passing(rule)) \cup {44}
    IN CHOOSE i \in misses : \A j \in misses : i <= j

VARIABLE row
Init == row \in Runs
Next == UNCHANGED row
Inventory ==
    /\ UNION {Covered(g) : g \in Inventories} = 0..43
    /\ \A g,h \in Inventories : g # h => Covered(g) \cap Covered(h) = {}
Coverage ==
    /\ Cardinality(Runs) = 48
    /\ {<<r.language, r.rule>> : r \in Runs} = Languages \X (SUBSET Classes)
ASSUME Inventory /\ Coverage
PreviewAgrees == row.predicted = row.rule
RuntimeAgrees ==
    /\ row.passed = Cardinality(Passing(row.rule))
    /\ row.first = FirstMiss(row.rule)
    /\ row.previous /\ row.skips = 0
    /\ row.verdict = (IF row.rule = {0} THEN "verified" ELSE "failed")
WitnessEquivalence ==
    (Agrees(row.rule,{0,1,2}) /\ Agrees(row.rule,{0,1,3})) = (Passing(row.rule) = 0..43)

=============================================================================
