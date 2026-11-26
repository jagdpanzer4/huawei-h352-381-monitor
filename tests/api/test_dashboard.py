import asyncio

from fastapi.testclient import TestClient

from conftest import API_TOKEN, IdleMonitor
from huawei_monitor.api import create_app
from huawei_monitor.config import Settings
from huawei_monitor.db import Database


def test_dashboard_and_assets_are_served_without_shadowing_api(tmp_path):
    static = tmp_path / "dist"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<h1>Dashboard</h1>")
    (static / "assets" / "app.js").write_text("export default 1")
    database = Database(tmp_path / "monitor.db", retention_days=1)
    settings = Settings(api_token=API_TOKEN, database_path=database.path, retention_days=2)
    asyncio.run(database.initialize())
    app = create_app(settings=settings, database=database, monitor=IdleMonitor(), static_dir=static)

    with TestClient(app) as client:
        assert client.get("/").text == "<h1>Dashboard</h1>"
        assert client.get("/assets/app.js").text == "export default 1"
        assert client.get("/docs").status_code == 200
        assert client.get("/api/v1/status").status_code == 401
        status = client.get("/api/v1/status", headers={"Authorization": f"Bearer {API_TOKEN}"})
        assert status.status_code == 200
        assert status.json()["retention_days"] == 1
        assert status.json()["probe_interval_seconds"] == 15
