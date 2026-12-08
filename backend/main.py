import json
import logging
import os
from pathlib import Path
from typing import Any

import pymupdf
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("morphai.api")

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = BASE_DIR / ".env"


def _load_local_env(env_path: Path) -> None:
    """Load key=value pairs from the project root .env without exposing secrets."""
    exists = env_path.is_file()
    logger.info("Checking .env at %s (exists=%s)", env_path, exists)
    if exists:
        try:
            from dotenv import load_dotenv

            load_dotenv(dotenv_path=env_path, override=False)
        except ImportError:
            for raw_line in env_path.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value

    gemini_key_loaded = bool((os.getenv("GEMINI_API_KEY") or "").strip())
    gemini_model = (os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    ai_timeout = (os.getenv("AI_TIMEOUT_SECONDS") or "30").strip()
    logger.info(
        "Environment config: GEMINI_API_KEY_loaded=%s, GEMINI_MODEL=%s, AI_TIMEOUT_SECONDS=%s",
        gemini_key_loaded,
        gemini_model,
        ai_timeout,
    )


_load_local_env(ENV_PATH)

from backend.analyzer import (
    ChatConfigurationError,
    ChatUpstreamError,
    analyze_pages,
    answer_document_question,
    generate_chatbot_reply,
    get_ai_provider_info,
    stream_chatbot_reply,
)

app = FastAPI(
    title="Morph AI API",
    description="MorphDocs Document Processing Engine",
    version="1.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^(https?://(localhost|127\.0\.0\.1)(:\d+)?|null)$",
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)

MAX_FILE_SIZE = 15 * 1024 * 1024
MAX_PAGES = 100

FAVICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 42 42">'
    '<rect width="42" height="42" rx="10" fill="#f7f7f0"/>'
    '<path d="M12 6c10 0 14 7 14 18-10 0-14-7-14-18z" fill="#acbc99"/>'
    '<path d="M20 12c10 0 14 7 14 18-10 0-14-7-14-18z" fill="#183d32"/>'
    "</svg>"
)


class PagePayload(BaseModel):
    page: int = Field(ge=1, le=MAX_PAGES)
    text: str = Field(default="", max_length=100_000)


class HistoryTurn(BaseModel):
    role: str
    content: str = Field(max_length=2000)


class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    pages: list[PagePayload] = Field(min_length=1, max_length=MAX_PAGES)
    history: list[HistoryTurn] = Field(default_factory=list, max_length=10)


class FileContextPayload(BaseModel):
    filename: str = Field(max_length=255)
    file_type: str = Field(default="text", max_length=64)
    page_count: int | None = None
    content: str = Field(default="", max_length=50_000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    conversation_id: str | None = Field(default=None, max_length=128)
    history: list[HistoryTurn] = Field(default_factory=list, max_length=12)
    language: str = Field(default="auto", max_length=40)
    file_context: FileContextPayload | None = None


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


# -----------------------------------
# FRONTEND ROUTES
# -----------------------------------

@app.get("/")
@app.get("/index.html")
def homepage():
    return FileResponse(BASE_DIR / "index.html")


@app.get("/style.css")
def stylesheet():
    return FileResponse(BASE_DIR / "style.css")


@app.get("/script.js")
def javascript():
    return FileResponse(BASE_DIR / "script.js")


@app.get("/chatbot.css")
def chatbot_stylesheet():
    return FileResponse(BASE_DIR / "chatbot.css")


@app.get("/chatbot.js")
def chatbot_javascript():
    return FileResponse(BASE_DIR / "chatbot.js")


@app.get("/favicon.ico")
def favicon():
    return Response(content=FAVICON_SVG, media_type="image/svg+xml")


@app.get("/MorphDocs")
@app.get("/MorphDocs/")
def morphdocs_index():
    return FileResponse(BASE_DIR / "MorphDocs" / "index.html")


@app.get("/MorphDocs/{filename}")
def morphdocs(filename: str):
    allowed_files = {
        "index.html",
        "dashboard.html",
        "style.css",
        "script.js",
    }

    if filename not in allowed_files:
        raise HTTPException(status_code=404, detail="File not found")

    path = BASE_DIR / "MorphDocs" / filename

    if not path.is_file():
        raise HTTPException(status_code=404, detail="File not found")

    return FileResponse(path)


@app.get("/Morph")
@app.get("/Morph/")
def morph_index():
    return FileResponse(BASE_DIR / "Morph" / "index.html")


@app.get("/Morph/{filename}")
def morph_files(filename: str):
    allowed_files = {"index.html", "style.css", "script.js"}
    if filename not in allowed_files:
        raise HTTPException(status_code=404, detail="File not found")

    path = BASE_DIR / "Morph" / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File not found")

    return FileResponse(path)


# -----------------------------------
# CHECK BACKEND STATUS
# -----------------------------------

@app.get("/api/status")
def status():
    provider, model = get_ai_provider_info()
    return {
        "status": "running",
        "project": "Morph AI",
        "engine": "MorphDocs",
        "ai_configured": bool(provider),
        "ai_provider": provider,
        "ai_model": model if provider else None,
    }


# -----------------------------------
# PDF ANALYSIS ENDPOINT
# -----------------------------------

@app.post("/api/analyze")
def analyze_document(file: UploadFile = File(...)):
    raw_name = file.filename or "document.pdf"
    filename = Path(raw_name).name or "document.pdf"

    if not filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=400,
            detail="Only PDF files are supported.",
        )

    try:
        data = file.file.read(MAX_FILE_SIZE + 1)
    finally:
        file.file.close()

    if not data:
        raise HTTPException(
            status_code=400,
            detail="The uploaded PDF file is empty.",
        )

    if len(data) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=413,
            detail="Maximum file size is 15 MB.",
        )

    if not data.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=400,
            detail="Invalid PDF document.",
        )

    pages: list[dict[str, Any]] = []
    scanned_pages: list[int] = []

    try:
        with pymupdf.open(stream=data, filetype="pdf") as document:
            if document.needs_pass:
                raise HTTPException(
                    status_code=400,
                    detail="Password-protected PDFs are not supported.",
                )

            if len(document) == 0:
                raise HTTPException(
                    status_code=400,
                    detail="This PDF contains no pages.",
                )

            if len(document) > MAX_PAGES:
                raise HTTPException(
                    status_code=400,
                    detail="Maximum 100 pages supported.",
                )

            for index, page in enumerate(document):
                text = page.get_text(sort=True).strip()
                pages.append({
                    "page": index + 1,
                    "text": text,
                })
                if not text:
                    scanned_pages.append(index + 1)

    except HTTPException:
        raise
    except Exception:
        logger.exception("Failed to parse PDF document: %s", filename)
        raise HTTPException(
            status_code=400,
            detail="Unable to read this PDF document.",
        )

    analysis = analyze_pages(pages, scanned_pages)
    warning = None
    if scanned_pages:
        warning = (
            f"{len(scanned_pages)} page(s) had no selectable text and may require OCR."
        )

    return {
        "success": True,
        "filename": filename,
        "page_count": len(pages),
        "pages": pages,
        "scanned_pages": scanned_pages,
        "warning": warning,
        **analysis,
    }


# -----------------------------------
# DOCUMENT Q&A ENDPOINT
# -----------------------------------

@app.post("/api/ask")
def ask_document(payload: AskRequest):
    question = payload.question.strip()
    if len(question) < 2:
        raise HTTPException(
            status_code=400,
            detail="Please enter a clear question about the document.",
        )

    pages = [{"page": item.page, "text": item.text} for item in payload.pages]
    history = [{"role": turn.role, "content": turn.content} for turn in payload.history]
    result = answer_document_question(question, pages, history=history)

    return {
        "success": True,
        **result,
    }


# -----------------------------------
# MULTILINGUAL CHATBOT & FILE DEMO
# -----------------------------------

ALLOWED_CHAT_TEXT_EXTS = {
    ".txt", ".md", ".csv", ".json", ".html", ".htm", ".css",
    ".js", ".ts", ".py", ".xml", ".yaml", ".yml", ".log",
}


@app.post("/api/chat/upload")
def upload_chat_file(file: UploadFile = File(...)):
    raw_name = file.filename or "document.txt"
    filename = Path(raw_name).name or "document.txt"
    suffix = Path(filename).suffix.lower()

    if suffix != ".pdf" and suffix not in ALLOWED_CHAT_TEXT_EXTS:
        raise HTTPException(
            status_code=400,
            detail="Supported file types: PDF, TXT, MD, CSV, JSON, HTML, CSS, JS, PY, YAML, XML, LOG.",
        )

    try:
        data = file.file.read(MAX_FILE_SIZE + 1)
    finally:
        file.file.close()

    if not data:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if len(data) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="Maximum file size is 15 MB.")

    page_count: int | None = None
    if suffix == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise HTTPException(status_code=400, detail="Invalid PDF document.")
        try:
            with pymupdf.open(stream=data, filetype="pdf") as doc:
                if doc.needs_pass:
                    raise HTTPException(status_code=400, detail="Password-protected PDFs are not supported.")
                if len(doc) == 0:
                    raise HTTPException(status_code=400, detail="This PDF contains no pages.")
                if len(doc) > MAX_PAGES:
                    raise HTTPException(status_code=400, detail="Maximum 100 pages supported.")
                page_count = len(doc)
                chunks = [
                    f"[Page {idx + 1}] {page.get_text(sort=True).strip()}"
                    for idx, page in enumerate(doc)
                    if page.get_text(sort=True).strip()
                ]
                content = "\n\n".join(chunks)
        except HTTPException:
            raise
        except Exception:
            logger.exception("Failed to parse PDF for chat: %s", filename)
            raise HTTPException(status_code=400, detail="Unable to read this PDF document.")
        file_type = "pdf"
    else:
        if b"\x00" in data[:4096]:
            raise HTTPException(
                status_code=400,
                detail="Binary files are not supported for text demonstration.",
            )
        content = data.decode("utf-8", errors="replace").strip()
        file_type = suffix.lstrip(".") or "text"

    if not content:
        raise HTTPException(
            status_code=400,
            detail="No readable text was found in this file.",
        )

    return {
        "success": True,
        "filename": filename,
        "file_type": file_type,
        "size_bytes": len(data),
        "page_count": page_count,
        "content": content[:40_000],
    }


@app.post("/api/chat")
def chat(payload: ChatRequest):
    message = payload.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Please enter a message.")

    history = [{"role": turn.role, "content": turn.content} for turn in payload.history]
    file_ctx = payload.file_context.model_dump() if payload.file_context else None
    try:
        result = generate_chatbot_reply(
            message,
            history=history,
            language=payload.language,
            file_context=file_ctx,
            conversation_id=payload.conversation_id,
        )
    except ChatConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ChatUpstreamError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    return {"success": True, **result}


@app.post("/api/chat/stream")
def chat_stream(payload: ChatRequest):
    message = payload.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Please enter a message.")

    if not (os.getenv("GEMINI_API_KEY") or "").strip():
        raise HTTPException(
            status_code=503,
            detail="Gemini API key is not configured. Please set GEMINI_API_KEY in your .env file.",
        )

    history = [{"role": turn.role, "content": turn.content} for turn in payload.history]
    file_ctx = payload.file_context.model_dump() if payload.file_context else None

    def event_stream():
        try:
            for chunk in stream_chatbot_reply(
                message,
                history=history,
                language=payload.language,
                file_context=file_ctx,
                conversation_id=payload.conversation_id,
            ):
                yield f"data: {json.dumps({'delta': chunk})}\n\n"
        except (ChatConfigurationError, ChatUpstreamError) as exc:
            yield f"data: {json.dumps({'error': str(exc)})}\n\n"
        except Exception:
            logger.exception("Unexpected error during chat streaming")
            yield f"data: {json.dumps({'error': 'An unexpected server error occurred.'})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
