import json
import os
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def text(name):
    path = ROOT / name
    return path.read_text() if path.exists() else ""


def test_compose_uses_private_binding_persistent_storage_and_local_env():
    result = subprocess.run(
        ["docker", "compose", "config", "--format", "json"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    )
    service = json.loads(result.stdout)["services"]["monitor"]
    port = service["ports"][0]
    assert port["host_ip"] == "127.0.0.1"
    assert port["target"] == 8000
    assert str(port["published"]) == "8000"
    assert any(v["target"] == "/data" and v["type"] == "volume"
               for v in service["volumes"])
    assert service["environment"]["DATABASE_PATH"] == "/data/monitor.db"
    compose = text("compose.yaml")
    assert "${NAS_BIND_ADDRESS:-127.0.0.1}" in compose
    assert "${NAS_PORT:-8000}" in compose
    assert "path: .env" in compose
    assert not any(key in compose for key in ("API_TOKEN=", "MODEM_PASSWORD="))
    assert ".env" in text(".gitignore").splitlines()


def test_runtime_ca_override_mounts_trusted_bundle_for_probes(tmp_path):
    ca_bundle = tmp_path / "trusted-ca.pem"
    ca_bundle.write_text("test certificate")
    result = subprocess.run(
        [
            "docker", "compose", "-f", "compose.yaml", "-f",
            "compose.runtime-ca.yaml", "config", "--format", "json",
        ],
        cwd=ROOT,
        env={**os.environ, "RUNTIME_CA_FILE": str(ca_bundle)},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    service = json.loads(result.stdout)["services"]["monitor"]
    assert service["environment"]["SSL_CERT_FILE"] == "/run/certs/runtime-ca.pem"
    mount = next(
        volume for volume in service["volumes"]
        if volume["target"] == "/run/certs/runtime-ca.pem"
    )
    assert mount["source"] == str(ca_bundle)
    assert mount["read_only"] is True


def test_example_env_contains_only_empty_credentials_and_two_https_probes():
    lines = dict(line.split("=", 1) for line in text(".env.example").splitlines()
                 if line and not line.startswith("#"))
    assert lines["API_TOKEN"] == lines["MODEM_PASSWORD"] == lines["MODEM_USERNAME"] == ""
    urls = json.loads(lines["PROBE_URLS"])
    assert len(urls) == 2 and all(url.startswith("https://") for url in urls)
    assert urls[0].split("/")[2] != urls[1].split("/")[2]
    assert lines["NAS_BIND_ADDRESS"] == "127.0.0.1"
    assert lines["DATABASE_PATH"] == "/data/monitor.db"


def test_image_is_locked_non_root_and_excludes_private_data():
    dockerfile = text("Dockerfile")
    for requirement in ("node:22", "python:3.12", "uv export", "--locked",
                        "--no-dev", "--require-hashes", "pip", "USER ",
                        "frontend/dist", "/data", "PYTHONPATH=/app/src"):
        assert requirement in dockerfile
    assert text("uv.lock")
    ignore = text(".dockerignore").splitlines()
    for pattern in (".env", "*.db", "*.sqlite", "*.sqlite3", "data", "node_modules"):
        assert pattern in ignore


def test_documentation_covers_safe_read_only_diagnostics():
    guide = text("docs/ai-diagnostics.md").lower()
    for term in ("/openapi.json", "bearer", "/api/v1/status", "/api/v1/samples",
                 "/api/v1/probes", "/api/v1/incidents", "/api/v1/summary",
                 "/api/v1/export.csv", "retention_days", "probe_interval_seconds",
                 "start", "end", "utc", "limit", "offset", "dbm", "db",
                 "missing", "correlation", "read-only", "relay", "probe_name",
                 "timestamp", "success", "error"):
        assert term in guide
    readme = text("README.md").lower()
    for term in ("not been verified", "check_modem", ".env", "nas_bind_address",
                 "127.0.0.1", "90 days", "backup", "token", "/api/v1/probes"):
        assert term in readme


def test_container_entrypoint_listens_without_access_logs():
    dockerfile = text("Dockerfile")
    assert '"--host", "0.0.0.0"' in dockerfile
    assert '"--no-access-log"' in dockerfile


def test_build_can_trust_enterprise_ca_without_baking_it_into_image():
    dockerfile = text("Dockerfile")
    assert dockerfile.count("--mount=type=secret,id=build_ca") == 2
    assert "NODE_EXTRA_CA_CERTS=/run/secrets/build_ca" in dockerfile
    assert "--cert /run/secrets/build_ca" in dockerfile
    assert "--require-hashes" in dockerfile
    assert "SSL_CERT_FILE=/run/secrets/build_ca" not in dockerfile
    assert "--system-certs" not in dockerfile
