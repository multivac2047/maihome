"""One app, one embedding index, for the whole rails-service module.

`TestClient` as a context manager runs the lifespan, which is the only place
the index is built. That costs ~3.2s, so it is paid once per session and every
test shares the client — which also means the suite exercises the thing the
service actually claims: that a second request does not rebuild anything.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for p in (str(ROOT), str(ROOT / "apps" / "rails")):
    if p not in sys.path:
        sys.path.insert(0, p)


@pytest.fixture(scope="session")
def client():
    pytest.importorskip("nemoguardrails")
    from fastapi.testclient import TestClient

    from maihome_rails.main import app, service

    with TestClient(app) as c:
        if not service.index_built:
            pytest.skip(
                f"the embedding index did not build ({service.build_error}). "
                "The model is fetched once from HuggingFace and cached; this "
                "skip means no network and no cache, NOT that the service is "
                "healthy.")
        yield c


@pytest.fixture(scope="session")
def service():
    from maihome_rails.main import service as svc
    return svc


def post(client, text, lang="nl", path="text"):
    r = client.post("/rails/decide", json={"text": text, "lang": lang, "path": path})
    assert r.status_code == 200, r.text
    return r.json()
