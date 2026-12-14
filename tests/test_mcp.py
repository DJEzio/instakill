"""Week 10: the MCP server, through the in-memory mcp.Client, with fake services (no network, no model)."""
import asyncio
import sqlite3
from datetime import datetime

import pytest
from mcp import Client

from app import moderation
from app.domain.models import Post
from app.llm import LLMUnavailable
from app.mcp_server import Backend, build_server, security_settings

EXPECTED = {"search_posts": True, "get_feed": True, "funnyfy": True, "check_spam": True, "create_post": False}
NOW = datetime(2026, 11, 1, 12, 0, 0)


class FakeServices:
    """Records every call; returns tiny canned answers."""

    def __init__(self):
        self.calls = []

    def search_posts(self, query, k):
        self.calls.append(("search_posts", query, k))
        return [(Post(id=7, user_id=2, content="cheap street food #food", created_at=NOW), 0.83)]

    def get_feed(self, user_id, limit, strategy="for_you"):
        self.calls.append(("get_feed", user_id, limit, strategy))
        return [(Post(id=3, user_id=4, content="a post", created_at=NOW), 1.5)]

    def create_post(self, user_id, content, spam_filter=None):
        self.calls.append(("create_post", user_id, content))
        return Post(id=99, user_id=user_id, content=content, created_at=NOW, spam_status="ok")

    def funnyfy(self, text, client):
        self.calls.append(("funnyfy", text))
        return {"original": text, "rewritten": text + " (funnier)", "style": "pun", "model": "fake"}


def fake_backend(fake, **overrides):
    parts = dict(search_posts=fake.search_posts, get_feed=fake.get_feed, create_post=fake.create_post,
                 funnyfy=fake.funnyfy, llm_client=lambda: object(), spam_filter=lambda: None,
                 classifier_filter=lambda: None, llm_filter=lambda: None)
    return Backend(**{**parts, **overrides})


def run(server, coro_fn):
    async def go():
        async with Client(server) as client:
            return await coro_fn(client)
    return asyncio.run(go())


@pytest.fixture()
def demo_user(monkeypatch):
    monkeypatch.setenv("MCP_USER_ID", "5")
    monkeypatch.delenv("MCP_ALLOWED_HOSTS", raising=False)


def test_exactly_five_tools_with_the_right_read_only_hints():
    tools = run(build_server(fake_backend(FakeServices())), lambda c: c.list_tools()).tools
    assert {t.name: t.annotations.read_only_hint for t in tools} == EXPECTED
    assert all(t.description and len(t.description) > 30 for t in tools), "every tool needs a clear docstring"


def test_no_tool_takes_a_user_id():
    for tool in run(build_server(fake_backend(FakeServices())), lambda c: c.list_tools()).tools:
        names = {name.lower() for name in tool.input_schema.get("properties", {})}
        assert not any("user" in name for name in names), (tool.name, names)


def test_arguments_are_validated_and_limited():
    tools = {t.name: t.input_schema["properties"] for t in run(build_server(fake_backend(FakeServices())),
                                                                lambda c: c.list_tools()).tools}
    assert tools["search_posts"]["limit"]["maximum"] == 50 and tools["search_posts"]["query"]["maxLength"] == 200
    assert tools["get_feed"]["strategy"]["enum"] == ["for_you", "chronological", "learned"]
    assert tools["create_post"]["content"]["maxLength"] == 500 and tools["funnyfy"]["text"]["minLength"] == 1
    fake = FakeServices()
    server = build_server(fake_backend(fake))
    for name, args in [("search_posts", {"query": "x", "limit": 500}), ("get_feed", {"strategy": "random"}),
                       ("create_post", {"content": "x" * 501}), ("create_post", {"content": "   "}),
                       ("funnyfy", {"text": ""})]:
        result = run(server, lambda c: c.call_tool(name, args))
        assert result.is_error, (name, args)
    assert fake.calls == [], "an invalid argument never reaches the services"


def test_create_post_saves_for_the_demo_user(demo_user):
    fake = FakeServices()
    result = run(build_server(fake_backend(fake)), lambda c: c.call_tool("create_post", {"content": " hello #mcp "}))
    assert not result.is_error and result.structured_content["author_id"] == 5
    assert fake.calls == [("create_post", 5, "hello #mcp")]


def test_create_post_really_stores_it_with_spam_status(seeded_db, monkeypatch):
    monkeypatch.setenv("MCP_USER_ID", "2")

    class Flag:
        name = "fake"

        def check(self, text):
            return moderation.Verdict(is_spam="buy" in text.lower())

    server = build_server(Backend(spam_filter=lambda: Flag()))
    result = run(server, lambda c: c.call_tool("create_post", {"content": "BUY followers now"}))
    post = result.structured_content
    assert not result.is_error and post["spam_status"] == "spam"
    row = sqlite3.connect(seeded_db).execute("SELECT user_id, content, spam_status FROM post WHERE id = ?",
                                             (post["post_id"],)).fetchone()
    assert row == (2, "BUY followers now", "spam")


def test_read_tools_use_the_demo_user_and_the_same_services(demo_user):
    fake = FakeServices()
    server = build_server(fake_backend(fake))
    feed = run(server, lambda c: c.call_tool("get_feed", {"strategy": "learned", "limit": 3}))
    found = run(server, lambda c: c.call_tool("search_posts", {"query": "cheap food", "limit": 2}))
    assert feed.structured_content["posts"][0]["post_id"] == 3 and found.structured_content["posts"][0]["score"] == 0.83
    assert fake.calls == [("get_feed", 5, 3, "learned"), ("search_posts", "cheap food", 2)]


def test_funnyfy_with_the_llm_unavailable_is_a_clean_tool_error(demo_user):
    def down(text, client):
        raise LLMUnavailable("connection refused to http://127.0.0.1:1234 (internal detail)")

    result = run(build_server(fake_backend(FakeServices(), funnyfy=down)),
                 lambda c: c.call_tool("funnyfy", {"text": "make me laugh"}))
    message = result.content[0].text
    assert result.is_error and "unavailable" in message
    assert "127.0.0.1" not in message and "Traceback" not in message


def test_check_spam_saves_nothing_and_survives_a_failing_filter(seeded_db):
    class Down:
        name = "llm"

        def check(self, text):
            raise moderation.FilterError("down")

    class Classifier:
        name = "classifier"

        def check(self, text):
            return moderation.Verdict(is_spam=True, probability=0.99)

    count = lambda: sqlite3.connect(seeded_db).execute("SELECT COUNT(*) FROM post").fetchone()[0]
    before = count()
    result = run(build_server(Backend(classifier_filter=lambda: Classifier(), llm_filter=lambda: Down())),
                 lambda c: c.call_tool("check_spam", {"text": "free iPhone"}))
    body = result.structured_content
    assert body["classifier"]["verdict"]["is_spam"] is True and body["llm"]["verdict"] is None
    assert count() == before


def test_missing_demo_user_is_a_tool_error(monkeypatch):
    monkeypatch.delenv("MCP_USER_ID", raising=False)
    result = run(build_server(fake_backend(FakeServices())), lambda c: c.call_tool("get_feed", {}))
    assert result.is_error and "MCP_USER_ID" in result.content[0].text


def test_allowed_hosts_keep_localhost(monkeypatch):
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "https://abc123.ngrok-free.app/, other.example")
    hosts = security_settings().allowed_hosts
    assert {"localhost:*", "127.0.0.1:*"} <= set(hosts)
    assert "abc123.ngrok-free.app" in hosts and "other.example" in hosts
