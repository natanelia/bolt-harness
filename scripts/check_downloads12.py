#!/usr/bin/env python3
"""Validate alpha.12 download receipts and optionally check the actual download bytes."""
import check_release12 as gate
from download_replay import Review

NOTES = gate.LAB / "downloads"
CUT = "b0d1de252bb1d1064a6f5eb12c02bf97f0eee2b425f58245b0e5c2d12ba7de80"
MANIFEST = "b5b4a00297e5b17f92169cf98580d10de479167047fec4dc9a63327b51f3c984"
LAUNCH = "0208a54c0740873dc79f4c560d1159b962219bff2fc4660b4631d5a1316a084c"

LOCAL = ("Bolt-Local-0.3.0-alpha.12-linux-x86_64.tar.gz",
         "ab128a6ba0265574a6cb34034480abfe5083cf93513e82c4d84f9bcccc51b403")

review = Review(gate, CUT, MANIFEST, LAUNCH, LOCAL)
audit = review.audit
receipts = review.receipts

if __name__ == "__main__":
    review.main(__doc__)
