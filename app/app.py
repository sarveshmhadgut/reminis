import os
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

ROOT: Path = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.auth import (
    SESSION_COOKIE_NAME,
    clear_session_cookie,
    create_session_token,
    get_current_user_id,
    set_session_cookie,
    verify_session_token,
)
from app.schemas import (
    ApproveRequest,
    ChatRequest,
    ConversationDetail,
    ConversationSummary,
    DeleteResponse,
    HealthResponse,
    SessionResponse,
    UploadResponse,
)
from app.service import (
    assert_thread_access,
    create_user_conversation,
    get_conversation_detail,
    list_conversations,
    remove_conversation,
    remove_thread_documents,
    stream_workflow_events,
)
from src.exception import MyException
from src.infra.config import PARAMS_CONFIGS, close_all_conns
from src.infra.database import save_file
from src.logger import logging

STATIC_DIR: Path = ROOT / "app" / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Manages application startup and shutdown lifecycle."""
    if os.getenv("APP_ENV", "").strip().lower() == "production":
        from app.auth import _get_auth_secret

        _get_auth_secret()
    os.environ.setdefault("LANGSMITH_PROJECT", PARAMS_CONFIGS.get("LANGSMITH_PROJECT", ""))
    os.environ.setdefault("LANGSMITH_TRACING_V2", str(PARAMS_CONFIGS.get("LANGCHAIN_TRACING_V2", "")).lower())
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    yield
    close_all_conns()
    from src.core.workflow.graph import close_workflow_runtime

    close_workflow_runtime()


_CONTENT_SECURITY_POLICY: str = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)


try:
    logging.info("Initializing FastAPI application...")
    app: FastAPI = FastAPI(title="Reminis", version="0.1.0", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR), check_dir=False), name="static")

    @app.middleware("http")
    async def add_security_headers(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """Attaches baseline security headers and Content-Security-Policy to every response."""
        response: Response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", _CONTENT_SECURITY_POLICY)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        return response

    logging.info("FastAPI application initialized.")

except Exception as e:
    logging.info(f"Failed to initialize FastAPI application: {e}")
    raise MyException(e, sys) from e


@app.get("/", response_model=None)
def read_index() -> FileResponse | HTMLResponse:
    """Serves the main Reminis web UI page."""
    index_path: Path = STATIC_DIR / "index.html"
    if index_path.exists():
        return FileResponse(index_path)
    return HTMLResponse("<html><body><h1>Reminis</h1></body></html>")


@app.get("/favicon.ico", include_in_schema=False, response_model=None)
def favicon() -> FileResponse | Response:
    """Serves the application favicon for browser /favicon.ico requests."""
    favicon_path: Path = STATIC_DIR / "app-icon.png"
    if favicon_path.exists():
        return FileResponse(favicon_path, media_type="image/png")
    return Response(status_code=204)


@app.get("/api/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    """Returns service health status."""
    return HealthResponse(status="ok")


@app.post("/api/auth/session", response_model=SessionResponse)
def create_or_refresh_session(request: Request, response: Response) -> SessionResponse:
    """Issues or refreshes an HttpOnly signed session cookie with a server-generated user_id."""
    existing_token: str = request.cookies.get(SESSION_COOKIE_NAME, "").strip()
    user_id: str = ""
    if existing_token:
        try:
            user_id = verify_session_token(existing_token)
        except ValueError:
            user_id = ""

    if not user_id:
        user_id = f"user_{uuid4().hex[:12]}"

    token: str = create_session_token(user_id=user_id)
    set_session_cookie(response, token)
    return SessionResponse(user_id=user_id, authenticated=True)


@app.post("/api/auth/logout", response_model=SessionResponse)
def logout_session(response: Response) -> SessionResponse:
    """Clears the active session cookie."""
    clear_session_cookie(response)
    return SessionResponse(user_id="", authenticated=False)


@app.get("/api/conversations", response_model=list[ConversationSummary])
def get_conversations(user_id: str = Depends(get_current_user_id)) -> list[ConversationSummary]:
    """Lists all conversation threads owned by the authenticated user."""
    try:
        return list_conversations(user_id=user_id)
    except Exception as e:
        logging.info(f"Failed to list conversations: {e}")
        raise HTTPException(status_code=500, detail="Internal server error.") from e


@app.post("/api/conversations", response_model=ConversationSummary)
def create_conversation(user_id: str = Depends(get_current_user_id)) -> ConversationSummary:
    """Creates a new conversation thread owned by the authenticated user."""
    try:
        return create_user_conversation(user_id=user_id)
    except Exception as e:
        logging.info(f"Failed to create conversation: {e}")
        raise HTTPException(status_code=500, detail="Internal server error.") from e


@app.get("/api/conversations/{thread_id}", response_model=ConversationDetail)
def get_conversation(thread_id: UUID, user_id: str = Depends(get_current_user_id)) -> ConversationDetail:
    """Returns message history, active document, and approval state for an owned thread."""
    try:
        return get_conversation_detail(thread_id=str(thread_id), user_id=user_id)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail="Access denied.") from e
    except Exception as e:
        logging.info(f"Failed to load conversation {thread_id}: {e}")
        raise HTTPException(status_code=500, detail="Internal server error.") from e


@app.delete("/api/conversations/{thread_id}", response_model=DeleteResponse)
def delete_conversation_endpoint(thread_id: UUID, user_id: str = Depends(get_current_user_id)) -> DeleteResponse:
    """Deletes an owned conversation thread and all associated state and documents."""
    try:
        return remove_conversation(thread_id=str(thread_id), user_id=user_id)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail="Access denied.") from e
    except Exception as e:
        logging.info(f"Failed to delete conversation {thread_id}: {e}")
        raise HTTPException(status_code=500, detail="Internal server error.") from e


@app.delete("/api/conversations/{thread_id}/documents", response_model=DeleteResponse)
def delete_documents_endpoint(
    thread_id: UUID,
    filename: str | None = None,
    user_id: str = Depends(get_current_user_id),
) -> DeleteResponse:
    """Deletes one or all uploaded documents and vector store data for an owned conversation thread."""
    try:
        return remove_thread_documents(thread_id=str(thread_id), user_id=user_id, filename=filename)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail="Access denied.") from e
    except Exception as e:
        logging.info(f"Failed to delete documents for thread {thread_id}: {e}")
        raise HTTPException(status_code=500, detail="Internal server error.") from e


_ALLOWED_UPLOAD_EXTENSIONS: set[str] = {".pdf", ".txt", ".md", ".csv", ".json"}


@app.post("/api/conversations/{thread_id}/upload", response_model=UploadResponse)
def upload_document(
    thread_id: UUID,
    file: UploadFile = File(...),
    user_id: str = Depends(get_current_user_id),
) -> UploadResponse:
    """Uploads and ingests a document into an owned thread's vector store."""
    thread_str: str = str(thread_id)
    try:
        assert_thread_access(thread_id=thread_str, user_id=user_id)
        ext: str = Path(file.filename or "").suffix.lower()
        if ext not in _ALLOWED_UPLOAD_EXTENSIONS:
            raise ValueError(f"Unsupported file type: {ext or 'none'}. Allowed: .pdf, .txt, .md, .csv, .json")
        results: dict[str, Any] = save_file(file, thread_id=thread_str)
        if not results:
            raise HTTPException(status_code=400, detail="Failed to process uploaded file.")

        filepath: str = str(results.get("filepath", ""))
        filename: str = Path(filepath).name if filepath else (file.filename or "document")
        return UploadResponse(
            filename=filename,
            docs=int(results.get("docs", 0)),
            chunks=int(results.get("chunks", 0)),
        )
    except PermissionError as e:
        raise HTTPException(status_code=403, detail="Access denied.") from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except MyException as e:
        if isinstance(e.__cause__, ValueError):
            raise HTTPException(status_code=400, detail=str(e.__cause__)) from e
        logging.info(f"Failed to upload document for thread {thread_str}: {e}")
        raise HTTPException(status_code=500, detail="Internal server error.") from e
    except HTTPException:
        raise
    except Exception as e:
        logging.info(f"Failed to upload document for thread {thread_str}: {e}")
        raise HTTPException(status_code=500, detail="Internal server error.") from e


@app.post("/api/conversations/{thread_id}/chat")
def chat_endpoint(
    thread_id: UUID,
    payload: ChatRequest,
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    """Streams AI responses and tool/interrupt events for an owned chat thread."""
    thread_str: str = str(thread_id)
    try:
        assert_thread_access(thread_id=thread_str, user_id=user_id)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail="Access denied.") from e

    return StreamingResponse(
        stream_workflow_events(
            thread_id=thread_str,
            user_id=user_id,
            message=payload.message,
            model_mode=payload.model_mode,
            model_modes=payload.model_modes,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/api/conversations/{thread_id}/approve")
def approve_endpoint(
    thread_id: UUID,
    payload: ApproveRequest,
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    """Resumes an interrupted workflow after HITL tool approval or rejection."""
    thread_str: str = str(thread_id)
    try:
        assert_thread_access(thread_id=thread_str, user_id=user_id)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail="Access denied.") from e

    return StreamingResponse(
        stream_workflow_events(
            thread_id=thread_str,
            user_id=user_id,
            resume=payload.approve,
            model_mode=payload.model_mode,
            model_modes=payload.model_modes,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


__all__: list[str] = [
    "app",
    "approve_endpoint",
    "chat_endpoint",
    "create_conversation",
    "create_or_refresh_session",
    "delete_conversation_endpoint",
    "delete_documents_endpoint",
    "get_conversation",
    "get_conversations",
    "health_check",
    "logout_session",
    "read_index",
    "upload_document",
]
