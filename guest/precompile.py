"""Materialize bytecode for the immutable driver's imports at image build time."""
import json
import os
import resource
import sys

if sys.argv[2] == "1":
    # Compile the closed set of stdlib imports used by the protected adapter.
    # This does not import unittest into a worker or change project resolution.
    import unittest

# Capture before importing build-only utilities. All paths belong to the
# Python installation in the trusted image. Candidate source is never cached.
paths = sorted(
    {m.__file__ for m in sys.modules.copy().values()
     if getattr(m, "__file__", "").startswith("/usr/lib/python3.12/")
     and m.__file__.endswith(".py")}
)
import py_compile

for path in paths:
    source = sys.argv[1] + path
    os.utime(source, (1700000000, 1700000000))
    py_compile.compile(source, dfile=path, doraise=True,
                       invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP)
print("Driver modules compiled", len(paths))
