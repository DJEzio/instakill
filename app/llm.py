"""Client for a local, OpenAI-compatible chat completions server (LM Studio or Ollama). Week 9.

Configuration comes from environment variables, read at call time (see README):

    LLM_URL              full URL of the chat completions endpoint
    LLM_MODEL            model name sent to the server
    LLM_TIMEOUT_SECONDS  default 30

Standard library only (urllib): no LLM framework. The client returns the server's JSON as a dict and turns every
network problem (refused, unreachable, timeout, HTTP error, non-JSON body) into LLMUnavailable, so callers never
see a stack trace from the transport.
"""
import json
import os
import socket
import urllib.error
import urllib.request

DEFAULT_URL = "http://localhost:1234/v1/chat/completions"     # LM Studio's default port
DEFAULT_MODEL = "google/gemma-4-e2b"
DEFAULT_TIMEOUT_SECONDS = 30.0


class LLMUnavailable(Exception):
    """The LLM server could not be reached, was too slow, or did not answer with JSON."""


def config() -> dict:
    try:
        timeout = float(os.environ.get("LLM_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS))
    except ValueError:
        timeout = DEFAULT_TIMEOUT_SECONDS
    return {"url": os.environ.get("LLM_URL", DEFAULT_URL), "model": os.environ.get("LLM_MODEL", DEFAULT_MODEL),
            "timeout": timeout}


class LLMClient:
    """`chat(payload) -> dict`. Anything with this method (for example a fake in the tests) can replace it."""

    def __init__(self, url: str | None = None, model: str | None = None, timeout: float | None = None):
        cfg = config()
        self.url = url or cfg["url"]
        self.model = model or cfg["model"]
        self.timeout = timeout if timeout is not None else cfg["timeout"]

    def chat(self, payload: dict) -> dict:
        body = json.dumps({"model": self.model, **payload}).encode("utf-8")
        request = urllib.request.Request(self.url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as error:
            raise LLMUnavailable(f"LLM server at {self.url} unavailable: {error.__class__.__name__}") from None
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise LLMUnavailable(f"LLM server at {self.url} did not answer with JSON") from None


def message_of(response: dict) -> dict:
    """The assistant message of a chat completions response, or {} if the shape is wrong."""
    try:
        message = response["choices"][0]["message"]
        return message if isinstance(message, dict) else {}
    except (KeyError, IndexError, TypeError):
        return {}
