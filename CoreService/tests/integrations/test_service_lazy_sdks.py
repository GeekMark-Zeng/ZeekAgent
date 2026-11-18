"""An unused provider SDK must not prevent the local service becoming ready."""

import json
import os
import subprocess
import sys


def test_service_health_is_available_before_optional_provider_sdks_are_loaded(tmp_path):
    script = r"""
import asyncio, importlib.abc, json, pathlib, sys
class UnavailableSDK(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        providers = {
            'openai', 'anthropic', 'langchain_openai', 'langchain_anthropic', 'langchain_tavily',
        }
        if fullname.split('.')[0] in providers:
            raise ImportError('Unused provider SDK must load only when requested: '+fullname)
sys.meta_path.insert(0, UnavailableSDK())
import httpx
from zeekagent.config import AppSettings
from zeekagent.modules.service.api.app import create_app
async def run():
    app=create_app(AppSettings(data_dir=pathlib.Path(sys.argv[1])), start_executor=False)
    async with app.router.lifespan_context(app):
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url='http://127.0.0.1:8765')
        async with client:
            print(json.dumps({'status':(await client.get('/api/v1/health')).status_code}))
asyncio.run(run())
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path / "data")],
        capture_output=True,
        text=True,
        timeout=30,
        env={**os.environ, "ZEEK_USER_HOME": str(tmp_path / "home")},
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["status"] == 200
