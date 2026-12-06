import sys
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

ROOT: Path = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class HealthResponse(BaseModel):
    """Response model for the health check endpoint."""

    status: str = "ok"


class ConversationSummary(BaseModel):
    """Summary metadata for a single conversation thread."""

    thread_id: str
    title: str = ""


class MessageItem(BaseModel):
    """Single chat message rendered in conversation history."""

    role: Literal["user", "assistant"]
    content: str


class ConversationDetail(BaseModel):
    """Detailed state and history for a conversation thread."""

    thread_id: str
    title: str = ""
    messages: list[MessageItem] = Field(default_factory=list)
    active_document: str | None = None
    active_documents: list[str] = Field(default_factory=list)
    awaiting_approval: bool = False
    required_tools: list[str] = Field(default_factory=list)


class UploadResponse(BaseModel):
    """Metadata returned after ingesting an uploaded document."""

    filename: str
    docs: int = 0
    chunks: int = 0


class SessionResponse(BaseModel):
    """Response model for session authentication status."""

    user_id: str
    authenticated: bool = True


class ChatRequest(BaseModel):
    """Request payload for sending a user chat message."""

    message: str = Field(..., min_length=1)
    model_mode: Literal["online", "local"] = "online"
    model_modes: dict[Literal["generation", "title", "summary", "memory"], Literal["online", "local"]] | None = None


class ApproveRequest(BaseModel):
    """Request payload for approving or rejecting interrupted tool calls."""

    approve: bool
    model_mode: Literal["online", "local"] = "online"
    model_modes: dict[Literal["generation", "title", "summary", "memory"], Literal["online", "local"]] | None = None


class DeleteResponse(BaseModel):
    """Response model for deleting a conversation or its documents."""

    status: str = "deleted"
    thread_id: str


__all__: list[str] = [
    "ApproveRequest",
    "ChatRequest",
    "ConversationDetail",
    "ConversationSummary",
    "DeleteResponse",
    "HealthResponse",
    "MessageItem",
    "SessionResponse",
    "UploadResponse",
]
