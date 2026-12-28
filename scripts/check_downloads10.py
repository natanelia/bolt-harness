#!/usr/bin/env python3
"""Replay the alpha.10 app installation evidence. With --dist, also check each download in place."""
import check_release10 as gate
from download_replay import Review, apps

NOTES = gate.LAB / "downloads"
# The cut predates the paced terminal study. Retain its original selection
# even when later studies add evidence for the same executable.
CUT = "8193a95fa174e6fc430ff04dd3d56472734e36452c61ee731c30dcc57aa30171"
MANIFEST = "3d14ff1b05ca7c03dea99c79708c207cf6b1267b381bf99fc91bd08fa98b9673"
LAUNCH = "0ad42cfa14363b82abe2ddd38c08e539f3f94ab709cf2a52330a04076252d017"

review = Review(gate, CUT, MANIFEST, LAUNCH)
audit = review.audit
receipts = review.receipts

if __name__ == "__main__":
    review.main(__doc__)
