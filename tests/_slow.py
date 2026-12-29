"""Marker for tests too slow for the local pre-push gate.

``tools/build_runner.py`` sets ``RANGEKIT_FAST_GATE=1`` while it runs the test stage of
the pre-push gate, so tests decorated with ``@slow`` are skipped there. GitHub CI runs
``unittest discover`` directly and always runs them. To run everything locally, use
``RANGEKIT_FAST_GATE=0`` (or run ``python -m unittest discover -s tests`` yourself).
"""

import os
import unittest

slow = unittest.skipIf(
    os.environ.get("RANGEKIT_FAST_GATE") == "1",
    "slow test: skipped by the local pre-push gate, run by GitHub CI",
)