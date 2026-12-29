#!/usr/bin/env python3
"""Compare the alpha.12 checkout repair with a plausible wrong patch in fresh offline guests."""
from pathlib import Path
import archived12
import check_pricing11 as reference
import check_release12 as release
import preview_study
from audit_offline import sha

HERE = Path(__file__).resolve()
# Only the release identity and recorder list change. The grader, inventory
# and controls are exactly the ones used by the preceding release.
_engine = preview_study.isolated(reference, "59c5d9ed2a1ed75252e7d22f305500d3d0d6a46babbf18ac99989e2960ce9185")
_engine.release = release
_engine.__doc__ = __doc__
_reference = _engine.driver
REPAIR, FOLDER, FILES = _engine.REPAIR, _engine.FOLDER, _engine.FILES


def driver(*, archived=False):
    # Only the offline replay may resolve an earlier recorder. Captures
    # always bind the files that actually produced their observations.
    study = _reference(archived=False)
    original = study.reference

    def identify(path, binary):
        summary, trials, patch = original(path, binary)
        if archived:
            summary["wrapper"] = archived12.recorder(Path(reference.__file__))
            summary["handbook"] = reference.historical_recorder(reference.repair.addons.HANDBOOK)
            summary["producer"] = archived12.recorder(Path(reference.repair.__file__))
        recorder = archived12.recorder(HERE) if archived else sha(HERE)
        summary.update(schema="bolt.checkout-boundaries/6", recorder=recorder,
                       loader=sha(Path(preview_study.__file__)))
        return summary, trials, patch

    study.reference = identify
    return study


_engine.driver = driver
capture, replay, audit_report = _engine.capture, _engine.replay, _engine.audit_report

if __name__ == "__main__":
    _engine.main()
