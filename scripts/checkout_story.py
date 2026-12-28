"""Render an offline checkout comparison from two audited suites and the input patches."""
from html import escape
from pathlib import Path

import check_pricing_boundaries as pricing
from audit_offline import load
from check_evidence import ROOT, require

TEMPLATE = Path(__file__).with_name("checkout_template.html")
PAGE = ROOT / "website/checkout.html"
REPORT = ROOT / "evidence/alpha7/pricing"


def inputs():
    return [REPORT / f"{case}.jsonl" for case in pricing.CASES] + [
        REPORT / "report.json", REPORT / "README.md", pricing.ALTERNATE, pricing.DELIVERY,
        pricing.CONTRACT, pricing.LAB / "repair.json"]


def changes(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    require(lines[:2] == ["--- a/shop/pricing.py", "+++ b/shop/pricing.py"]
            and lines[2].startswith("@@ "), "Unexpected checkout patch")
    return "\n".join(escape(line) for line in lines[3:] if line.startswith(("+", "-")))


def outcome(case):
    """Compare the two totals with the proposed development expectations."""
    items, voucher = case["args"]
    cents = sum(row["quantity"] * row["unit_cents"] for row in items)
    fee = 550 if 0 < cents < 5000 else 0
    old = max(cents + fee - voucher, 0)
    expected = cents - min(cents, voucher) + fee
    require((old, expected) == (case["before"], case["after"]), "Unexpected billing rule")
    # The saved audit has already matched digests of the complete ordered results
    # with these two disagreeing values and every unchanged argument.
    alt = pricing.WRONG.get(case["name"], expected)
    return cents, voucher, alt, expected


def table(cases):
    rows = []
    for case in cases:
        cents, voucher, alt, expected = outcome(case)
        attr = ' class="miss"' if alt != expected else ''
        name = escape(case["name"])
        shown = f"{alt:,}".replace("-", "−")
        rows.append(f'<tr><td>{name}</td><td>{cents:,}</td><td>{voucher:,}</td>'
                    f'<td{attr}>{shown}</td><td>{expected:,}</td></tr>')
    return "\n".join(rows)


def content(template, cases):
    parts = {"LEFT_DIFF": changes(pricing.ALTERNATE), "RIGHT_DIFF": changes(pricing.DELIVERY),
             "TABLE_ROWS": table(cases)}
    for key, value in parts.items():
        token = "{{" + key + "}}"
        require(template.count(token) == 1, f"Expected one checkout section {key}")
        template = template.replace(token, value)
    return template


def verify(write=False):
    import check_release10 as preview
    # The earlier archive and the current release use identical source,
    # exported diff and development cases. Check both before displaying them.
    outcomes = pricing.audit(REPORT)
    build = preview.records(preview.LAB)
    preview.checkout_check(build, preview.LAB, None)
    require((preview.LAB / "pricing/checkout.patch").read_bytes() == pricing.DELIVERY.read_bytes(),
            "Displayed patch differs from the current checkout export")
    cases = load(pricing.CONTRACT)["cases"]
    original = load(pricing.LAB / "repair.json")["check"]
    counts = {name: [receipt["after"]["passed"], receipt["after"]["total"]]
              for name, receipt in outcomes.items()}
    require(len(cases) == 18 and [counts[k] for k in pricing.CASES] == [[4, 4], [16, 18], [18, 18]]
            and original["after"]["passed"] == original["after"]["total"] == 4,
            "Unexpected checkout comparison")
    html = content(TEMPLATE.read_text(encoding="utf-8"), cases)
    if write:
        PAGE.write_text(html, encoding="utf-8", newline="\n")
    require(PAGE.read_bytes() == html.encode("utf-8"), "Checkout comparison differs from the evidence")
    return counts
