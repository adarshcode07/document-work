import io
import os
import sys
import urllib.error
from pathlib import Path
from unittest.mock import patch

import pymupdf
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import analyzer
from backend.main import MAX_FILE_SIZE, app

client = TestClient(app)


def make_pdf_bytes(pages_text: list[str], encrypt_password: str | None = None) -> bytes:
    doc = pymupdf.open()
    for text in pages_text:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text, fontsize=11)
    buf = io.BytesIO()
    if encrypt_password:
        doc.save(
            buf,
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            owner_pw=encrypt_password,
            user_pw=encrypt_password,
        )
    else:
        doc.save(buf)
    doc.close()
    return buf.getvalue()


def test_frontend_routes_and_security_headers():
    for path in [
        "/",
        "/index.html",
        "/style.css",
        "/script.js",
        "/chatbot.css",
        "/chatbot.js",
        "/favicon.ico",
        "/MorphDocs",
        "/MorphDocs/",
        "/MorphDocs/index.html",
        "/MorphDocs/dashboard.html",
        "/Morph",
        "/Morph/",
        "/Morph/index.html",
    ]:
        res = client.get(path)
        assert res.status_code == 200, f"Expected 200 for {path}, got {res.status_code}"
        assert res.headers.get("x-content-type-options") == "nosniff"
        assert res.headers.get("x-frame-options") == "SAMEORIGIN"
        if path in {"/", "/index.html", "/MorphDocs", "/MorphDocs/", "/MorphDocs/index.html", "/MorphDocs/dashboard.html", "/Morph", "/Morph/", "/Morph/index.html"}:
            assert "chatbot.css" in res.text
            assert "chatbot.js" in res.text

    missing = client.get("/MorphDocs/secret.env")
    assert missing.status_code == 404


def test_status_endpoint():
    res = client.get("/api/status")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "running"
    assert body["project"] == "Morph AI"
    assert body["engine"] == "MorphDocs"
    assert "ai_configured" in body


def test_analyze_rental_pdf_extracts_structured_sections():
    pdf_bytes = make_pdf_bytes([
        "RENTAL AGREEMENT\nThis agreement begins on 1 January 2027 and ends on 30 November 2027.",
        "The monthly base rent payable by the Resident is INR 15,000. The agreed term is 11 months.",
        "The Resident shall provide a refundable security deposit of INR 50,000 returned within 30 calendar days.",
        "At least 60 calendar days' written notice is required for early termination. Late payment charge of INR 1,000 applies.",
    ])

    res = client.post(
        "/api/analyze",
        files={"file": ("lease.pdf", pdf_bytes, "application/pdf")},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["filename"] == "lease.pdf"
    assert data["page_count"] == 4
    assert data["scanned_pages"] == []
    assert "Rental" in data["document_type"]
    labels = {item["label"]: item for item in data["insights"]}
    assert labels["Monthly rent"]["value"] == "₹15,000"
    assert labels["Security deposit"]["value"] == "₹50,000"
    assert labels["Notice period"]["value"] == "60 days"
    assert labels["Duration"]["value"] == "11 months"
    assert labels["Late payment charge"]["value"] == "₹1,000"
    assert len(data["clauses"]) >= 2
    assert len(data["timeline"]) >= 2
    assert len(data["suggested_questions"]) >= 2
    assert "15,000" in data["summary"] or "rental" in data["summary"].lower()


def test_analyze_general_invoice_pdf():
    pdf_bytes = make_pdf_bytes([
        "INVOICE #2027-01\nBill To: Acme Corp\nTotal payable: USD 2,450.00\nPayment due on 2027-02-15.",
    ])
    res = client.post(
        "/api/analyze",
        files={"file": ("invoice.pdf", pdf_bytes, "application/pdf")},
    )
    assert res.status_code == 200
    data = res.json()
    assert "Invoice" in data["document_type"]
    assert any(item["label"] == "Total amount" and item["value"] == "$2,450.00" for item in data["insights"])
    assert any(item["date"] == "2027-02-15" for item in data["timeline"])


def test_analyze_scanned_pages_detection():
    pdf_bytes = make_pdf_bytes(["", "Some text on page two about payment terms."])
    res = client.post(
        "/api/analyze",
        files={"file": ("scan.pdf", pdf_bytes, "application/pdf")},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["scanned_pages"] == [1]
    assert data["warning"] is not None


def test_analyze_validation_errors():
    # Wrong extension
    res = client.post("/api/analyze", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert res.status_code == 400

    # Empty file
    res = client.post("/api/analyze", files={"file": ("empty.pdf", b"", "application/pdf")})
    assert res.status_code == 400

    # Missing %PDF- magic header
    res = client.post("/api/analyze", files={"file": ("fake.pdf", b"not-a-pdf", "application/pdf")})
    assert res.status_code == 400

    # Corrupted PDF bytes
    res = client.post("/api/analyze", files={"file": ("bad.pdf", b"%PDF-1.7\ncorrupted", "application/pdf")})
    assert res.status_code == 400

    # Password-protected PDF
    locked = make_pdf_bytes(["Secret"], encrypt_password="pass")
    res = client.post("/api/analyze", files={"file": ("locked.pdf", locked, "application/pdf")})
    assert res.status_code == 400
    assert "Password-protected" in res.json()["detail"]

    # Too many pages (>100)
    many_pages = make_pdf_bytes(["Page text"] * 101)
    res = client.post("/api/analyze", files={"file": ("long.pdf", many_pages, "application/pdf")})
    assert res.status_code == 400
    assert "100 pages" in res.json()["detail"]

    # Oversized (>15MB)
    oversized = b"%PDF-" + (b"0" * MAX_FILE_SIZE)
    res = client.post("/api/analyze", files={"file": ("big.pdf", oversized, "application/pdf")})
    assert res.status_code == 413


def test_ask_endpoint_grounded_answers_and_validation():
    pages = [
        {"page": 1, "text": "The monthly rent is INR 18,000 payable by the 5th of every month."},
        {"page": 2, "text": "The refundable security deposit of INR 40,000 is returned within 30 days of vacating."},
    ]
    res = client.post(
        "/api/ask",
        json={
            "question": "When is the security deposit returned?",
            "pages": pages,
            "history": [{"role": "user", "content": "What is the rent?"}],
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["page"] == 2
    assert "40,000" in data["answer"] or "30 days" in data["answer"]

    # Whitespace-only question rejected
    bad = client.post("/api/ask", json={"question": "   ", "pages": pages})
    assert bad.status_code == 400


def test_ai_rate_limit_gracefully_falls_back_to_local():
    from google.genai.errors import APIError

    pages = [{"page": 1, "text": "Notice period is 45 days written notice before vacating."}]
    rate_limit_err = APIError(429, {"error": {"message": "Quota exceeded", "status": "RESOURCE_EXHAUSTED"}})
    with patch.dict(os.environ, {"GEMINI_API_KEY": "gm-test-dummy"}, clear=False):
        with patch("google.genai.Client") as client_cls:
            client_cls.return_value.models.generate_content.side_effect = rate_limit_err
            result = analyzer.answer_document_question("What is the notice period?", pages)
            assert result["page"] == 1
            assert "45 days" in result["answer"]
            assert result["method"] == "Local grounded extraction"


def test_chat_upload_text_and_pdf():
    # Text file upload
    res = client.post(
        "/api/chat/upload",
        files={"file": ("notes.md", b"# Morph AI\nThis is a sample markdown file.", "text/markdown")},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["filename"] == "notes.md"
    assert data["file_type"] == "md"
    assert "Morph AI" in data["content"]

    # PDF file upload
    pdf_bytes = make_pdf_bytes(["Page 1 content for chatbot demo."])
    res_pdf = client.post(
        "/api/chat/upload",
        files={"file": ("demo.pdf", pdf_bytes, "application/pdf")},
    )
    assert res_pdf.status_code == 200
    pdf_data = res_pdf.json()
    assert pdf_data["file_type"] == "pdf"
    assert pdf_data["page_count"] == 1
    assert "Page 1 content" in pdf_data["content"]

    # Unsupported extension rejected
    bad = client.post(
        "/api/chat/upload",
        files={"file": ("binary.exe", b"MZ", "application/octet-stream")},
    )
    assert bad.status_code == 400


def test_chat_and_stream_endpoints_with_mocked_gemini():
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    analyzer.CONVERSATION_STORE.clear()
    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = SimpleNamespace(
        text="Hola! MorphAI te ayuda a entender documentos."
    )

    with patch.dict(os.environ, {"GEMINI_API_KEY": "gm-test-dummy", "GEMINI_MODEL": "gemini-2.5-flash"}, clear=False):
        with patch("google.genai.Client", return_value=mock_client):
            res = client.post(
                "/api/chat",
                json={
                    "message": "Describe MorphAI",
                    "conversation_id": "session-a",
                    "language": "Spanish",
                    "history": [{"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello!"}],
                    "file_context": {
                        "filename": "sample.txt",
                        "file_type": "txt",
                        "content": "Sample file content",
                    },
                },
            )
            assert res.status_code == 200
            body = res.json()
            assert body["success"] is True
            assert "MorphAI" in body["response"]
            assert body["conversation_id"] == "session-a"
            assert body["language"] == "Spanish"
            assert body["provider"] == "gemini"
            assert body["model"] == "gemini-2.5-flash"

            # Verify session memory isolation: session-a stored turn, session-b is empty
            assert len(analyzer.CONVERSATION_STORE["session-a"]) == 2
            assert "session-b" not in analyzer.CONVERSATION_STORE

    with patch("backend.main.stream_chatbot_reply", return_value=iter(["Hello ", "from MorphAI!"])):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "gm-test-dummy"}, clear=False):
            stream_res = client.post(
                "/api/chat/stream",
                json={"message": "Hello", "conversation_id": "session-a", "language": "auto"},
            )
            assert stream_res.status_code == 200
            assert "Hello " in stream_res.text
            assert "from MorphAI!" in stream_res.text
            assert "[DONE]" in stream_res.text


def test_chat_missing_api_key_and_upstream_error():
    from google.genai.errors import APIError

    with patch.dict(os.environ, {"GEMINI_API_KEY": ""}, clear=False):
        res = client.post("/api/chat", json={"message": "Hello"})
        assert res.status_code == 503
        assert "GEMINI_API_KEY" in res.json()["detail"]

        stream_res = client.post("/api/chat/stream", json={"message": "Hello"})
        assert stream_res.status_code == 503
        assert "GEMINI_API_KEY" in stream_res.json()["detail"]

    auth_err = APIError(401, {"error": {"message": "API_KEY_INVALID gm-secret-123", "status": "UNAUTHENTICATED"}})
    quota_err = APIError(429, {"error": {"message": "Quota exceeded", "status": "RESOURCE_EXHAUSTED"}})
    model_err = APIError(404, {"error": {"message": "Model not found", "status": "NOT_FOUND"}})

    with patch.dict(os.environ, {"GEMINI_API_KEY": "gm-invalid-secret"}, clear=False):
        with patch("google.genai.Client") as client_cls:
            client_cls.return_value.models.generate_content.side_effect = auth_err
            err_res = client.post("/api/chat", json={"message": "Hello"})
            assert err_res.status_code == 502
            detail = err_res.json()["detail"]
            assert "invalid or unauthorized" in detail.lower()
            assert "gm-invalid-secret" not in detail
            assert "gm-secret-123" not in detail

            client_cls.return_value.models.generate_content.side_effect = quota_err
            quota_res = client.post("/api/chat", json={"message": "Hello"})
            assert quota_res.status_code == 429

            client_cls.return_value.models.generate_content.side_effect = model_err
            model_res = client.post("/api/chat", json={"message": "Hello"})
            assert model_res.status_code == 502
            assert "model" in model_res.json()["detail"].lower()
