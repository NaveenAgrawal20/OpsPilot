"""Protocol-level test; runs once the MCP SDK is installed locally."""

import asyncio
import os
import socket
import subprocess
import sys
import time
import pytest

pytest.importorskip("mcp")
from mcp import Client
from app import mcp_client
from app.mcp_server import mcp


def test_mcp_tool_is_discoverable_and_can_search():
    async def check():
        async with Client(mcp) as client:
            tools = await client.list_tools()
            names = {tool.name for tool in tools.tools}
            assert {"search_runbooks", "create_ticket"} <= names
            response = await client.call_tool("search_runbooks", {"query": "OOMKilled memory"})
            assert not response.is_error
            assert response.structured_content is not None

    asyncio.run(check())


def test_search_client_uses_mcp_protocol_and_returns_passages(monkeypatch):
    monkeypatch.setattr(mcp_client, "Client", lambda *_args, **_kwargs: Client(mcp))
    passages = asyncio.run(mcp_client.search_runbooks("OOMKilled memory"))
    assert passages and "kubernetes.io" in passages[0]["url"]


def test_mcp_rejects_unapproved_ticket(tmp_path, monkeypatch):
    from app.tickets import prepare_draft
    monkeypatch.setenv("OPSPILOT_DB", str(tmp_path / "mcp.db"))
    draft_id = prepare_draft("Pod restarts", "Container is OOMKilled")["draft_id"]

    async def check():
        async with Client(mcp) as client:
            result = await client.call_tool("create_ticket", {"draft_id": draft_id})
            assert result.is_error

    asyncio.run(check())


def test_search_client_rejects_malformed_result(monkeypatch):
    from types import SimpleNamespace

    class BadClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def call_tool(self, *_args, **_kwargs):
            return SimpleNamespace(is_error=False, structured_content={"result": "wrong"})

    monkeypatch.setattr(mcp_client, "Client", lambda *_args, **_kwargs: BadClient())
    with pytest.raises(RuntimeError, match="invalid passages"):
        asyncio.run(mcp_client.search_runbooks("memory"))


def test_separate_http_server_search_and_ticket_approval(tmp_path, monkeypatch):
    """Exercise the same Streamable HTTP boundary used by the running API."""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    db_path = tmp_path / "http-mcp.db"
    env = {**os.environ, "OPSPILOT_DB": str(db_path)}
    process = subprocess.Popen(
        [sys.executable, "-c", "from app.mcp_server import mcp; "
         f"mcp.run(transport='streamable-http', host='127.0.0.1', port={port})"],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise AssertionError("MCP HTTP server exited during startup")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.05)
        else:
            raise AssertionError("MCP HTTP server did not start")

        url = f"http://127.0.0.1:{port}/mcp"
        monkeypatch.setenv("MCP_URL", url)
        monkeypatch.setenv("OPSPILOT_DB", str(db_path))

        async def check():
            async with Client(url) as client:
                names = {tool.name for tool in (await client.list_tools()).tools}
                assert {"search_runbooks", "create_ticket"} <= names
                passages = await mcp_client.search_runbooks("OOMKilled memory")
                assert passages and "kubernetes.io" in passages[0]["url"]

                from app.tickets import approve_draft, list_tickets, prepare_draft
                draft_id = prepare_draft("Pod restarts", "OOMKilled memory")["draft_id"]
                denied = await client.call_tool("create_ticket", {"draft_id": draft_id})
                assert denied.is_error
                approve_draft(draft_id)
                first = await client.call_tool("create_ticket", {"draft_id": draft_id})
                retry = await client.call_tool("create_ticket", {"draft_id": draft_id})
                assert not first.is_error and first.structured_content == retry.structured_content
                assert len([ticket for ticket in list_tickets() if ticket["draft_id"] == draft_id]) == 1

        asyncio.run(check())
    finally:
        process.terminate()
        process.wait(timeout=5)
