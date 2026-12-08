"""Document analysis, structured extraction, and grounded Q&A for MorphDocs."""

from __future__ import annotations

import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any

logger = logging.getLogger("morphai.analyzer")

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does",
    "for", "from", "how", "i", "if", "in", "is", "it", "me", "my", "of",
    "on", "or", "our", "should", "that", "the", "their", "them", "there",
    "these", "this", "to", "us", "was", "we", "what", "when", "where",
    "which", "who", "why", "will", "with", "would", "you", "your",
}

CURRENCY_RE = r"(?:INR|Rs\.?|₹|\$|USD|EUR|€)"

INSIGHT_RULES = [
    (
        "Monthly rent",
        "₹",
        [
            r"monthly (?:base )?rent (?:payable by (?:the )?\w+ )?is " + CURRENCY_RE + r"\s*([\d,]+(?:\.\d{1,2})?)",
            r"(?:monthly|base) rent(?:\s*[:\-]|\s+of|\s+is|\s+shall be)\s*" + CURRENCY_RE + r"\s*([\d,]+(?:\.\d{1,2})?)",
            CURRENCY_RE + r"\s*([\d,]+(?:\.\d{1,2})?)\s*(?:per month|\/month|monthly)\s*(?:as\s+)?rent",
        ],
        "",
        "",
    ),
    (
        "Security deposit",
        "◇",
        [
            r"(?:refundable )?security deposit(?:\s*[:\-]|\s+of|\s+is|\s+shall be)\s*" + CURRENCY_RE + r"\s*([\d,]+(?:\.\d{1,2})?)",
            r"deposit(?:\s*amount)?(?:\s*[:\-]|\s+of|\s+is)\s*" + CURRENCY_RE + r"\s*([\d,]+(?:\.\d{1,2})?)",
        ],
        "",
        "",
    ),
    (
        "Notice period",
        "◷",
        [
            r"at least (\d+)\s*(?:calendar\s+)?days['’]?\s*(?:prior\s+)?written notice",
            r"notice period(?:\s*[:\-]|\s+of|\s+is|\s+shall be)\s*(\d+)\s*(days?|months?)",
            r"(\d+)\s*(days?|months?)\s*(?:prior\s+)?written notice",
        ],
        "",
        " days",
    ),
    (
        "Duration",
        "▦",
        [
            r"agreed term is (\d+)\s*(months?|years?)",
            r"(?:term|duration|tenure|period) of (?:this )?(?:agreement|lease|contract)(?:\s*[:\-]|\s+is|\s+shall be)\s*(\d+)\s*(months?|years?)",
            r"valid for (?:a period of )?(\d+)\s*(months?|years?)",
        ],
        "",
        " months",
    ),
    (
        "Monthly maintenance",
        "▤",
        [
            r"contribute " + CURRENCY_RE + r"\s*([\d,]+(?:\.\d{1,2})?) per month toward (?:common-area )?maintenance",
            r"maintenance(?: charges?| fee)?(?:\s*[:\-]|\s+of|\s+is|\s+payable)?\s*" + CURRENCY_RE + r"\s*([\d,]+(?:\.\d{1,2})?)",
        ],
        "",
        "",
    ),
    (
        "Late payment charge",
        "⚠",
        [
            r"late (?:payment )?(?:charge|fee|penalty)(?:\s*[:\-]|\s+of|\s+is)\s*" + CURRENCY_RE + r"\s*([\d,]+(?:\.\d{1,2})?)",
            r"(?:early departure|termination|cancellation) (?:charge|fee|penalty)(?:\s*[:\-]|\s+of|\s+attracts(?:\s+an?)?)\s*" + CURRENCY_RE + r"\s*([\d,]+(?:\.\d{1,2})?)",
        ],
        "",
        "",
    ),
    (
        "Total amount",
        "₹",
        [
            r"(?:total(?: amount)?|grand total|amount due|invoice total|total payable)(?:\s*[:\-]|\s+is|\s+of)?\s*" + CURRENCY_RE + r"\s*([\d,]+(?:\.\d{1,2})?)",
        ],
        "",
        "",
    ),
    (
        "Compensation",
        "₹",
        [
            r"(?:annual|monthly)?\s*(?:salary|compensation|stipend|retainer|fee)(?:\s*[:\-]|\s+of|\s+is|\s+shall be)\s*" + CURRENCY_RE + r"\s*([\d,]+(?:\.\d{1,2})?)",
        ],
        "",
        "",
    ),
]

CLAUSE_CATEGORIES = [
    (
        "Termination & notice",
        r"\b(terminat\w*|written notice|early departure|vacate|cancel\w*)\b",
        True,
    ),
    (
        "Security deposit & refunds",
        r"\b(security deposit|refund\w*|deduction\w*|handover)\b",
        False,
    ),
    (
        "Fees, penalties & charges",
        r"\b(late (?:payment|fee)|penalty|penalties|charge|attracts|forfeit|interest)\b",
        True,
    ),
    (
        "Payment obligations",
        r"\b(rent|maintenance|payable|invoice|payment due|installment|utilities)\b",
        False,
    ),
    (
        "Renewal & lock-in",
        r"\b(auto-?renew\w*|renewal|lock-?in|minimum occupation|extension)\b",
        True,
    ),
    (
        "Confidentiality & liability",
        r"\b(confidential\w*|non-disclosure|indemnif\w*|liability|governing law|arbitration)\b",
        False,
    ),
]

DATE_PATTERNS = [
    (
        r"\b(\d{1,2}\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{4})\b",
        "Date milestone",
    ),
    (
        r"\b((?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s*\d{4})\b",
        "Date milestone",
    ),
    (
        r"\b(\d{4}-\d{2}-\d{2})\b",
        "Scheduled date",
    ),
    (
        r"\b(\d{1,2}(?:st|nd|rd|th)\s+of\s+(?:every|each)\s+month)\b",
        "Recurring monthly deadline",
    ),
    (
        r"\b(within\s+\d+\s+(?:calendar\s+)?days)\b",
        "Action deadline",
    ),
]


def _clean_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _detect_currency_symbol(matched_text: str) -> str:
    if "₹" in matched_text or re.search(r"\b(?:INR|Rs\.?)\b", matched_text, re.IGNORECASE):
        return "₹"
    if "$" in matched_text or re.search(r"\bUSD\b", matched_text, re.IGNORECASE):
        return "$"
    if "€" in matched_text or re.search(r"\bEUR\b", matched_text, re.IGNORECASE):
        return "€"
    return "₹"


def _split_sentences(text: str) -> list[str]:
    normalized = _clean_whitespace(text)
    if not normalized:
        return []
    parts = re.split(r"(?<=[.!?])\s+", normalized)
    return [part.strip() for part in parts if len(part.strip()) >= 15]


def classify_document(pages: list[dict[str, Any]]) -> str:
    combined = " ".join(page["text"] for page in pages[:5]).lower()
    if any(word in combined for word in ("rent", "tenant", "resident", "landlord", "lease", "premises", "security deposit")):
        return "Rental / Lease Agreement"
    if any(word in combined for word in ("invoice", "bill to", "amount due", "subtotal", "tax", "gst")):
        return "Invoice / Billing Statement"
    if any(word in combined for word in ("employment", "employee", "employer", "salary", "probation", "offer letter")):
        return "Employment / Offer Agreement"
    if any(word in combined for word in ("confidential", "non-disclosure", "indemnify", "agreement", "parties", "governing law")):
        return "Legal Contract / Agreement"
    if any(word in combined for word in ("policy", "privacy", "terms of service", "compliance", "notice")):
        return "Policy / Official Notice"
    return "PDF Document"


def extract_insights(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Extract key financial, duration, and obligation metrics with page references."""
    insights: list[dict[str, Any]] = []
    seen_labels: set[str] = set()

    for label, icon, patterns, default_prefix, default_suffix in INSIGHT_RULES:
        if label in seen_labels:
            continue
        for page in pages:
            clean_text = _clean_whitespace(page["text"])
            if not clean_text:
                continue
            matched = False
            for pattern in patterns:
                match = re.search(pattern, clean_text, re.IGNORECASE)
                if not match:
                    continue
                raw_value = match.group(1)
                unit = match.group(2) if match.lastindex and match.lastindex >= 2 else ""
                matched_str = match.group(0)

                if label in {"Monthly rent", "Security deposit", "Monthly maintenance", "Late payment charge", "Total amount", "Compensation"}:
                    value = _detect_currency_symbol(matched_str) + raw_value
                elif unit:
                    value = f"{raw_value} {unit.lower()}"
                else:
                    value = f"{default_prefix}{raw_value}{default_suffix}"

                insights.append({
                    "label": label,
                    "value": value,
                    "icon": icon,
                    "page": page["page"],
                    "evidence": matched_str,
                })
                seen_labels.add(label)
                matched = True
                break
            if matched:
                break

    return insights


def extract_clauses_and_alerts(pages: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Identify important clauses and risk/attention conditions across pages."""
    clauses: list[dict[str, Any]] = []
    alerts: list[dict[str, Any]] = []
    seen_snippets: set[str] = set()

    for title, pattern, is_alert_candidate in CLAUSE_CATEGORIES:
        for page in pages:
            for sentence in _split_sentences(page["text"]):
                if not re.search(pattern, sentence, re.IGNORECASE):
                    continue
                key = sentence[:80].lower()
                if key in seen_snippets:
                    continue
                seen_snippets.add(key)

                trimmed = sentence if len(sentence) <= 240 else sentence[:237].rstrip() + "..."
                clauses.append({
                    "title": title,
                    "summary": trimmed,
                    "page": page["page"],
                    "evidence": trimmed,
                })

                if is_alert_candidate and len(alerts) < 4:
                    amount_match = re.search(CURRENCY_RE + r"\s*([\d,]+(?:\.\d{1,2})?)", sentence, re.IGNORECASE)
                    amount_text = ""
                    if amount_match:
                        amount_text = _detect_currency_symbol(amount_match.group(0)) + amount_match.group(1)
                    alerts.append({
                        "title": title,
                        "description": trimmed if len(trimmed) <= 130 else trimmed[:127].rstrip() + "...",
                        "amount": amount_text or f"Page {page['page']}",
                        "page": page["page"],
                    })
                break
        if len(clauses) >= 6:
            break

    return clauses, alerts


def extract_timeline(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Extract dates, recurring schedules, and action deadlines."""
    timeline: list[dict[str, Any]] = []
    seen_dates: set[str] = set()

    for page in pages:
        for sentence in _split_sentences(page["text"]):
            for pattern, fallback_label in DATE_PATTERNS:
                for match in re.finditer(pattern, sentence, re.IGNORECASE):
                    date_str = _clean_whitespace(match.group(1))
                    norm = date_str.lower()
                    if norm in seen_dates:
                        continue
                    seen_dates.add(norm)
                    description = sentence if len(sentence) <= 160 else sentence[:157].rstrip() + "..."
                    timeline.append({
                        "date": date_str,
                        "label": description or fallback_label,
                        "page": page["page"],
                    })
                    if len(timeline) >= 8:
                        return timeline
    return timeline


def build_local_summary(
    doc_type: str,
    page_count: int,
    insights: list[dict[str, Any]],
    clauses: list[dict[str, Any]],
    pages: list[dict[str, Any]],
    scanned_pages: list[int],
) -> str:
    parts: list[str] = []
    if insights:
        highlights = ", ".join(f"{item['label'].lower()} ({item['value']})" for item in insights[:4])
        parts.append(f"This {doc_type.lower()} spans {page_count} page{'s' if page_count != 1 else ''} and specifies {highlights}.")
    else:
        first_sentences: list[str] = []
        for page in pages:
            for sentence in _split_sentences(page["text"]):
                first_sentences.append(sentence)
                if len(first_sentences) >= 2:
                    break
            if len(first_sentences) >= 2:
                break
        if first_sentences:
            parts.append(" ".join(first_sentences))
        else:
            parts.append(f"Processed {page_count} page{'s' if page_count != 1 else ''} of this {doc_type.lower()}.")

    if clauses and insights:
        parts.append(f"Key sections include {clauses[0]['title'].lower()}" + (f" and {clauses[1]['title'].lower()}." if len(clauses) > 1 else "."))

    if scanned_pages:
        page_list = ", ".join(str(p) for p in scanned_pages[:5])
        suffix = "..." if len(scanned_pages) > 5 else ""
        parts.append(f"Note: page{'s' if len(scanned_pages) != 1 else ''} {page_list}{suffix} contained no selectable text and may be scanned images requiring OCR.")

    return " ".join(parts)


def build_suggested_questions(insights: list[dict[str, Any]], clauses: list[dict[str, Any]], timeline: list[dict[str, Any]]) -> list[str]:
    questions: list[str] = []
    labels = {item["label"].lower() for item in insights}
    if "security deposit" in labels:
        questions.append("When and how is the security deposit refunded?")
    if "notice period" in labels or any("termination" in c["title"].lower() for c in clauses):
        questions.append("What notice period or early termination terms apply?")
    if "monthly rent" in labels or "monthly maintenance" in labels:
        questions.append("What are the recurring monthly payments and fees?")
    if "late payment charge" in labels:
        questions.append("What penalties or late payment charges apply?")
    if timeline:
        questions.append("What key dates or deadlines are mentioned in this document?")
    if not questions:
        questions = [
            "What is the main purpose and scope of this document?",
            "What obligations, fees, or deadlines should I pay attention to?",
            "What are the termination or cancellation conditions?",
        ]
    return questions[:5]


def _tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [w for w in words if w not in STOPWORDS and len(w) > 1]


def answer_question_locally(question: str, pages: list[dict[str, Any]]) -> dict[str, Any]:
    """Answer a user question grounded strictly in extracted document sentences."""
    q_tokens = _tokenize(question)
    if not q_tokens:
        q_tokens = re.findall(r"[a-z0-9]+", question.lower())

    scored: list[tuple[float, int, str]] = []
    for page in pages:
        page_num = int(page.get("page", 1))
        text = str(page.get("text", "") or "")
        for sentence in _split_sentences(text):
            s_lower = sentence.lower()
            s_tokens = set(_tokenize(sentence))
            overlap = sum(1.0 for tok in q_tokens if tok in s_tokens)
            substring_bonus = sum(0.4 for tok in q_tokens if tok in s_lower)
            if overlap + substring_bonus <= 0:
                continue
            numeric_bonus = 0.25 if re.search(r"\d", sentence) else 0.0
            score = overlap + substring_bonus + numeric_bonus
            scored.append((score, page_num, sentence))

    if not scored:
        non_empty_pages = [p for p in pages if str(p.get("text", "")).strip()]
        if not non_empty_pages:
            return {
                "answer": "No selectable text was found in this document, so questions cannot be answered without OCR.",
                "page": 1,
                "evidence": "",
                "method": "Local grounded extraction",
            }
        return {
            "answer": "I could not find a specific passage matching that question in the extracted document text. Try rephrasing with terms from the document.",
            "page": int(non_empty_pages[0].get("page", 1)),
            "evidence": "",
            "method": "Local grounded extraction",
        }

    scored.sort(key=lambda item: item[0], reverse=True)
    top_score, best_page, best_sentence = scored[0]

    supporting = [best_sentence]
    for score, p_num, sent in scored[1:4]:
        if sent not in supporting and score >= max(1.0, top_score * 0.65):
            supporting.append(sent)
            if len(supporting) >= 2:
                break

    answer_text = " ".join(supporting)
    return {
        "answer": answer_text,
        "page": best_page,
        "evidence": best_sentence,
        "method": "Local grounded extraction",
    }


def get_ai_provider_info() -> tuple[str | None, str | None]:
    """Return active configured AI provider name and model without exposing secrets."""
    if os.getenv("OPENAI_API_KEY"):
        return "openai", os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    if os.getenv("GEMINI_API_KEY"):
        return "gemini", os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
    return None, None


def _call_ai_chat(messages: list[dict[str, str]], max_tokens: int = 500) -> str | None:
    provider, model = get_ai_provider_info()
    if not provider or not model:
        return None

    try:
        timeout = float(os.getenv("AI_TIMEOUT_SECONDS", "15"))
    except ValueError:
        timeout = 15.0

    for attempt in range(3):
        try:
            if provider == "openai":
                base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
                url = f"{base_url}/chat/completions"
                payload = json.dumps({
                    "model": model,
                    "messages": messages,
                    "temperature": 0.2,
                    "max_tokens": max_tokens,
                }).encode("utf-8")
                req = urllib.request.Request(
                    url,
                    data=payload,
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                return body["choices"][0]["message"]["content"].strip()

            if provider == "gemini":
                api_key = os.environ["GEMINI_API_KEY"]
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
                system_text = "\n".join(m["content"] for m in messages if m["role"] == "system")
                contents = [
                    {
                        "role": "model" if m["role"] == "assistant" else "user",
                        "parts": [{"text": m["content"]}],
                    }
                    for m in messages
                    if m["role"] != "system"
                ]
                payload_dict: dict[str, Any] = {
                    "contents": contents,
                    "generationConfig": {"temperature": 0.2, "maxOutputTokens": max_tokens},
                }
                if system_text:
                    payload_dict["systemInstruction"] = {"parts": [{"text": system_text}]}
                req = urllib.request.Request(
                    url,
                    data=json.dumps(payload_dict).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                return body["candidates"][0]["content"]["parts"][0]["text"].strip()

        except urllib.error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(0.8 * (2 ** attempt))
                continue
            logger.warning("AI provider returned HTTP %s; falling back to local engine.", exc.code)
            return None
        except (urllib.error.URLError, TimeoutError, KeyError, IndexError, ValueError) as exc:
            logger.warning("AI call failed (%s); falling back to local engine.", type(exc).__name__)
            return None

    return None


def _build_document_context(pages: list[dict[str, Any]], max_chars: int = 12000) -> str:
    chunks: list[str] = []
    total = 0
    for page in pages:
        text = _clean_whitespace(str(page.get("text", "") or ""))
        if not text:
            continue
        block = f"[Page {page.get('page', '?')}] {text}"
        if total + len(block) > max_chars:
            remaining = max_chars - total
            if remaining > 120:
                chunks.append(block[:remaining] + "...")
            break
        chunks.append(block)
        total += len(block)
    return "\n\n".join(chunks)


def analyze_pages(pages: list[dict[str, Any]], scanned_pages: list[int]) -> dict[str, Any]:
    """Run local structured extraction and optionally enhance summary with configured AI."""
    doc_type = classify_document(pages)
    insights = extract_insights(pages)
    clauses, alerts = extract_clauses_and_alerts(pages)
    timeline = extract_timeline(pages)
    summary = build_local_summary(doc_type, len(pages), insights, clauses, pages, scanned_pages)
    suggested_questions = build_suggested_questions(insights, clauses, timeline)

    method = "Rule-based extraction"
    ai_used = False

    provider, _ = get_ai_provider_info()
    context = _build_document_context(pages)
    if provider and context:
        ai_prompt = [
            {
                "role": "system",
                "content": (
                    "You are MorphDocs, an accurate document understanding assistant. "
                    "Summarize the provided document excerpts in 2-4 plain, objective sentences. "
                    "Only state facts directly present in the excerpts."
                ),
            },
            {"role": "user", "content": context},
        ]
        ai_summary = _call_ai_chat(ai_prompt, max_tokens=260)
        if ai_summary:
            summary = ai_summary
            method = f"Hybrid extraction + {provider.upper()} AI"
            ai_used = True

    return {
        "document_type": doc_type,
        "insights": insights,
        "summary": summary,
        "clauses": clauses,
        "alerts": alerts,
        "timeline": timeline,
        "suggested_questions": suggested_questions,
        "method": method,
        "ai_used": ai_used,
    }


def answer_document_question(
    question: str,
    pages: list[dict[str, Any]],
    history: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Answer a question over extracted PDF pages using configured AI or local grounded fallback."""
    local_result = answer_question_locally(question, pages)
    provider, _ = get_ai_provider_info()
    context = _build_document_context(pages)

    if not provider or not context:
        return local_result

    messages: list[dict[str, str]] = [
        {
            "role": "system",
            "content": (
                "You are MorphDocs, a document Q&A assistant. Answer the user's question using ONLY "
                "the provided document pages. Always include the page number(s) you rely on. "
                "Respond as compact JSON with keys: answer (string), page (integer)."
            ),
        },
        {"role": "user", "content": f"Document content:\n{context}"},
    ]

    if history:
        for turn in history[-4:]:
            role = turn.get("role")
            content = str(turn.get("content", "")).strip()
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content[:500]})

    messages.append({"role": "user", "content": question})

    raw = _call_ai_chat(messages, max_tokens=320)
    if not raw:
        return local_result

    try:
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE)
        parsed = json.loads(cleaned)
        answer_text = str(parsed.get("answer", "")).strip()
        cited_page = int(parsed.get("page", local_result["page"]))
        valid_pages = {int(p.get("page", 1)) for p in pages}
        if cited_page not in valid_pages:
            cited_page = local_result["page"]
        if answer_text:
            return {
                "answer": answer_text,
                "page": cited_page,
                "evidence": local_result.get("evidence", ""),
                "method": f"{provider.upper()} AI + document context",
            }
    except (ValueError, TypeError):
        return {
            "answer": raw,
            "page": local_result["page"],
            "evidence": local_result.get("evidence", ""),
            "method": f"{provider.upper()} AI + document context",
        }

    return local_result
