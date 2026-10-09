"""Exercise import-time FastAPI dependency wiring in a fresh interpreter."""

import os
from pathlib import Path
import subprocess
import sys


def test_server_app_loads_with_commercial_routes(tmp_path):
    env = {
        **os.environ,
        "DEEPTUTOR_HOME": str(tmp_path),
        "DEEPTUTOR_COMMERCIAL_DB": str(tmp_path / "commercial.db"),
        "DEEPTUTOR_COMMERCIAL_JWT_SECRET": "commercial-startup-test-only",
    }
    result = subprocess.run(
        [sys.executable, "-c", """
import uvicorn
from fastapi.testclient import TestClient
from deeptutor.commercial.router import router, require_client, require_organization

config = uvicorn.Config('deeptutor.api.main:app', log_level='error')
config.load_app()
from deeptutor.api.main import app

expected = {
    '/api/v1/commercial/organization/dashboard',
    '/api/v1/commercial/organization/ledger',
    '/api/v1/commercial/client/dashboard',
}
assert require_organization.__defaults__[0].dependency is require_client
client = TestClient(app)
for path in expected:
    response = client.get(path)
    assert response.status_code == 401, (path, response.status_code, response.text)
print('Application loaded; organization and campus routes reject unauthenticated requests')
"""],
        cwd=Path(__file__).resolve().parents[2],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr
