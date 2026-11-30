"""Pin the test process to the association profile.

WHY. `packages.privacy.thresholds` reads PORTAL_DISCLOSURE_PROFILE at IMPORT
time, so whatever happens to be exported in the developer's shell decides what
K_CELL means for the whole suite. Anyone who had sourced .env.portal to run the
ETL — which is the documented way to run it — then saw 22 failures in tests they
had not touched.

Those failures were not false alarms about broken code, but they were also not
findings. Almost every disclosure test asserts a property of the ASSOCIATION
profile: that a sub-k cell is withheld, that a zero is indistinguishable from a
small count, that a one-person day leaves no trace. Under `research` those
controls are deliberately off, so the assertions describe a machine that was
asked not to exist. A red suite that means "you have the wrong variable set" is
worse than useless: it trains the reader to ignore red.

So the profile is a property of the TEST, never of the ambient shell.

  * The default here is `association`, because that is the product a third party
    receives and the profile whose guarantees are worth defending in CI.
  * Tests that need `research` already get it explicitly and are unaffected:
    tests/privacy/test_profiles.py spawns a fresh interpreter per case with the
    variable set, precisely because import-time reads cannot be monkeypatched.
  * Live-API tests read the profile from the SERVER (tests/api/_live.py), not
    from this process, so pinning here does not make them lie about a running
    research build. test_key_set_oracle skips explicitly when the two differ.

Set PORTAL_TEST_PROFILE to override, for the rare case of running the whole
suite against a research deployment on purpose.
"""
from __future__ import annotations

import importlib
import os
import sys

_WANTED = os.environ.get("PORTAL_TEST_PROFILE", "association")

if os.environ.get("PORTAL_DISCLOSURE_PROFILE") != _WANTED:
    os.environ["PORTAL_DISCLOSURE_PROFILE"] = _WANTED
    # A plugin or an earlier conftest may already have imported the module, in
    # which case the constants are bound and setting the variable achieves
    # nothing. Drop it and let the next import re-derive them. Modules that did
    # `from ... import K_CELL` before this point would still hold the old value,
    # which is why this runs in the ROOT conftest: pytest imports it before any
    # test module, so there is nothing holding a stale binding yet.
    for _name in [m for m in sys.modules
                  if m.startswith("packages.privacy")]:
        del sys.modules[_name]

import packages.privacy.thresholds as _t  # noqa: E402

assert _t.PROFILE == _WANTED, (
    f"conftest failed to pin the disclosure profile: wanted {_WANTED!r}, "
    f"thresholds reports {_t.PROFILE!r}. Something imported it first.")
