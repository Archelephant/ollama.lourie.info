import os

import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, send_from_directory

load_dotenv()

app = Flask(__name__)

# Fallback for the internal Docker network; OLLAMA_BASE overrides it.
DEFAULT_OLLAMA_BASE = "http://ollama:8001"
DEFAULT_TIMEOUT = 10


def _ollama_base():
    """Base URL of the Ollama server, configurable via OLLAMA_BASE."""
    return os.environ.get("OLLAMA_BASE", DEFAULT_OLLAMA_BASE).rstrip("/")


def _request_timeout():
    """Request timeout in seconds, configurable via REQUEST_TIMEOUT."""
    raw = os.environ.get("REQUEST_TIMEOUT")
    if raw is None:
        return DEFAULT_TIMEOUT
    try:
        timeout = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT
    return timeout if timeout > 0 else DEFAULT_TIMEOUT


def _headers():
    """Build request headers, omitting Authorization when no key is configured."""
    api_key = os.environ.get("OLLAMA_API_KEY")
    if not api_key:
        return {}
    return {"Authorization": f"Bearer {api_key}"}


def _fetch(path):
    """Fetch JSON from Ollama.

    Returns a tuple ``(data, error)``. On success ``error`` is ``None``;
    on failure ``data`` is ``None`` and ``error`` is ``(message, status)``.
    """
    url = f"{_ollama_base()}{path}"
    try:
        response = requests.get(
            url, headers=_headers(), timeout=_request_timeout()
        )
        response.raise_for_status()
        return response.json(), None
    except requests.Timeout:
        app.logger.warning("Ollama request to %s timed out", path)
        return None, ("Ollama request timed out", 504)
    except requests.ConnectionError:
        app.logger.warning("Cannot connect to Ollama at %s", url)
        return None, ("Cannot reach Ollama server", 502)
    except ValueError:
        # Includes requests.exceptions.JSONDecodeError.
        app.logger.warning("Ollama returned invalid JSON for %s", path)
        return None, ("Invalid response from Ollama", 502)
    except requests.RequestException as exc:
        app.logger.warning("Ollama request to %s failed: %s", path, exc)
        return None, ("Ollama request failed", 502)


def _proxy(path):
    data, error = _fetch(path)
    if error is not None:
        message, status = error
        return jsonify({"error": message}), status
    return jsonify(data)


@app.route("/")
def index():
    """Serve the status page when running locally (nginx does this in prod)."""
    return send_from_directory(app.root_path, "index.html")


@app.route("/api/models")
def models():
    return _proxy("/api/tags")


@app.route("/api/memory")
def memory():
    return _proxy("/api/ps")


if __name__ == "__main__":
    try:
        port = int(os.environ.get("PORT", "5000"))
    except ValueError:
        port = 5000
    app.run(host="0.0.0.0", port=port)
