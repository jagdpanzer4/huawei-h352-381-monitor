import asyncio

import pytest
from fastapi.testclient import TestClient

from huawei_monitor.api import create_app
from huawei_monitor.config import Settings
from huawei_monitor.db import Database


API_TOKEN = "test-api-token-with-at-least-thirty-two-characters"
MODEM_PASSWORD = "test-modem-password"


class IdleMonitor:
    def __init__(self) -> None:
        self.health_state = "healthy"
        self.started = False
        self.running = False
        self.stopped = False

    async def initialize(self) -> None:
        self.started = True

    async def run(self) -> None:
        self.running = True
        try:
            await asyncio.Event().wait()
        finally:
            self.stopped = True


@pytest.fixture
def api_client(tmp_path):
    database = Database(tmp_path / "api-test.db", retention_days=90)
    settings = Settings(
        api_token=API_TOKEN,
        modem_password=MODEM_PASSWORD,
        database_path=database.path,
    )
    monitor = IdleMonitor()
    app = create_app(settings=settings, database=database, monitor=monitor)
    asyncio.run(database.initialize())

    with TestClient(app) as client:
        yield client, database, monitor


@pytest.fixture
def auth_headers():
    return {"Authorization": f"Bearer {API_TOKEN}"}
