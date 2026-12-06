import json
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from pydantic import ValidationError

from app.app import app
from app.auth import SESSION_COOKIE_NAME, create_session_token
from app.schemas import ApproveRequest, ChatRequest

client = TestClient(app)

THREAD_ID_1: str = "11111111-1111-4111-8111-111111111111"
THREAD_ID_2: str = "22222222-2222-4222-8222-222222222222"


def _auth_headers(user_id: str = "user_1") -> dict[str, str]:
    """Builds Authorization Bearer headers for an authenticated test user."""
    token: str = create_session_token(user_id)
    return {"Authorization": f"Bearer {token}"}


def _parse_sse_events(body: str) -> list[dict[str, Any]]:
    """Parses SSE response text into a list of JSON event payloads."""
    events: list[dict[str, Any]] = []
    for line in body.splitlines():
        if line.startswith("data: "):
            events.append(json.loads(line.removeprefix("data: ")))
    return events


def test_read_index() -> None:
    """GET / returns 200 HTML with baseline security headers and CSP."""
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers.get("content-type", "")
    assert "default-src 'self'" in response.headers.get("content-security-policy", "")
    assert response.headers.get("x-content-type-options") == "nosniff"
    assert response.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
    assert response.headers.get("x-frame-options") == "DENY"


def test_health_check() -> None:
    """GET /api/health returns 200 with status ok."""
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_favicon_endpoint() -> None:
    """GET /favicon.ico returns 200 with the PNG app icon instead of 404."""
    response = client.get("/favicon.ico")
    assert response.status_code == 200
    assert "image/png" in response.headers.get("content-type", "")


def test_session_endpoint_issues_and_clears_cookie() -> None:
    """POST /api/auth/session issues an HttpOnly cookie and /api/auth/logout clears it."""
    resp = client.post("/api/auth/session")
    assert resp.status_code == 200
    data = resp.json()
    assert data["authenticated"] is True
    assert data["user_id"].startswith("user_")
    assert SESSION_COOKIE_NAME in resp.cookies

    logout_resp = client.post("/api/auth/logout")
    assert logout_resp.status_code == 200
    assert logout_resp.json() == {"user_id": "", "authenticated": False}


def test_auth_required_returns_401() -> None:
    """Unauthenticated requests to conversation endpoints return 401."""
    assert client.get("/api/conversations").status_code == 401
    assert client.post("/api/conversations").status_code == 401
    assert client.get(f"/api/conversations/{THREAD_ID_1}").status_code == 401
    assert client.delete(f"/api/conversations/{THREAD_ID_1}").status_code == 401
    assert client.delete(f"/api/conversations/{THREAD_ID_1}/documents").status_code == 401
    assert client.post(f"/api/conversations/{THREAD_ID_1}/chat", json={"message": "hi"}).status_code == 401
    assert client.post(f"/api/conversations/{THREAD_ID_1}/approve", json={"approve": True}).status_code == 401
    assert (
        client.post(
            f"/api/conversations/{THREAD_ID_1}/upload",
            files={"file": ("doc.txt", b"hello", "text/plain")},
        ).status_code
        == 401
    )


def test_cross_tenant_idor_returns_403() -> None:
    """Authenticated user_2 cannot access or mutate threads not owned by user_2."""
    headers = _auth_headers("user_2")
    with patch("app.service.verify_thread_owner", return_value=False):
        assert client.get(f"/api/conversations/{THREAD_ID_1}", headers=headers).status_code == 403
        assert client.delete(f"/api/conversations/{THREAD_ID_1}", headers=headers).status_code == 403
        assert client.delete(f"/api/conversations/{THREAD_ID_1}/documents", headers=headers).status_code == 403
        assert (
            client.post(
                f"/api/conversations/{THREAD_ID_1}/chat",
                headers=headers,
                json={"message": "hi"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/conversations/{THREAD_ID_1}/approve",
                headers=headers,
                json={"approve": True},
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/conversations/{THREAD_ID_1}/upload",
                headers=headers,
                files={"file": ("doc.txt", b"hello", "text/plain")},
            ).status_code
            == 403
        )


def test_invalid_thread_id_returns_422() -> None:
    """Non-UUID thread_id path parameters are rejected with 422."""
    resp = client.get("/api/conversations/not-a-uuid", headers=_auth_headers("user_1"))
    assert resp.status_code == 422


def test_list_and_create_conversations() -> None:
    """GET and POST /api/conversations list owned threads and claim ownership on create."""
    headers = _auth_headers("user_1")
    with (
        patch("app.service.load_conversations", return_value=[THREAD_ID_1, THREAD_ID_2, "other-thread"]),
        patch(
            "app.service.load_thread_mapping",
            return_value={THREAD_ID_1: "First", THREAD_ID_2: "Second"},
        ),
    ):
        list_resp = client.get("/api/conversations", headers=headers)
        assert list_resp.status_code == 200
        assert list_resp.json() == [
            {"thread_id": THREAD_ID_2, "title": "Second"},
            {"thread_id": THREAD_ID_1, "title": "First"},
        ]

    with patch("app.service.claim_thread_owner") as mock_claim:
        create_resp = client.post("/api/conversations", headers=headers)
        assert create_resp.status_code == 200
        payload = create_resp.json()
        assert isinstance(payload.get("thread_id"), str) and len(payload["thread_id"]) > 0
        assert payload.get("title") == ""
        mock_claim.assert_called_once_with(thread_id=payload["thread_id"], user_id="user_1")


def test_get_conversation_detail() -> None:
    """GET /api/conversations/{thread_id} returns messages, document, and interrupt info."""
    mock_interrupt = MagicMock()
    mock_interrupt.value = {"required_tools": ["web_search"]}
    mock_task = MagicMock()
    mock_task.interrupts = (mock_interrupt,)

    mock_state = MagicMock()
    mock_state.values = {
        "messages": [
            HumanMessage(content="Hi"),
            AIMessage(content="Let me check."),
        ]
    }
    mock_state.tasks = (mock_task,)

    mock_workflow = MagicMock()
    mock_workflow.get_state.return_value = mock_state

    with (
        patch("app.service.verify_thread_owner", return_value=True),
        patch("app.service.load_thread_mapping", return_value={THREAD_ID_1: "Test Thread"}),
        patch("app.service.get_active_documents", return_value=["notes.pdf"]),
        patch("app.service.get_workflow", return_value=mock_workflow),
    ):
        response = client.get(f"/api/conversations/{THREAD_ID_1}", headers=_auth_headers("user_1"))

    assert response.status_code == 200
    assert response.json() == {
        "thread_id": THREAD_ID_1,
        "title": "Test Thread",
        "messages": [
            {"role": "user", "content": "Hi"},
            {"role": "assistant", "content": "Let me check."},
        ],
        "active_document": "notes.pdf",
        "active_documents": ["notes.pdf"],
        "awaiting_approval": True,
        "required_tools": ["web_search"],
    }


def test_upload_document() -> None:
    """POST /api/conversations/{thread_id}/upload delegates to save_file for owned thread."""
    with (
        patch("app.service.verify_thread_owner", return_value=True),
        patch(
            "app.app.save_file",
            return_value={"filepath": f"/tmp/uploads/{THREAD_ID_1}/report.pdf", "docs": 3, "chunks": 12},
        ) as mock_save,
    ):
        response = client.post(
            f"/api/conversations/{THREAD_ID_1}/upload",
            headers=_auth_headers("user_1"),
            files={"file": ("report.pdf", b"%PDF-1.4 mock", "application/pdf")},
        )

    assert response.status_code == 200
    assert response.json() == {"filename": "report.pdf", "docs": 3, "chunks": 12}
    mock_save.assert_called_once()


def test_chat_sse_streaming() -> None:
    """POST /api/conversations/{thread_id}/chat streams token, tool, title, and done SSE events."""
    mock_state = MagicMock()
    mock_state.tasks = ()

    mock_workflow = MagicMock()
    mock_workflow.stream.return_value = [
        (AIMessageChunk(content="Hello "), {"langgraph_node": "chat"}),
        (ToolMessage(content="result", tool_call_id="c1", name="web_search"), {"langgraph_node": "use_tools"}),
        (AIMessageChunk(content="world!"), {"langgraph_node": "chat"}),
    ]
    mock_workflow.get_state.return_value = mock_state

    with (
        patch("app.service.verify_thread_owner", return_value=True),
        patch("app.service.load_thread_mapping", return_value={}),
        patch("app.service.get_active_document", return_value=None),
        patch("app.service.get_workflow", return_value=mock_workflow),
        patch("app.service.generate_title", return_value="Greeting"),
    ):
        response = client.post(
            f"/api/conversations/{THREAD_ID_1}/chat",
            headers=_auth_headers("user_1"),
            json={"message": "Hi there"},
        )

    assert response.status_code == 200
    assert "text/event-stream" in response.headers.get("content-type", "")
    events = _parse_sse_events(response.text)
    assert events == [
        {"type": "token", "content": "Hello "},
        {"type": "tool", "name": "web_search"},
        {"type": "token", "content": "world!"},
        {"type": "title", "title": "Greeting"},
        {"type": "done"},
    ]


def test_approve_sse_streaming_rejection() -> None:
    """POST /api/conversations/{thread_id}/approve streams rejection message when rejected."""
    mock_state = MagicMock()
    mock_state.tasks = ()

    mock_workflow = MagicMock()
    mock_workflow.stream.return_value = []
    mock_workflow.get_state.return_value = mock_state

    with (
        patch("app.service.verify_thread_owner", return_value=True),
        patch("app.service.load_thread_mapping", return_value={THREAD_ID_1: "Existing"}),
        patch("app.service.get_active_document", return_value=None),
        patch("app.service.get_workflow", return_value=mock_workflow),
    ):
        response = client.post(
            f"/api/conversations/{THREAD_ID_1}/approve",
            headers=_auth_headers("user_1"),
            json={"approve": False},
        )

    assert response.status_code == 200
    assert "text/event-stream" in response.headers.get("content-type", "")
    events = _parse_sse_events(response.text)
    assert events == [
        {"type": "token", "content": "Tool execution was rejected."},
        {"type": "done"},
    ]
    mock_workflow.update_state.assert_called_once()


def test_delete_conversation() -> None:
    """DELETE /api/conversations/{thread_id} deletes owned conversation via database helper."""
    with (
        patch("app.service.verify_thread_owner", return_value=True),
        patch("app.service.delete_conversation", return_value=True) as mock_del,
    ):
        response = client.delete(f"/api/conversations/{THREAD_ID_1}", headers=_auth_headers("user_1"))

    assert response.status_code == 200
    assert response.json() == {"status": "deleted", "thread_id": THREAD_ID_1}
    mock_del.assert_called_once_with(thread_id=THREAD_ID_1)


def test_delete_thread_documents() -> None:
    """DELETE /api/conversations/{thread_id}/documents deletes owned docs via database helper."""
    with (
        patch("app.service.verify_thread_owner", return_value=True),
        patch("app.service.delete_thread_documents", return_value=True) as mock_del,
    ):
        response = client.delete(f"/api/conversations/{THREAD_ID_1}/documents", headers=_auth_headers("user_1"))

    assert response.status_code == 200
    assert response.json() == {"status": "deleted", "thread_id": THREAD_ID_1}
    mock_del.assert_called_once_with(thread_id=THREAD_ID_1)


def test_delete_single_thread_document() -> None:
    """DELETE /api/conversations/{thread_id}/documents?filename=... removes only that document."""
    with (
        patch("app.service.verify_thread_owner", return_value=True),
        patch("app.service.remove_document_from_collection") as mock_remove_doc,
    ):
        response = client.delete(
            f"/api/conversations/{THREAD_ID_1}/documents?filename=notes.pdf",
            headers=_auth_headers("user_1"),
        )

    assert response.status_code == 200
    assert response.json() == {"status": "deleted", "thread_id": THREAD_ID_1}
    mock_remove_doc.assert_called_once_with(thread_id=THREAD_ID_1, filename="notes.pdf")


def test_list_conversations_sanitizes_internal_error() -> None:
    """GET /api/conversations returns generic 500 detail without leaking internal errors."""
    with patch("app.app.list_conversations", side_effect=RuntimeError("secret db path /var/db")):
        response = client.get("/api/conversations", headers=_auth_headers("user_1"))

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error."}


def test_chat_request_model_mode_validation() -> None:
    """ChatRequest defaults model_mode to 'online', accepts 'local', and rejects invalid values."""
    assert ChatRequest(message="hi").model_mode == "online"
    assert ChatRequest(message="hi", model_mode="local").model_mode == "local"

    with pytest.raises(ValidationError):
        ChatRequest(message="hi", model_mode="invalid")  # type: ignore[arg-type]

    response = client.post(
        f"/api/conversations/{THREAD_ID_1}/chat",
        headers=_auth_headers("user_1"),
        json={"message": "hi", "model_mode": "invalid"},
    )
    assert response.status_code == 422


def test_chat_sse_streaming_forwards_model_mode_local() -> None:
    """POST /api/conversations/{thread_id}/chat forwards model_mode='local' to RunnableConfig."""
    mock_state = MagicMock()
    mock_state.tasks = ()

    mock_workflow = MagicMock()
    mock_workflow.stream.return_value = [
        (AIMessageChunk(content="Local response"), {"langgraph_node": "chat"}),
    ]
    mock_workflow.get_state.return_value = mock_state

    with (
        patch("app.service.verify_thread_owner", return_value=True),
        patch("app.service.load_thread_mapping", return_value={THREAD_ID_1: "Existing"}),
        patch("app.service.get_active_document", return_value=None),
        patch("app.service.get_workflow", return_value=mock_workflow),
    ):
        response = client.post(
            f"/api/conversations/{THREAD_ID_1}/chat",
            headers=_auth_headers("user_1"),
            json={"message": "Hi local", "model_mode": "local"},
        )

    assert response.status_code == 200
    stream_config = mock_workflow.stream.call_args.kwargs["config"]
    assert stream_config["configurable"]["model_mode"] == "local"


def test_approve_sse_streaming_forwards_model_mode_local() -> None:
    """POST /api/conversations/{thread_id}/approve forwards model_mode='local' to RunnableConfig."""
    mock_state = MagicMock()
    mock_state.tasks = ()

    mock_workflow = MagicMock()
    mock_workflow.stream.return_value = [
        (AIMessageChunk(content="Resumed local"), {"langgraph_node": "chat"}),
    ]
    mock_workflow.get_state.return_value = mock_state

    with (
        patch("app.service.verify_thread_owner", return_value=True),
        patch("app.service.load_thread_mapping", return_value={THREAD_ID_1: "Existing"}),
        patch("app.service.get_active_document", return_value=None),
        patch("app.service.get_workflow", return_value=mock_workflow),
    ):
        response = client.post(
            f"/api/conversations/{THREAD_ID_1}/approve",
            headers=_auth_headers("user_1"),
            json={"approve": True, "model_mode": "local"},
        )

    assert response.status_code == 200
    stream_config = mock_workflow.stream.call_args.kwargs["config"]
    assert stream_config["configurable"]["model_mode"] == "local"


def test_chat_sse_forwards_model_mode_to_generate_title() -> None:
    """stream_workflow_events passes model_mode to generate_title for new threads."""
    mock_state = MagicMock()
    mock_state.tasks = ()

    mock_workflow = MagicMock()
    mock_workflow.stream.return_value = [
        (AIMessageChunk(content="Local reply"), {"langgraph_node": "chat"}),
    ]
    mock_workflow.get_state.return_value = mock_state

    with (
        patch("app.service.verify_thread_owner", return_value=True),
        patch("app.service.load_thread_mapping", return_value={}),
        patch("app.service.get_active_document", return_value=None),
        patch("app.service.get_workflow", return_value=mock_workflow),
        patch("app.service.generate_title", return_value="Local Title") as mock_title,
    ):
        response = client.post(
            f"/api/conversations/{THREAD_ID_1}/chat",
            headers=_auth_headers("user_1"),
            json={"message": "Hi local", "model_mode": "local"},
        )

    assert response.status_code == 200
    mock_title.assert_called_once_with(
        thread_id=THREAD_ID_1,
        conversation_history="User: Hi local\nAssistant: Local reply",
        user_id="user_1",
        model_mode="local",
    )


def test_chat_and_approve_request_model_modes_validation() -> None:
    """ChatRequest and ApproveRequest validate per-node model_modes keys and values."""
    assert ChatRequest(message="hi").model_modes is None
    assert ApproveRequest(approve=True).model_modes is None

    valid_modes = {"generation": "local", "title": "online", "summary": "local", "memory": "online"}
    assert ChatRequest(message="hi", model_modes=valid_modes).model_modes == valid_modes  # type: ignore[arg-type]
    assert ApproveRequest(approve=True, model_modes={"generation": "local"}).model_modes == {"generation": "local"}

    with pytest.raises(ValidationError):
        ChatRequest(message="hi", model_modes={"unknown": "local"})  # type: ignore[dict-item]

    with pytest.raises(ValidationError):
        ApproveRequest(approve=True, model_modes={"generation": "invalid"})  # type: ignore[dict-item]

    chat_resp = client.post(
        f"/api/conversations/{THREAD_ID_1}/chat",
        headers=_auth_headers("user_1"),
        json={"message": "hi", "model_modes": {"unknown": "local"}},
    )
    approve_resp = client.post(
        f"/api/conversations/{THREAD_ID_1}/approve",
        headers=_auth_headers("user_1"),
        json={"approve": True, "model_modes": {"generation": "invalid"}},
    )
    assert chat_resp.status_code == 422
    assert approve_resp.status_code == 422


def test_chat_sse_streaming_forwards_model_modes() -> None:
    """POST /api/conversations/{thread_id}/chat forwards model_modes to RunnableConfig."""
    mock_state = MagicMock()
    mock_state.tasks = ()

    mock_workflow = MagicMock()
    mock_workflow.stream.return_value = [
        (AIMessageChunk(content="Mixed response"), {"langgraph_node": "chat"}),
    ]
    mock_workflow.get_state.return_value = mock_state
    modes = {"generation": "local", "title": "online", "summary": "local", "memory": "online"}

    with (
        patch("app.service.verify_thread_owner", return_value=True),
        patch("app.service.load_thread_mapping", return_value={THREAD_ID_1: "Existing"}),
        patch("app.service.get_active_document", return_value=None),
        patch("app.service.get_workflow", return_value=mock_workflow),
    ):
        response = client.post(
            f"/api/conversations/{THREAD_ID_1}/chat",
            headers=_auth_headers("user_1"),
            json={"message": "Hi mixed", "model_mode": "online", "model_modes": modes},
        )

    assert response.status_code == 200
    stream_config = mock_workflow.stream.call_args.kwargs["config"]
    assert stream_config["configurable"]["model_mode"] == "online"
    assert stream_config["configurable"]["model_modes"] == modes


def test_approve_sse_streaming_forwards_model_modes() -> None:
    """POST /api/conversations/{thread_id}/approve forwards model_modes to RunnableConfig."""
    mock_state = MagicMock()
    mock_state.tasks = ()

    mock_workflow = MagicMock()
    mock_workflow.stream.return_value = [
        (AIMessageChunk(content="Approved"), {"langgraph_node": "chat"}),
    ]
    mock_workflow.get_state.return_value = mock_state
    modes = {"generation": "local", "memory": "online"}

    with (
        patch("app.service.verify_thread_owner", return_value=True),
        patch("app.service.load_thread_mapping", return_value={THREAD_ID_1: "Existing"}),
        patch("app.service.get_active_document", return_value=None),
        patch("app.service.get_workflow", return_value=mock_workflow),
    ):
        response = client.post(
            f"/api/conversations/{THREAD_ID_1}/approve",
            headers=_auth_headers("user_1"),
            json={"approve": True, "model_modes": modes},
        )

    assert response.status_code == 200
    stream_config = mock_workflow.stream.call_args.kwargs["config"]
    assert stream_config["configurable"]["model_modes"] == modes


def test_chat_sse_uses_title_model_mode_from_model_modes() -> None:
    """stream_workflow_events resolves title model_mode from model_modes['title'] with fallback."""
    mock_state = MagicMock()
    mock_state.tasks = ()

    mock_workflow = MagicMock()
    mock_workflow.stream.return_value = [
        (AIMessageChunk(content="Reply"), {"langgraph_node": "chat"}),
    ]
    mock_workflow.get_state.return_value = mock_state

    with (
        patch("app.service.verify_thread_owner", return_value=True),
        patch("app.service.load_thread_mapping", return_value={}),
        patch("app.service.get_active_document", return_value=None),
        patch("app.service.get_workflow", return_value=mock_workflow),
        patch("app.service.generate_title", return_value="Online Title") as mock_title,
    ):
        response = client.post(
            f"/api/conversations/{THREAD_ID_1}/chat",
            headers=_auth_headers("user_1"),
            json={
                "message": "Hi",
                "model_mode": "local",
                "model_modes": {"generation": "local", "title": "online"},
            },
        )

    assert response.status_code == 200
    mock_title.assert_called_once_with(
        thread_id=THREAD_ID_1,
        conversation_history="User: Hi\nAssistant: Reply",
        user_id="user_1",
        model_mode="online",
    )

    with (
        patch("app.service.verify_thread_owner", return_value=True),
        patch("app.service.load_thread_mapping", return_value={}),
        patch("app.service.get_active_document", return_value=None),
        patch("app.service.get_workflow", return_value=mock_workflow),
        patch("app.service.generate_title", return_value="Fallback Title") as mock_title_fallback,
    ):
        fallback_resp = client.post(
            f"/api/conversations/{THREAD_ID_1}/chat",
            headers=_auth_headers("user_1"),
            json={
                "message": "Hi",
                "model_mode": "local",
                "model_modes": {"generation": "online"},
            },
        )

    assert fallback_resp.status_code == 200
    mock_title_fallback.assert_called_once_with(
        thread_id=THREAD_ID_1,
        conversation_history="User: Hi\nAssistant: Reply",
        user_id="user_1",
        model_mode="local",
    )
