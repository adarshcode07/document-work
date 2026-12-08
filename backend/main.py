import logging
from pathlib import Path
from typing import Any

import pymupdf
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

from backend.analyzer import (
    analyze_pages,
    answer_document_question,
    get_ai_provider_info,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("morphai.api")

app = FastAPI(
    title="Morph AI API",
    description="MorphDocs Document Processing Engine",
    version="1.1.0",
)

BASE_DIR = Path(__file__).resolve().parent.parent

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
