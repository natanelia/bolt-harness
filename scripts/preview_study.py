"""Reuse pinned, source-controlled study drivers without mutating older releases."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from package import require, sha
from release_bundle import read


def isolated(module, expected):
    source = Path(module.__file__).resolve(strict=True)
    require(source.parent == Path(__file__).resolve().parent and sha(read(source)) == expected,
            "Review the reference driver before updating the experiment")
    spec = spec_from_file_location("_preview_" + source.stem, source)
    driver = module_from_spec(spec)
    spec.loader.exec_module(driver)
    return driver
