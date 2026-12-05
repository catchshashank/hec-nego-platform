import os
import tempfile

import pytest

_tmp = tempfile.mkdtemp()
os.environ.setdefault("NEGO_DATABASE_URL", f"sqlite:///{_tmp}/test.db")
os.environ["NEGO_SERVICE_TOKEN"] = "test-token"
os.environ["NEGO_COMPLETION_REDIRECT_URL"] = "https://example.qualtrics.com/jfe/form/SV_x"

from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402

AGENT = {"X-Service-Token": "test-token"}


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        for role in ("buyer", "seller"):
            r = c.put(
                f"/v1/agent/designs/zs-{role}-v0",
                headers=AGENT,
                json={"id": f"zs-{role}-v0", "agent_role": role, "version": "0",
                      "prompt_hash": "abc", "llm_model": "test-model", "quota": 0},
            )
            assert r.status_code == 200
        yield c
