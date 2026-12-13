import os
import tempfile

# Configure before the app is imported.
_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["WORKER_ENABLED"] = "false"
os.environ["SEED_DEMO_DATA"] = "false"
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["DEEPSEEK_API_KEY"] = ""  # never call real paid APIs from tests

import pytest  # noqa: E402

from app import db as db_mod  # noqa: E402
from app import models  # noqa: E402,F401 - registers every table before create_all
from app.config import get_settings  # noqa: E402
from app.db import Base  # noqa: E402
from app.providers import set_override  # noqa: E402
from app.providers.mock import MockProvider  # noqa: E402

get_settings.cache_clear()


@pytest.fixture(autouse=True)
def fresh_db():
    db_mod.configure(os.environ["DATABASE_URL"])
    Base.metadata.drop_all(db_mod.engine())
    Base.metadata.create_all(db_mod.engine())
    from app.db import session_scope
    from app.seed.base import seed_base

    with session_scope() as s:
        seed_base(s)
    yield


@pytest.fixture
def mock_provider():
    """Answers every agent with the reference answer for the numeric task MR-02 (3)."""
    p = MockProvider(lambda req: "Reasoning done.\nFINAL ANSWER: 3")
    set_override("lmstudio", p)
    yield p
    set_override("lmstudio", None)


@pytest.fixture
def client(mock_provider):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c
