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
    """Preserve the original measurement ZIP's inventory."""
    return [REPORT / f"{case}.jsonl" for case in pricing.CASES] + [
        REPORT / "report.json", REPORT / "README.md", pricing.ALTERNATE, pricing.DELIVERY,
        pricing.CONTRACT, pricing.LAB / "repair.json"]


def current_inputs():
    """The current source ZIP holds the new receipts, traces and exported patch."""
    import check_pricing12 as study
    import check_release12 as preview
    return [preview.LAB / name for name in (*study.FILES, "pricing/README.md")]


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
    # Recompute the alternate independently of the two misses in the audited digest.
    alt = fee if fee and voucher >= cents else cents + fee - voucher
    require(alt == pricing.WRONG.get(case["name"], expected), "Unexpected alternate total")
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


def content(template, cases, delivery=pricing.DELIVERY, **parts):
    parts.update(LEFT_DIFF=changes(pricing.ALTERNATE), RIGHT_DIFF=changes(delivery), TABLE_ROWS=table(cases))
    for key, value in parts.items():
        token = "{{" + key + "}}"
        require(template.count(token) == 1, f"Expected one checkout section {key}")
        template = template.replace(token, value)
    return template


def comparison(cases):
    """Both radio choices come from the alternate's two recorded misses."""
    examples = {case["name"]: outcome(case) for case in cases if case["name"] in pricing.WRONG}
    free = examples["oversized voucher on a free shipping order"]
    empty = examples["empty order with voucher"]
    require(len(examples) == 2 and free == (5001, 10000, -4999, 0) and empty == (0, 27, -27, 0),
            "Unexpected interactive examples")

    def amounts(index, suffix=""):
        return (f'<span class="free">{free[index]:,}{suffix}</span>'
                f'<span class="empty">{empty[index]:,}{suffix}</span>').replace("-", "−")

    return dict(MERCHANDISE=amounts(0, "¢"), VOUCHER=amounts(1, "¢"), ALT_TOTAL=amounts(2))


def render(build):
    import check_pricing12 as study
    import check_release12 as preview
    import check_release13 as download
    # The new source package includes the earlier experiment unchanged.
    result = study.audit_report(preview.LAB, build)
    delivery = preview.LAB / "pricing/checkout.patch"
    require(delivery.read_bytes() == pricing.DELIVERY.read_bytes(), "Checkout exports differ")
    cases = load(pricing.CONTRACT)["cases"]
    checked = load(preview.LAB / study.REPAIR)["check"]
    original = [checked["after"]["passed"], checked["after"]["total"]]
    keys = ("original_alternate", "expanded_alternate", "expanded_repair")
    counts = {case: list(result[key][1:]) for case, key in zip(pricing.CASES, keys, strict=True)}
    archive = pricing.audit(REPORT)
    require(len(cases) == 18 and original == [4, 4] and checked["task"] == result["recheck"]
            and counts == {name: [r["after"]["passed"], r["after"]["total"]] for name, r in archive.items()},
            "Unexpected checkout comparison")

    def score(values):
        return f"{values[0]}/{values[1]}"

    alternate, negative, fixed = pricing.CASES
    html = content(TEMPLATE.read_text(encoding="utf-8"), cases, delivery, **comparison(cases),
                   ALT_SUITE=score(counts[alternate]), ALT_EXTRA=score(counts[negative]),
                   FIX_SUITE=score(original), FIX_EXTRA=score(counts[fixed]),
                   VERSION=preview.VERSION, REVISION=preview.CONTROLLER[:7], SOURCE=download.TITLE + "-source.zip")
    return html, counts


def verify(write=False):
    import check_release12 as preview
    html, counts = render(preview.records())
    if write:
        PAGE.write_text(html, encoding="utf-8", newline="\n")
    require(PAGE.read_bytes() == html.encode("utf-8"), "Checkout comparison differs from the evidence")
    return counts
