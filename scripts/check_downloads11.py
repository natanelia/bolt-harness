#!/usr/bin/env python3
"""Validate alpha.11 download receipts and optionally check the actual download bytes."""
import check_release11 as gate
from download_replay import Review

NOTES = gate.LAB / "downloads"
CUT = "41b30fb0a48743b62f8c0b6b3debafd18de0ecba3fce6541501fcb5c4cac0ea4"
MANIFEST = "7ad680d9b3e09a49a5762e412325c49ba6c953b73f82f249c00d916085ad3f36"
LAUNCH = "db2898933825d55292ccff90d76e5046ea8efd1d24fc3504d0d0e883c701eefc"

review = Review(gate, CUT, MANIFEST, LAUNCH)
audit = review.audit
receipts = review.receipts

if __name__ == "__main__":
    review.main(__doc__)
