import contextlib
import os
import unittest
from pathlib import Path

import requests

import app as app_module


ENV_FILE = Path(__file__).with_name(".env")


def load_env(path=ENV_FILE):
    """Minimal .env loader (KEY=value, optional quotes, # comments)."""
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key, value)


@contextlib.contextmanager
def env(**values):
    """Temporarily set (or remove, when value is None) environment variables."""
    previous = {key: os.environ.get(key) for key in values}
    for key, value in values.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    try:
        yield
    finally:
        for key, old in previous.items():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old


load_env()


def live_timeout():
    """Timeout for live integration requests; override via OLLAMA_TEST_TIMEOUT."""
    try:
        return float(os.environ.get("OLLAMA_TEST_TIMEOUT", "10"))
    except ValueError:
        return 10.0


class ConfigTests(unittest.TestCase):
    """Pure configuration logic; no network calls."""

    def test_default_base(self):
        with env(OLLAMA_BASE=None):
            self.assertEqual(
                app_module._ollama_base(), app_module.DEFAULT_OLLAMA_BASE
            )

    def test_base_trailing_slash_is_stripped(self):
        with env(OLLAMA_BASE="http://example.test:8001/"):
            self.assertEqual(
                app_module._ollama_base(), "http://example.test:8001"
            )

    def test_headers_with_key(self):
        with env(OLLAMA_API_KEY="secret"):
            self.assertEqual(
                app_module._headers(),
                {"Authorization": "Bearer secret"},
            )

    def test_headers_without_key(self):
        with env(OLLAMA_API_KEY=None):
            self.assertEqual(app_module._headers(), {})
        with env(OLLAMA_API_KEY=""):
            self.assertEqual(app_module._headers(), {})

    def test_default_timeout(self):
        with env(REQUEST_TIMEOUT=None):
            self.assertEqual(
                app_module._request_timeout(), app_module.DEFAULT_TIMEOUT
            )

    def test_timeout_from_env(self):
        with env(REQUEST_TIMEOUT="7.5"):
            self.assertEqual(app_module._request_timeout(), 7.5)

    def test_query_and_fragment_are_stripped_from_base(self):
        for value in (
            "https://example.test:8001#",
            "https://example.test:8001/#fragment",
            "https://example.test:8001?",
            "https://example.test:8001/?debug=1",
        ):
            with env(OLLAMA_BASE=value):
                self.assertEqual(
                    app_module._ollama_base(), "https://example.test:8001"
                )

    def test_quoted_env_values_are_normalized(self):
        """docker --env-file passes quotes/spaces verbatim."""
        with env(
            OLLAMA_API_KEY='"secret"',
            OLLAMA_BASE='"http://example.test:8001" ',
            REQUEST_TIMEOUT='"7"',
        ):
            self.assertEqual(
                app_module._headers(), {"Authorization": "Bearer secret"}
            )
            self.assertEqual(
                app_module._ollama_base(), "http://example.test:8001"
            )
            self.assertEqual(app_module._request_timeout(), 7.0)

    def test_invalid_timeout_falls_back(self):
        with env(REQUEST_TIMEOUT="soon"):
            self.assertEqual(
                app_module._request_timeout(), app_module.DEFAULT_TIMEOUT
            )

    def test_non_positive_timeout_falls_back(self):
        with env(REQUEST_TIMEOUT="0"):
            self.assertEqual(
                app_module._request_timeout(), app_module.DEFAULT_TIMEOUT
            )


class RoutingTests(unittest.TestCase):
    """Routes that must not depend on the upstream Ollama server."""

    def setUp(self):
        self.client = app_module.app.test_client()

    def test_index_serves_frontend_page(self):
        response = self.client.get("/")
        self.addCleanup(response.close)

        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.content_type)
        self.assertIn("Ollama", response.get_data(as_text=True))

    def test_unknown_route_returns_404(self):
        response = self.client.get("/api/unknown")
        self.assertEqual(response.status_code, 404)

    def test_post_is_not_allowed(self):
        response = self.client.post("/api/models")
        self.assertEqual(response.status_code, 405)


class LiveOllamaTests(unittest.TestCase):
    """Integration tests against the real Ollama configured in .env."""

    @classmethod
    def setUpClass(cls):
        cls.client = app_module.app.test_client()
        cls.base = app_module._ollama_base()
        cls.headers = app_module._headers()

        if not cls.headers:
            raise unittest.SkipTest("OLLAMA_API_KEY is not set in .env")

        try:
            response = requests.get(
                f"{cls.base}/api/tags",
                headers=cls.headers,
                timeout=live_timeout(),
            )
        except (requests.ConnectionError, requests.Timeout) as exc:
            raise unittest.SkipTest(
                f"Ollama at {cls.base} is unavailable: {exc}"
            ) from exc

        if response.status_code != 200:
            raise AssertionError(
                f"Ollama at {cls.base} returned HTTP {response.status_code}"
            )

        cls.tags = response.json()

    def test_direct_ollama_returns_models_list(self):
        self.assertIsInstance(self.tags, dict)
        self.assertIsInstance(self.tags.get("models"), list)
        for model in self.tags["models"]:
            self.assertIn("name", model)

    def test_models_endpoint_proxies_real_ollama(self):
        response = self.client.get("/api/models")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content_type, "application/json")
        self.assertEqual(response.get_json(), self.tags)

    def test_memory_endpoint_proxies_real_ollama(self):
        response = self.client.get("/api/memory")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content_type, "application/json")
        data = response.get_json()
        self.assertIsInstance(data, dict)
        self.assertIsInstance(data.get("models"), list)
        for model in data["models"]:
            self.assertIn("name", model)
            self.assertIn("model", model)
            self.assertIn("size", model)


class ErrorHandlingTests(unittest.TestCase):
    """Error paths exercised with real network calls (no API mocking)."""

    def setUp(self):
        self.client = app_module.app.test_client()

    def test_connection_refused_returns_502_json(self):
        with env(
            OLLAMA_BASE="http://127.0.0.1:1",
            OLLAMA_API_KEY="unused",
            REQUEST_TIMEOUT="2",
        ):
            response = self.client.get("/api/models")

        self.assertEqual(response.status_code, 502)
        self.assertEqual(
            response.get_json(), {"error": "Cannot reach Ollama server"}
        )

    def test_rejected_key_returns_502_json(self):
        with env(OLLAMA_API_KEY="definitely-invalid-key", REQUEST_TIMEOUT="10"):
            response = self.client.get("/api/models")

        self.assertEqual(response.status_code, 502)
        self.assertIn("error", response.get_json())


if __name__ == "__main__":
    unittest.main()
