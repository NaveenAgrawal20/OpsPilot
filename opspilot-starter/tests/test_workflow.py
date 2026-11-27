import asyncio
import pytest
from mcp import Client

from app import workflow
from app import mcp_client
from app.mcp_server import mcp


@pytest.fixture(autouse=True)
def local_mcp_transport(monkeypatch):
    monkeypatch.setattr(mcp_client, "Client", lambda *_args, **_kwargs: Client(mcp))


def test_diagnosis_route_records_trace_and_diagnosis(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_MODEL", raising=False)

    state = asyncio.run(workflow.graph.ainvoke({"question": "Why is my pod OOMKilled and restarting?"}))

    assert state["intent"] == "diagnose"
    assert state["diagnosis"].startswith("Diagnostic evidence retrieved")
    assert state["trace_steps"] == [
        "router:diagnose", "diagnose:retrieved_evidence", "answer:completed"
    ]


def test_knowledge_route_records_trace(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_MODEL", raising=False)

    state = asyncio.run(workflow.graph.ainvoke({"question": "What is a Kubernetes container image?"}))

    assert state["intent"] == "knowledge"
    assert state["trace_steps"] == [
        "router:knowledge", "knowledge:retrieved_sources", "answer:completed"
    ]


def test_no_matching_documents_returns_visible_failure(monkeypatch):
    async def no_matches(_question):
        return []
    monkeypatch.setattr(workflow, "search_runbooks", no_matches)

    state = asyncio.run(workflow.graph.ainvoke({"question": "Explain sourdough bread"}))

    assert state["answer"] == "No relevant documentation found. Please provide more details."
    assert state["trace_steps"][-1] == "answer:no_sources"


def test_retrieval_error_is_not_hidden(monkeypatch):
    async def unavailable(_question):
        raise RuntimeError("corpus unavailable")

    monkeypatch.setattr(workflow, "search_runbooks", unavailable)

    with pytest.raises(RuntimeError, match="corpus unavailable"):
        asyncio.run(workflow.graph.ainvoke({"question": "What is a deployment?"}))
