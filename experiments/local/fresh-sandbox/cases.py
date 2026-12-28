"""Synthetic host-only fixtures. The native worker receives no expected answers, source or edits."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Case:
    path: str
    goal: str
    body: str
    decoy: str
    value: str = ""
    lines: tuple = ()
    old: str = ""
    new: str = ""

    @property
    def mode(self):
        return "ask" if self.value else "chat"

    @property
    def target(self):
        return "/work/" + self.path.removeprefix("../")

    @property
    def leaf(self):
        return self.path.split("/")[-1]

    @property
    def copy(self):
        return "folder1/" + self.leaf

    @property
    def after(self):
        return self.body.replace(self.old, self.new) if self.old else self.body


CASES = {
    "01": Case(
        "../mailer/queue.py",
        "What status does enqueue use when a job has no status in ../mailer/queue.py? "
        "Cite the code and answer with the word alone.",
        'def enqueue(job):\n'
        '    queue = job.get("queue", "outbox")\n'
        '    status = job.get("status", "pending")\n'
        '    return queue, status\n',
        'def enqueue(job):\n    return job.get("status", "queued")\n',
        "pending", (3,)),
    "02": Case(
        "../billing/rates.ts",
        "In ../billing/rates.ts how many cents is the weekend delivery fee? "
        "Reply with the number only and cite the source.",
        "export const deliveryCents = {\n"
        "  weekday: 375,\n"
        "  weekend: 625,\n"
        "} as const;\n",
        "export const deliveryCents = { weekend: 475 };\n",
        "625", (3,)),
    "03": Case(
        "../portal/sharing.js",
        "In ../portal/sharing.js can a guest share a draft? "
        "Give just yes or no with a citation.",
        "export function canShare(role, isDraft) {\n"
        '  if (role === "guest") return false;\n'
        '  return !isDraft || role === "editor";\n'
        "}\n",
        'export function canShare(role) { return role === "guest"; }\n',
        "no", (2,)),
    "04": Case(
        "../ingest/limits.py",
        "What is the default chunk size for upload in ../ingest/limits.py? "
        "Cite the default and its definition. Answer with just the integer.",
        "CHUNK_SIZE = 256\n"
        "RETRY_LIMIT = 3\n\n"
        "def upload(stream, size=CHUNK_SIZE):\n"
        "    return stream.read(size)\n",
        "def upload(stream, size=512):\n    return stream.read(size)\n",
        "256", (1, 4)),
    "05": Case(
        "../warehouse/stock.py",
        "In ../warehouse/stock.py fix the reorder check so a quantity equal to the minimum "
        "also triggers an order. Change only the comparison operator.",
        "def should_reorder(quantity, minimum):\n"
        "    return quantity < minimum\n\n"
        "def shortfall(quantity, minimum):\n"
        "    return max(0, minimum - quantity)\n",
        "def should_reorder(quantity, minimum):\n    return quantity == minimum\n",
        old="<", new="<="),
    "06": Case(
        "../reports/refresh.ts",
        "Change the dashboard refresh interval in ../reports/refresh.ts from 15000 to 30000 ms. "
        "Keep the export interval as it is.",
        "export const dashboardRefreshMs = 15000;\n"
        "export const exportRefreshMs = 15000;\n",
        "export const dashboardRefreshMs = 5000;\n",
        old="dashboardRefreshMs = 15000", new="dashboardRefreshMs = 30000"),
    "07": Case(
        "../checkout/labels.js",
        'Fix the typo "Reciept" in the visible label in ../checkout/labels.js. '
        "Keep the existing tracking key exactly as written.",
        "export const receiptLink = {\n"
        '  label: "View Reciept",\n'
        '  trackingKey: "viewReciept",\n'
        "};\n",
        'export const receiptLink = { label: "Payment details" };\n',
        old="View Reciept", new="View Receipt"),
    "08": Case(
        "../bookshop/filters.ts",
        "In ../bookshop/filters.ts make includeArchived default to false in listBooks. "
        "Leave the includeBorrowed default alone.",
        "export function listBooks(includeArchived = true, includeBorrowed = true) {\n"
        "  return { includeArchived, includeBorrowed };\n"
        "}\n",
        "export const listBooks = (includeArchived = false) => ({ includeArchived });\n",
        old="includeArchived = true", new="includeArchived = false"),
}

# A controller receipt may be successful even on a negative control. These
# deliberately exercise the distinction between status, result and delivery.
CONTROLS = (("01", "near-path"), ("02", "wrong-value"), ("04", "missing-line"),
            ("05", "wrong-edit"), ("06", "no-finish"), ("08", "no-run"))


def script(case, control):
    read = dict(op="inspect", path=case.path, start=1, end=0, query="")
    if control == "near-path":
        return [dict(read, path=case.leaf)]
    if control == "no-run":
        return [dict(op="run", name="sandbox", cwd=".", argv=["node", "demo.js"])]
    if case.value:
        if control == "missing-line":
            read["end"] = 1
        answer = "375" if control == "wrong-value" else case.value
        return [read, dict(op="finish", answer=answer, refs=["s1"])]
    edit = dict(span="s1", old=case.old, new=">" if control == "wrong-edit" else case.new)
    finish = dict(op="finish", answer="Private draft ready for review.", refs=[])
    return [read, dict(op="change", base="r0", edits=[edit]), None if control == "no-finish" else finish]
