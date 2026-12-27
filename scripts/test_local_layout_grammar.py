"""Audit the three local action schemas with a trusted binary and an installed CPU binding."""
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_local_layout_trial import presentation, require, VERSION
import check_peer_grammar


def compare_rules(before, after):
    """Only a permutation of complete required key/value productions is allowed."""
    def table(text):
        rows = [row.split(" ::= ", 1) for row in text.splitlines()]
        require(all(len(row) == 2 for row in rows) and len(dict(rows)) == len(rows), "Malformed grammar")
        return dict(rows)

    left, right = table(before), table(after)
    require(left.keys() == right.keys(), "Missing or extra production")
    changed = []
    for rule, original in left.items():
        if right[rule] == original:
            continue

        def fields(body):
            m = re.fullmatch(r'"\{" space ([a-z0-9\-]+(?: "," space [a-z0-9\-]+)*) "\}" space', body)
            require(m, "Changed a non-object rule or optional field")
            fields = m[1].split(' "," space ')
            require(all(field.startswith(rule+"-") and field.endswith("-kv") for field in fields),
                    "Unexpected field reference")
            return Counter(fields)

        require(fields(original) == fields(right[rule]), "Lost or duplicated a field")
        changed.append(rule)
    require(changed, "No observed property reordering")
    return changed


def native(binary):
    import llama_cpp
    from llama_cpp.llama_grammar import json_schema_to_gbnf as emit
    require(llama_cpp.__version__ == VERSION, "Untested binding")
    peer = presentation.peer
    for name, flags in (("ask", ["--read-only"]), ("fix", []), ("deletion", ["--with-deletion"])):
        output = subprocess.check_output([binary.resolve(strict=True), "protocol", *flags],
                                         stdin=subprocess.DEVNULL, env={"NO_COLOR": "1"}, timeout=10)
        schema = json.loads(output)
        control = peer.operation_first(schema)
        check_peer_grammar.verify(schema, control, emit)
        layout = peer._ordered_fields(control)
        require(schema == layout and json.dumps(layout) == json.dumps(presentation.ordered(control)),
                "Changed schema or presentation")
        changed = compare_rules(emit(json.dumps(control)), emit(json.dumps(layout)))
        print(name, len(changed), "object rules reordered")


class Grammar(unittest.TestCase):
    def test_only_field_permutations(self):
        original = 'x ::= "{" space x-b-kv "," space x-a-kv "}" space\nz ::= "literal"'
        reordered = 'x ::= "{" space x-a-kv "," space x-b-kv "}" space\nz ::= "literal"'
        self.assertEqual(compare_rules(original, reordered), ["x"])
        for bad in (reordered.replace("x-b", "x-a"), reordered.replace("literal", "different"),
                    reordered.replace("x-b-kv", "x-b-kv?"), reordered.splitlines()[0],
                    reordered+"\nz ::= x", original):
            with self.assertRaises(ValueError):
                compare_rules(original, bad)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--binary":
        native(Path(sys.argv[2]))
    else:
        unittest.main()
