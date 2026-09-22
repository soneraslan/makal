/* ═══════════════════════════════════════════════════════════
   Akademik Yazım Asistanı - Frontend Uygulama Mantığı
   ═══════════════════════════════════════════════════════════ */

const API_BASE = window.location.origin;
let currentTool = null;
let fimDebounceTimer = null;
let wsConnection = null;
let lastOutput = "";
let fimRequestId = 0;
let ghostRange = null;
const fimHistory = [];

// Zaman aşımı korumalı fetch (Sonsuz takılmayı engeller)
async function fetchWithTimeout(resource, options = {}) {
    const { timeout = 3000 } = options;
    const controller = new AbortController();
    const id = setTimeout(() => controller.abort(), timeout);
    try {
        const response = await fetch(resource, {
            ...options,
            signal: controller.signal
        });
        clearTimeout(id);
        return response;
    } catch (error) {
        clearTimeout(id);
        throw error;
    }
}

// ─── Başlangıç ─────────────────────────────────────────────────────────
document.addEventListener("DOMContentLoaded", () => {
    createToastContainer();
    initEditor();
    initUploadZone();
    initAgentConfigs();
    
    // Asenkron yüklemeler - biri takılsa bile diğeri çalışır
    loadModels();
    loadDocStats();
    refreshSystemStatus();
    initWebSocket();
});

// ─── Model Yükleme ─────────────────────────────────────────────────────
async function loadModels() {
    const fimSelect = document.getElementById("fim-model");
    const ragSelect = document.getElementById("rag-model");
    const regionSelect = document.getElementById("region-model");
    const providerAwareModels = typeof window.loadProvidersAndModels === "function";

    const populateSelect = (select, values, prefix = "") => {
        if (!select) return;
        select.innerHTML = "";
        values.forEach(value => {
            const label = prefix ? `${prefix} ${value}` : value;
            select.add(new Option(label, value));
        });
    };

    try {
        const resp = await fetchWithTimeout(`${API_BASE}/api/models`, { timeout: 15000, cache: "no-store" });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const data = await resp.json();
        const models = data.models || data || {};
        const ollamaModels = Array.isArray(models.ollama) ? models.ollama : (Array.isArray(models) ? models : []);

        const defaultModels = ollamaModels.length ? ollamaModels : ["llama3.2:3b", "qwen2.5:3b"];

        // Provider-aware workspace kodu menüleri kendi kurallarına göre doldurur.
        // Bu yükleyici geç dönerse onun seçimini ezmemeli.
        if (!providerAwareModels) {
            populateSelect(fimSelect, defaultModels, "");
            populateSelect(ragSelect, defaultModels, "");
            populateSelect(regionSelect, defaultModels, "");
        }

        showToast("Modeller yüklendi", "success");
    } catch (e) {
        console.warn("Model yüklenemedi, varsayılanlar atandı:", e.message);
        const fallback = ["llama3.2:3b", "qwen2.5:3b", "deepseek-r1:8b"];
        if (!providerAwareModels) {
            populateSelect(fimSelect, fallback, "");
            populateSelect(ragSelect, fallback, "");
            populateSelect(regionSelect, fallback, "");
        }
        showToast("Varsayılan model listesi yüklendi", "info");
    }
}

async function refreshSystemStatus() {
    const pill = document.getElementById("status-pill");
    const panel = document.getElementById("ollama-status");
    if (!pill || !panel) return;

    try {
        const resp = await fetchWithTimeout(`${API_BASE}/api/ollama/status`, { timeout: 3000, cache: "no-store" });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        
        const data = await resp.json();
        const available = data.available;
        const models = data.models || [];
        const preview = models.length ? models.slice(0, 3).join(", ") + (models.length > 3 ? "..." : "") : "Model bulunamadı";

        pill.textContent = available ? `🟢 Ollama hazır (${models.length} model)` : "🔴 Ollama kapalı";
        pill.className = `status-pill ${available ? "online" : "offline"}`;
        panel.innerHTML = `
            <div class="pill-title">🦙 Ollama durumu</div>
            <div class="pill-text">${available ? "Yerel modeller hazır" : "Yerel sunucuya ulaşılamadı"}</div>
            <div class="pill-subtext">${preview}</div>
        `;
    } catch (e) {
        pill.textContent = "🔴 Ollama bağlantısı yok";
        pill.className = "status-pill offline";
        panel.innerHTML = `
            <div class="pill-title">🦙 Ollama durumu</div>
            <div class="pill-text">Sunucu yanıt vermedi (Zaman aşımı)</div>
        `;
    }
}

// ─── Editör Başlatma ───────────────────────────────────────────────────
function initEditor() {
    const editor = document.getElementById("editor");
    if (!editor) return;

    editor.addEventListener("input", () => {
        fimRequestId++;
        hideGhostText();
        updateCounts();
        debounceFIM();
    });

    editor.addEventListener("keyup", (e) => {
        updateCursorPos();
        if (e.key === "Tab") {
            e.preventDefault();
            acceptGhostText();
        }
        if (e.key === "Escape") {
            recordFIMHistory("rejected");
            hideGhostText();
        }
    });

    editor.addEventListener("click", updateCursorPos);
}

function updateCounts() {
    const editor = document.getElementById("editor");
    if (!editor) return;
    const text = editor.innerText || "";
    const words = text.trim() ? text.trim().split(/\s+/).length : 0;
    const wordElem = document.getElementById("word-count");
    const charElem = document.getElementById("char-count");
    if (wordElem) wordElem.textContent = `${words} kelime`;
    if (charElem) charElem.textContent = `${text.length} karakter`;
}

function undoEditor() {
    const editor = document.getElementById("editor");
    if (!editor) return;
    editor.focus();
    document.execCommand("undo", false, null);
    hideGhostText();
    updateCounts();
}

function redoEditor() {
    const editor = document.getElementById("editor");
    if (!editor) return;
    editor.focus();
    document.execCommand("redo", false, null);
    hideGhostText();
    updateCounts();
}

function updateCursorPos() {
    const sel = window.getSelection();
    if (sel.rangeCount > 0) {
        const range = sel.getRangeAt(0);
        const preRange = range.cloneRange();
        const editor = document.getElementById("editor");
        if (!editor) return;
        preRange.selectNodeContents(editor);
        preRange.setEnd(range.startContainer, range.startOffset);
        const text = preRange.toString();
        const lines = text.split("\n");
        const line = lines.length;
        const col = lines[lines.length - 1].length + 1;
        const cursorPos = document.getElementById("cursor-pos");
        if (cursorPos) cursorPos.textContent = `Satır: ${line}, Sütun: ${col}`;
    }
}

// ─── FIM (Fill-in-the-Middle) ──────────────────────────────────────────
function debounceFIM() {
    clearTimeout(fimDebounceTimer);
    fimDebounceTimer = setTimeout(() => {
        triggerFIM();
    }, 400);
}

async function triggerFIM() {
    const editor = document.getElementById("editor");
    if (!editor) return;
    const sel = window.getSelection();
    if (!sel.rangeCount) return;

    const range = sel.getRangeAt(0);
    const requestId = ++fimRequestId;
    const requestRange = range.cloneRange();
    const preRange = range.cloneRange();
    preRange.selectNodeContents(editor);
    preRange.setEnd(range.startContainer, range.startOffset);
    const prefix = preRange.toString();

    const postRange = range.cloneRange();
    postRange.selectNodeContents(editor);
    postRange.setStart(range.endContainer, range.endOffset);
    const suffix = postRange.toString();

    if (prefix.trim().length < 10) return;

    const fimModelElem = document.getElementById("fim-model");
    const indicator = document.getElementById("ghost-indicator");
    const status = document.getElementById("fim-status");

    if (!fimModelElem || !fimModelElem.value) return;
    const model = fimModelElem.value;

    if (indicator) {
        indicator.textContent = "⏳";
        indicator.classList.add("active");
    }
    if (status) {
        status.textContent = "FIM: Üretiliyor...";
        status.className = "fim-active";
    }

    try {
        const resp = await fetchWithTimeout(`${API_BASE}/api/fim/complete`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ prefix, suffix, model }),
            timeout: 5000
        });
        const data = await resp.json();

        if (requestId !== fimRequestId) return;

        if (data.completion && data.completion.trim()) {
            showGhostText(data.completion, requestRange);
        } else {
            hideGhostText();
        }
        if (status) {
            status.textContent = "FIM: Hazır";
            status.className = "fim-ready";
        }
    } catch (e) {
        if (status) {
            status.textContent = "FIM: Devre dışı";
            status.className = "fim-error";
        }
        hideGhostText();
    }
    if (indicator) {
        indicator.textContent = "";
        indicator.classList.remove("active");
    }
}

function showGhostText(text, range = null) {
    const overlay = document.getElementById("ghost-overlay");
    if (!overlay) return;
    overlay.textContent = text;
    overlay.classList.add("visible");
    overlay.dataset.ghost = text;
    ghostRange = range;
}

function hideGhostText() {
    const overlay = document.getElementById("ghost-overlay");
    if (!overlay) return;
    overlay.textContent = "";
    overlay.classList.remove("visible");
    overlay.dataset.ghost = "";
    ghostRange = null;
}

function recordFIMHistory(status, text = "") {
    const overlay = document.getElementById("ghost-overlay");
    const suggestion = text || overlay?.dataset.ghost || "";
    if (!suggestion.trim()) return;
    fimHistory.unshift({ status, text: suggestion.trim() });
    if (fimHistory.length > 10) fimHistory.pop();
    renderFIMHistory();
}

function renderFIMHistory() {
    const container = document.getElementById("fim-history");
    if (!container) return;
    if (!fimHistory.length) {
        container.innerHTML = '<p class="placeholder-text">Henüz kabul veya red edilen öneri yok</p>';
        return;
    }
    container.innerHTML = fimHistory.map(item => `
        <div class="fim-history-item ${item.status}">
            <span class="fim-history-status">${item.status === "accepted" ? "✓" : "×"}</span>
            <span title="${escapeHtml(item.text)}">${escapeHtml(item.text.slice(0, 110))}${item.text.length > 110 ? "..." : ""}</span>
        </div>
    `).join("");
}

function acceptGhostText() {
    const overlay = document.getElementById("ghost-overlay");
    if (!overlay) return;
    const ghost = overlay.dataset.ghost;
    if (!ghost) return;

    const editor = document.getElementById("editor");
    const sel = window.getSelection();
    const range = ghostRange || (sel.rangeCount ? sel.getRangeAt(0) : null);
    if (range && editor && editor.contains(range.commonAncestorContainer)) {
        const nextSelection = window.getSelection();
        nextSelection.removeAllRanges();
        nextSelection.addRange(range);
        document.execCommand("insertText", false, ghost);
        nextSelection.collapseToEnd();
        editor.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: ghost }));
        recordFIMHistory("accepted", ghost);
    }
    hideGhostText();
    updateCounts();
}

function initWebSocket() {
    try {
        const wsUrl = API_BASE.replace("http", "ws") + "/ws/fim";
        wsConnection = new WebSocket(wsUrl);
    } catch (e) {}
}

// ─── Belge Yükleme ─────────────────────────────────────────────────────
function initUploadZone() {
    const zone = document.getElementById("upload-zone");
    const input = document.getElementById("file-input");
    if (!zone || !input) return;

    zone.addEventListener("click", () => input.click());

    zone.addEventListener("dragover", (e) => {
        e.preventDefault();
        zone.classList.add("dragover");
    });

    zone.addEventListener("dragleave", () => {
        zone.classList.remove("dragover");
    });

    zone.addEventListener("drop", (e) => {
        e.preventDefault();
        zone.classList.remove("dragover");
        handleFiles(e.dataTransfer.files);
    });

    input.addEventListener("change", (e) => {
        handleFiles(e.target.files);
    });
}

async function handleFiles(files) {
    const zone = document.getElementById("upload-zone");
    if (!files?.length || !zone) return;

    zone.classList.add("uploading");
    for (const file of files) {
        const formData = new FormData();
        formData.append("file", file);

        try {
            showToast(`Yükleniyor: ${file.name}`, "info");
            const resp = await fetch(`${API_BASE}/api/documents/upload`, {
                method: "POST",
                body: formData
            });
            const data = await resp.json();

            if (data.status === "success") {
                showToast(`${file.name} yüklendi`, "success");
                if (data.ocr_pages?.length) {
                    showToast(`${data.ocr_pages.length} taranmış PDF sayfası OCR ile okundu`, "info");
                } else if (data.ocr_error) {
                    showToast("PDF metni çıkarılamadı; OCR kurulumu kontrol edilmeli", "info");
                }
                addDocToList(data);
            } else {
                showToast(`${file.name} hatası`, "error");
            }
        } catch (e) {
            showToast(`Yükleme hatası: ${e.message}`, "error");
        }
    }
    zone.classList.remove("uploading");
    loadDocStats();
}

function addDocToList(doc) {
    const list = document.getElementById("doc-list");
    if (!list) return;

    const existing = list.querySelector(".doc-list-empty");
    if (existing) existing.remove();

    const item = document.createElement("div");
    item.className = "doc-item";
    const metadata = doc.metadata || {};
    const title = metadata.title ? metadata.title : doc.filename;
    item.innerHTML = `
        <div>
            <div class="doc-name" title="${doc.filename}">📄 ${doc.filename}</div>
            <div class="doc-meta">${escapeHtml(title)}</div>
        </div>
        <span class="doc-delete" onclick="deleteDoc('${doc.doc_id}', this)">✕</span>
    `;
    list.appendChild(item);
}

async function deleteDoc(docId, el) {
    try {
        await fetch(`${API_BASE}/api/documents/${docId}`, { method: "DELETE" });
        if (el && el.parentElement) el.parentElement.remove();
        loadDocStats();
        showToast("Belge silindi", "info");
    } catch (e) {
        showToast("Silme hatası", "error");
    }
}

async function loadDocStats() {
    try {
        const resp = await fetchWithTimeout(`${API_BASE}/api/documents/stats`, { timeout: 2000 });
        const data = await resp.json();
        const stats = document.getElementById("db-stats");
        if (!stats) return;

        if (!data.total_chunks) {
            stats.textContent = "📚 Henüz belge eklenmedi";
            return;
        }
        stats.textContent = `📊 Toplam ${data.total_chunks} chunk`;
    } catch (e) {}
}

// ─── Ajan Yapılandırma ─────────────────────────────────────────────────
function initAgentConfigs() {
    const sections = [
        { key: "title", label: "Başlık" },
        { key: "abstract", label: "Özet" },
        { key: "introduction", label: "Giriş" },
        { key: "materials_methods", label: "Materyal & Metot" },
        { key: "results_discussion", label: "Bulgular & Tartışma" },
        { key: "conclusion", label: "Sonuç" }
    ];

    const container = document.getElementById("agent-configs");
    if (!container) return;
    
    container.innerHTML = sections.map(s => `
        <div class="agent-config-row">
            <label>${s.label}</label>
            <select id="agent-provider-${s.key}" class="agent-provider-select"
                    onchange="agentProviderChanged('${s.key}')"></select>
            <select id="agent-model-${s.key}" class="agent-model-select"></select>
        </div>
    `).join("");
}

// ─── Yardımcılar ───────────────────────────────────────────────────────
function getSelectedText() {
    const sel = window.getSelection();
    return sel ? sel.toString().trim() : "";
}

function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
}

function createToastContainer() {
    let container = document.getElementById("toast-container");
    if (!container) {
        container = document.createElement("div");
        container.className = "toast-container";
        container.id = "toast-container";
        document.body.appendChild(container);
    }
}

function showToast(message, type = "info") {
    const container = document.getElementById("toast-container");
    if (!container) return;
    const toast = document.createElement("div");
    toast.className = `toast ${type}`;
    toast.textContent = message;
    container.appendChild(toast);
    setTimeout(() => {
        toast.style.opacity = "0";
        setTimeout(() => toast.remove(), 300);
    }, 3000);
}