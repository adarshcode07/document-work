import re
from pathlib import Path

import pymupdf

from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.responses import FileResponse


app = FastAPI(
    title="Morph AI API",
    description="MorphDocs Document Processing Engine",
    version="1.0.0"
)

BASE_DIR = Path(__file__).resolve().parent.parent

MAX_FILE_SIZE = 15 * 1024 * 1024
MAX_PAGES = 100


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


@app.get("/MorphDocs/{filename}")
def morphdocs(filename: str):

    allowed_files = [
        "index.html",
        "dashboard.html",
        "style.css",
        "script.js"
    ]

    if filename not in allowed_files:
        raise HTTPException(404, "File not found")

    path = BASE_DIR / "MorphDocs" / filename

    if not path.is_file():
        raise HTTPException(404, "File not found")

    return FileResponse(path)


# -----------------------------------
# CHECK BACKEND STATUS
# -----------------------------------

@app.get("/api/status")
def status():

    return {
        "status": "running",
        "project": "Morph AI",
        "engine": "MorphDocs"
    }


# -----------------------------------
# EXTRACT KEY INFORMATION
# -----------------------------------

def extract_insights(pages):

    patterns = [

        (
            "Monthly rent",
            r"monthly (?:base )?rent (?:payable by the Resident )?is (?:INR|Rs\.?|₹)\s*([\d,]+)",
            "₹",
            ""
        ),

        (
            "Security deposit",
            r"refundable security deposit of (?:INR|Rs\.?|₹)\s*([\d,]+)",
            "₹",
            ""
        ),

        (
            "Notice period",
            r"at least (\d+) calendar days['’] written notice",
            "",
            " days"
        ),

        (
            "Agreement duration",
            r"agreed term is (\d+) months",
            "",
            " months"
        ),

        (
            "Monthly maintenance",
            r"contribute (?:INR|Rs\.?|₹)\s*([\d,]+) per month toward common-area maintenance",
            "₹",
            ""
        ),

        (
            "Late payment charge",
            r"late payment charge of (?:INR|Rs\.?|₹)\s*([\d,]+)",
            "₹",
            ""
        )

    ]

    insights = []

    for label, pattern, prefix, suffix in patterns:

        for page in pages:

            clean_text = re.sub(
                r"\s+",
                " ",
                page["text"]
            )

            match = re.search(
                pattern,
                clean_text,
                re.IGNORECASE
            )

            if match:

                insights.append({
                    "label": label,
                    "value": prefix + match.group(1) + suffix,
                    "page": page["page"],
                    "evidence": match.group(0)
                })

                break

    return insights


# -----------------------------------
# PDF ANALYSIS ENDPOINT
# -----------------------------------

@app.post("/api/analyze")
def analyze_document(file: UploadFile = File(...)):

    filename = file.filename or "document.pdf"

    if not filename.lower().endswith(".pdf"):

        raise HTTPException(
            status_code=400,
            detail="Only PDF files are supported."
        )

    data = file.file.read(MAX_FILE_SIZE + 1)

    if len(data) > MAX_FILE_SIZE:

        raise HTTPException(
            status_code=413,
            detail="Maximum file size is 15 MB."
        )

    if not data.startswith(b"%PDF-"):

        raise HTTPException(
            status_code=400,
            detail="Invalid PDF document."
        )

    pages = []
    scanned_pages = []

    try:

        with pymupdf.open(
            stream=data,
            filetype="pdf"
        ) as document:

            if document.needs_pass:

                raise HTTPException(
                    status_code=400,
                    detail="Password-protected PDFs are not supported."
                )

            if len(document) > MAX_PAGES:

                raise HTTPException(
                    status_code=400,
                    detail="Maximum 100 pages supported."
                )

            for index, page in enumerate(document):

                text = page.get_text(sort=True).strip()

                pages.append({
                    "page": index + 1,
                    "text": text
                })

                if not text:
                    scanned_pages.append(index + 1)

    except HTTPException:

        raise

    except Exception:

        raise HTTPException(
            status_code=400,
            detail="Unable to read this PDF document."
        )

    insights = extract_insights(pages)

    return {
        "success": True,
        "filename": filename,
        "page_count": len(pages),
        "pages": pages,
        "insights": insights,
        "scanned_pages": scanned_pages,
        "method": "Rule-based extraction"
    }