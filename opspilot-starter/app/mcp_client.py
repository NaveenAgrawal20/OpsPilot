"""Call OpsPilot tools through the MCP protocol."""

import os
from mcp import Client


async def execute_ticket_tool(draft_id: str) -> str:
    url = os.getenv("MCP_URL", "http://127.0.0.1:8001/mcp")
    async with Client(url) as client:
        result = await client.call_tool("create_ticket", arguments={"draft_id": draft_id})
        if result.is_error:
            raise RuntimeError(f"MCP tool failed: {result}")
        # Return the raw structured/text result; don't invent a ticket ID.
        return str(result.structured_content or result.content)


async def search_runbooks(query: str) -> list[dict]:
    """Retrieve passages through the separate MCP server, or fail visibly."""
    url = os.getenv("MCP_URL", "http://127.0.0.1:8001/mcp")
    async with Client(url, read_timeout_seconds=10) as client:
        result = await client.call_tool("search_runbooks", arguments={"query": query})
    if result.is_error:
        raise RuntimeError(f"MCP search failed: {result}")
    payload = result.structured_content
    passages = payload.get("result") if isinstance(payload, dict) else None
    if not isinstance(passages, list) or any(
        not isinstance(passage, dict)
        or not all(isinstance(passage.get(key), str) for key in ("title", "url", "text"))
        for passage in passages
    ):
        raise RuntimeError("MCP search returned invalid passages")
    return passages
