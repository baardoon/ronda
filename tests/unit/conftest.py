import asyncio

import pytest
from helpers import make_hosts

from app.config import load_settings
from app.engine import Engine


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """No test asks the real servers."""
    def nothing(url):
        raise OSError("not in the tests")
    monkeypatch.setattr("app.releases.latest", lambda url: "0.0.1")
    monkeypatch.setattr("app.advisories.fetch", nothing)


@pytest.fixture
def start(tmp_path):
    """Run an engine to the end and return it."""
    def go(hosts, steps, provider=None, engine=None, listener=None, **settings):
        if engine is None:
            hosts = make_hosts(*hosts) if isinstance(hosts[0], str) else hosts
            engine = Engine.start(load_settings(data_dir=str(tmp_path), **settings), hosts,
                                  run_step=steps, provider=provider)
        steps.engine = engine
        engine.events = []
        engine.run.listeners.append(lambda event, state: engine.events.append(event))
        if listener:
            engine.run.listeners.append(listener)
        asyncio.run(engine.execute())
        return engine
    return go
