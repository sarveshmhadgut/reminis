import pytest
from pydantic import ValidationError

from app.schemas import (
    ApproveRequest,
    ChatRequest,
    ConversationDetail,
    ConversationSummary,
    DeleteResponse,
    HealthResponse,
    MessageItem,
    SessionResponse,
    UploadResponse,
)


def test_response_schema_defaults() -> None:
    """Response models populate expected defaults."""
    assert HealthResponse().status == "ok"
    assert ConversationSummary(thread_id="t1").title == ""
    assert DeleteResponse(thread_id="t1").status == "deleted"
    assert SessionResponse(user_id="u1").authenticated is True
    upload = UploadResponse(filename="doc.pdf")
    assert upload.docs == 0
    assert upload.chunks == 0


def test_conversation_detail_defaults_and_messages() -> None:
    """ConversationDetail initializes empty collections and accepts MessageItem entries."""
    detail = ConversationDetail(
        thread_id="t1",
        messages=[MessageItem(role="user", content="hi"), MessageItem(role="assistant", content="hello")],
    )
    assert detail.active_document is None
    assert detail.active_documents == []
    assert detail.awaiting_approval is False
    assert detail.required_tools == []
    assert len(detail.messages) == 2


def test_chat_and_approve_request_validation() -> None:
    """ChatRequest and ApproveRequest validate non-empty messages and literal model modes."""
    req = ChatRequest(message="hello", model_modes={"generation": "local", "summary": "online"})
    assert req.model_mode == "online"
    assert req.model_modes == {"generation": "local", "summary": "online"}

    approve = ApproveRequest(approve=True, model_mode="local")
    assert approve.approve is True
    assert approve.model_mode == "local"

    with pytest.raises(ValidationError):
        ChatRequest(message="")

    with pytest.raises(ValidationError):
        ChatRequest(message="hi", model_mode="invalid")  # type: ignore[arg-type]
