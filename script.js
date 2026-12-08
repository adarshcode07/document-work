const navbar = document.querySelector(".navbar");
const menuToggle = document.getElementById("menuToggle");
const navLinks = document.getElementById("navLinks");
const links = document.querySelectorAll(".nav-links a");

function setMenuOpen(isOpen) {
    if (!navLinks || !menuToggle) return;
    navLinks.classList.toggle("open", isOpen);
    menuToggle.textContent = isOpen ? "✕" : "☰";
    menuToggle.setAttribute("aria-expanded", String(isOpen));
}

function setActiveLink(targetHref) {
    links.forEach(item => {
        item.classList.toggle("active", item.getAttribute("href") === targetHref);
    });
}

if (menuToggle && navLinks) {
    // Open and close mobile navigation
    menuToggle.addEventListener("click", () => {
        const willOpen = !navLinks.classList.contains("open");
        setMenuOpen(willOpen);
    });

    // Update active link and close mobile menu after selecting a section
    links.forEach(link => {
        link.addEventListener("click", () => {
            setActiveLink(link.getAttribute("href"));
            setMenuOpen(false);
        });
    });

    // Close mobile menu when clicking outside the navbar
    document.addEventListener("click", event => {
        if (navbar && !navbar.contains(event.target) && navLinks.classList.contains("open")) {
            setMenuOpen(false);
        }
    });

    // Close mobile menu using Escape
    document.addEventListener("keydown", event => {
        if (event.key === "Escape" && navLinks.classList.contains("open")) {
            setMenuOpen(false);
            menuToggle.focus();
        }
    });

    // Reset mobile menu state when resizing to desktop width
    const desktopQuery = window.matchMedia("(min-width: 701px)");
    const handleViewportChange = event => {
        if (event.matches) {
            setMenuOpen(false);
        }
    };
    if (desktopQuery.addEventListener) {
        desktopQuery.addEventListener("change", handleViewportChange);
    }
}

// Keep active navigation link synced with visible section while scrolling
if ("IntersectionObserver" in window) {
    const trackedSections = ["home", "morphweb", "about"]
        .map(id => document.getElementById(id))
        .filter(Boolean);

    const observer = new IntersectionObserver(
        entries => {
            entries.forEach(entry => {
                if (entry.isIntersecting) {
                    setActiveLink("#" + entry.target.id);
                }
            });
        },
        { rootMargin: "-35% 0px -55% 0px", threshold: 0 }
    );

    trackedSections.forEach(section => observer.observe(section));
}

// ===================================
// MORPH AI MULTILINGUAL CHATBOT WIDGET
// ===================================
(function initMorphChatbot() {
    if (document.getElementById("morphChatbotRoot")) return;

    const root = document.createElement("div");
    root.id = "morphChatbotRoot";
    root.className = "morph-chatbot-root";

    root.innerHTML = `
        <button type="button" class="morph-chatbot-fab" id="morphChatFab" aria-expanded="false" aria-controls="morphChatPanel">
            <span class="morph-chatbot-fab-dot" aria-hidden="true"></span>
            <span>Ask Morph AI</span>
        </button>
        <section class="morph-chatbot-panel" id="morphChatPanel" role="dialog" aria-label="Morph AI Assistant" hidden>
            <header class="morph-chatbot-header">
                <div class="morph-chatbot-title-wrap">
                    <div class="morph-chatbot-title">Morph AI Assistant</div>
                    <div class="morph-chatbot-subtitle">Multilingual · Answers &amp; File Demo</div>
                </div>
                <div class="morph-chatbot-controls">
                    <select id="morphChatLang" class="morph-chatbot-lang" aria-label="Response language">
                        <option value="auto">Auto Lang</option>
                        <option value="English">English</option>
                        <option value="Hindi">हिन्दी (Hindi)</option>
                        <option value="Spanish">Español</option>
                        <option value="French">Français</option>
                        <option value="German">Deutsch</option>
                        <option value="Arabic">العربية</option>
                        <option value="Bengali">বাংলা</option>
                        <option value="Tamil">தமிழ்</option>
                        <option value="Japanese">日本語</option>
                        <option value="Chinese">中文</option>
                    </select>
                    <button type="button" class="morph-chatbot-close" id="morphChatClose" aria-label="Close chat">✕</button>
                </div>
            </header>
            <div class="morph-chatbot-messages" id="morphChatMessages"></div>
            <div class="morph-chatbot-quick" id="morphChatQuick">
                <button type="button" class="morph-chatbot-chip" data-prompt="Describe Morph AI and its features briefly.">Explain Morph AI</button>
                <button type="button" class="morph-chatbot-chip" data-prompt="Briefly demonstrate all the files in this project and what each one does.">Demo project files</button>
                <button type="button" class="morph-chatbot-chip" data-prompt="What languages and file types do you support?">Capabilities</button>
            </div>
            <div class="morph-chatbot-file-bar" id="morphChatFileBar" hidden>
                <span id="morphChatFileName"></span>
                <button type="button" class="morph-chatbot-file-remove" id="morphChatFileRemove" aria-label="Remove attached file">✕</button>
            </div>
            <form class="morph-chatbot-input-area" id="morphChatForm">
                <input type="file" id="morphChatFileInput" accept=".pdf,.txt,.md,.csv,.json,.html,.htm,.css,.js,.ts,.py,.xml,.yaml,.yml,.log" hidden>
                <button type="button" class="morph-chatbot-attach" id="morphChatAttach" title="Attach a file to demonstrate" aria-label="Attach a file">📎</button>
                <textarea id="morphChatInput" class="morph-chatbot-textarea" rows="1" placeholder="Ask anything in any language, or attach a file..."></textarea>
                <button type="submit" class="morph-chatbot-send" id="morphChatSend">Send</button>
            </form>
        </section>
    `;

    document.body.appendChild(root);

    const fab = document.getElementById("morphChatFab");
    const panel = document.getElementById("morphChatPanel");
    const closeBtn = document.getElementById("morphChatClose");
    const langSelect = document.getElementById("morphChatLang");
    const messagesEl = document.getElementById("morphChatMessages");
    const quickEl = document.getElementById("morphChatQuick");
    const fileBar = document.getElementById("morphChatFileBar");
    const fileNameEl = document.getElementById("morphChatFileName");
    const fileRemoveBtn = document.getElementById("morphChatFileRemove");
    const fileInput = document.getElementById("morphChatFileInput");
    const attachBtn = document.getElementById("morphChatAttach");
    const form = document.getElementById("morphChatForm");
    const input = document.getElementById("morphChatInput");
    const sendBtn = document.getElementById("morphChatSend");

    let history = [];
    let attachedFile = null;
    let isStreaming = false;
    const conversationId = (window.crypto && typeof window.crypto.randomUUID === "function")
        ? window.crypto.randomUUID()
        : `morph-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
    const API_BASE = window.location.protocol === "file:" ? "http://127.0.0.1:8001" : "";

    function escapeHtml(str) {
        return str
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function formatAssistantText(raw) {
        const escaped = escapeHtml(raw);
        const lines = escaped.split(/\r?\n/);
        let html = "";
        let inList = false;

        for (const line of lines) {
            const bulletMatch = line.match(/^\s*[-*•]\s+(.*)$/);
            if (bulletMatch) {
                if (!inList) {
                    html += "<ul>";
                    inList = true;
                }
                html += `<li>${applyInlineFormatting(bulletMatch[1])}</li>`;
            } else {
                if (inList) {
                    html += "</ul>";
                    inList = false;
                }
                if (line.trim() === "") {
                    html += "<br>";
                } else {
                    html += `<div>${applyInlineFormatting(line)}</div>`;
                }
            }
        }
        if (inList) html += "</ul>";
        return html;
    }

    function applyInlineFormatting(text) {
        return text
            .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
            .replace(/`([^`]+)`/g, "<code>$1</code>");
    }

    function appendMessage(role, content) {
        const msg = document.createElement("div");
        msg.className = `morph-chatbot-msg ${role}`;
        if (role === "assistant") {
            msg.innerHTML = formatAssistantText(content);
        } else {
            msg.textContent = content;
        }
        messagesEl.appendChild(msg);
        messagesEl.scrollTop = messagesEl.scrollHeight;
        return msg;
    }

    function setOpen(open) {
        panel.hidden = !open;
        fab.setAttribute("aria-expanded", String(open));
        if (open) {
            if (messagesEl.children.length === 0) {
                appendMessage(
                    "assistant",
                    "Hello! I am Morph AI Assistant. Ask me any question in any language, or attach a file (PDF, TXT, MD, JSON, code) and I will briefly demonstrate it for you."
                );
            }
            input.focus();
        }
    }

    fab.addEventListener("click", () => setOpen(panel.hidden));
    closeBtn.addEventListener("click", () => setOpen(false));

    document.addEventListener("keydown", event => {
        if (event.key === "Escape" && !panel.hidden) {
            setOpen(false);
        }
    });

    quickEl.addEventListener("click", event => {
        const chip = event.target.closest(".morph-chatbot-chip");
        if (!chip || isStreaming) return;
        const prompt = chip.getAttribute("data-prompt");
        if (prompt) sendMessage(prompt);
    });

    attachBtn.addEventListener("click", () => fileInput.click());

    fileRemoveBtn.addEventListener("click", () => {
        attachedFile = null;
        fileBar.hidden = true;
        fileNameEl.textContent = "";
        fileInput.value = "";
    });

    async function handleFileUpload(file) {
        if (!file) return;
        const formData = new FormData();
        formData.append("file", file);

        fileBar.hidden = false;
        fileNameEl.textContent = `Uploading ${file.name}...`;

        try {
            const res = await fetch(`${API_BASE}/api/chat/upload`, {
                method: "POST",
                body: formData,
            });
            const data = await res.json();
            if (!res.ok) {
                throw new Error(data.detail || "Unable to read this file.");
            }
            attachedFile = {
                filename: data.filename,
                file_type: data.file_type,
                page_count: data.page_count,
                content: data.content,
            };
            const pageLabel = data.page_count ? ` · ${data.page_count} page(s)` : "";
            fileNameEl.textContent = `📎 ${data.filename} (${data.file_type}${pageLabel})`;

            if (!input.value.trim() && !isStreaming) {
                sendMessage(`Briefly demonstrate the file "${data.filename}": what it is, its purpose, and key highlights.`);
            }
        } catch (err) {
            attachedFile = null;
            fileBar.hidden = true;
            appendMessage("assistant", `Could not load file: ${err.message}`);
        }
    }

    fileInput.addEventListener("change", () => {
        if (fileInput.files && fileInput.files[0]) {
            handleFileUpload(fileInput.files[0]);
        }
    });

    panel.addEventListener("dragover", event => {
        event.preventDefault();
    });

    panel.addEventListener("drop", event => {
        event.preventDefault();
        if (event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files[0]) {
            handleFileUpload(event.dataTransfer.files[0]);
        }
    });

    input.addEventListener("input", () => {
        input.style.height = "auto";
        input.style.height = Math.min(input.scrollHeight, 110) + "px";
    });

    input.addEventListener("keydown", event => {
        if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            form.requestSubmit();
        }
    });

    async function sendMessage(textOverride) {
        const text = (typeof textOverride === "string" ? textOverride : input.value).trim();
        if (!text || isStreaming) return;

        if (typeof textOverride !== "string") {
            input.value = "";
            input.style.height = "auto";
        }

        appendMessage("user", text);
        const assistantEl = appendMessage("assistant", "");
        assistantEl.innerHTML = '<div class="morph-chatbot-typing" aria-label="Morph AI is typing"><span></span><span></span><span></span></div>';

        isStreaming = true;
        sendBtn.disabled = true;
        sendBtn.textContent = "...";
        quickEl.querySelectorAll("button").forEach(btn => {
            btn.disabled = true;
        });

        const payload = {
            message: text,
            conversation_id: conversationId,
            history: history.slice(-10),
            language: langSelect.value,
            file_context: attachedFile,
        };

        let fullReply = "";
        let streamError = null;
        try {
            const response = await fetch(`${API_BASE}/api/chat/stream`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            });

            if (!response.ok) {
                let detail = "Unable to get a response from the AI service.";
                try {
                    const errData = await response.json();
                    if (errData && errData.detail) detail = errData.detail;
                } catch (_) {
                    // Keep default error message
                }
                throw new Error(detail);
            }

            if (!response.body) {
                throw new Error("Streaming unsupported by browser");
            }

            const reader = response.body.getReader();
            const decoder = new TextDecoder();
            let buffer = "";

            while (true) {
                const { value, done } = await reader.read();
                if (done) break;
                buffer += decoder.decode(value, { stream: true });

                const events = buffer.split("\n\n");
                buffer = events.pop() || "";

                for (const evt of events) {
                    const line = evt.trim();
                    if (!line.startsWith("data:")) continue;
                    const dataStr = line.slice(5).trim();
                    if (dataStr === "[DONE]") continue;
                    try {
                        const parsed = JSON.parse(dataStr);
                        if (parsed.error) {
                            streamError = parsed.error;
                            break;
                        }
                        if (parsed.delta) {
                            fullReply += parsed.delta;
                            assistantEl.innerHTML = formatAssistantText(fullReply);
                            messagesEl.scrollTop = messagesEl.scrollHeight;
                        }
                    } catch (_) {
                        // Ignore malformed SSE chunk
                    }
                }
                if (streamError) break;
            }

            if (streamError) {
                throw new Error(streamError);
            }
            if (!fullReply) {
                throw new Error("No response received from AI.");
            }
        } catch (streamErr) {
            if (streamErr.message === "Streaming unsupported by browser") {
                try {
                    const fallbackRes = await fetch(`${API_BASE}/api/chat`, {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify(payload),
                    });
                    const data = await fallbackRes.json();
                    if (!fallbackRes.ok) {
                        throw new Error(data.detail || "Unable to get a response.");
                    }
                    fullReply = data.response || data.reply || "No response received from AI.";
                    assistantEl.innerHTML = formatAssistantText(fullReply);
                } catch (fallbackErr) {
                    assistantEl.className = "morph-chatbot-msg error";
                    assistantEl.textContent = fallbackErr.message || "Unable to reach the Morph AI backend.";
                }
            } else {
                assistantEl.className = "morph-chatbot-msg error";
                assistantEl.textContent = streamErr.message || "Unable to reach the Morph AI backend.";
            }
        } finally {
            if (fullReply && !streamError) {
                history.push({ role: "user", content: text });
                history.push({ role: "assistant", content: fullReply });
                if (history.length > 20) history = history.slice(-20);
            }
            isStreaming = false;
            sendBtn.disabled = false;
            sendBtn.textContent = "Send";
            quickEl.querySelectorAll("button").forEach(btn => {
                btn.disabled = false;
            });
            messagesEl.scrollTop = messagesEl.scrollHeight;
        }
    }

    form.addEventListener("submit", event => {
        event.preventDefault();
        sendMessage();
    });
})();
