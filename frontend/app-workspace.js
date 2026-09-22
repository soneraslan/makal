/* ═══════════════════════════════════════════════════════════
   Çalışma Alanı Modülü (app-workspace.js)
   Kasa (proje) yönetimi, Obsidian notları, referanslar, atıf
   formatları, insansı yazım (AI izi) ve hakemlik akışı.

   Not: app.js yalnızca editör/FIM/yükleme katmanını içeriyordu;
   index.html'in çağırdığı araç ve üretim handler'ları ile yeni
   kasa/atıf/stil/hakem özellikleri bu dosyada tanımlanır.
   ═══════════════════════════════════════════════════════════ */

// ─── Durum ─────────────────────────────────────────────────────────────
const WS = {
    projects: [],
    activeProject: null,
    citationStyles: [],
    styleProfiles: [],
    personas: [],
    reviewPersonas: [],
    lastReport: null,
    reportLabel: null,
    selectedItems: new Set(),
    activeNotePath: null,
    lastAnalysis: null,
    blockMap: new Map(),
};
const sourceChatHistory = [];

function generateBlockId() {
    return crypto.randomUUID();
}

const PAPER_FORM_STORAGE_PREFIX = "academic-writer:paper-form:";
let projectSwitchPending = false;
let pendingWorkspaceActions = 0;
let draftObserver = null;
let activePaperRun = null;
const drafts = new DraftStore({
    request: (path, options) => wsJson(path, options),
    storage: {
        getItem: key => localStorage.getItem(key),
        setItem: (key, value) => localStorage.setItem(key, value),
        removeItem: key => localStorage.removeItem(key),
    },
    status: text => {
        const badge = wsEl("draft-save-status");
        if (badge) badge.textContent = text;
    },
});

function captureDraft() {
    if (!projectSwitchPending) drafts.change(getEditorText());
}

function initDraftPersistence() {
    const editor = wsEl("editor");
    if (!editor) return;
    const badge = document.createElement("button");
    badge.id = "draft-save-status";
    badge.className = "secondary-btn small";
    badge.textContent = "Kasa yükleniyor…";
    badge.addEventListener("click", () => { captureDraft(); drafts.flush(); });
    editor.before(badge);
    editor.contentEditable = "false";
    editor.addEventListener("input", captureDraft);
    draftObserver = new MutationObserver(captureDraft);
    draftObserver.observe(editor, { childList: true, subtree: true, characterData: true });
    window.addEventListener("beforeunload", event => {
        captureDraft();
        if (drafts.pending) {
            drafts.flush();
            event.preventDefault();
            event.returnValue = "";
        }
    });
    document.addEventListener("visibilitychange", () => {
        if (document.hidden) { captureDraft(); drafts.flush(); }
    });
}

function paperFormStorageKey(projectId) {
    return `${PAPER_FORM_STORAGE_PREFIX}${projectId}`;
}

function readPaperFormState(projectId) {
    if (!projectId) return null;
    try {
        return JSON.parse(localStorage.getItem(paperFormStorageKey(projectId)) || "null");
    } catch (error) {
        console.warn("Makale formu yerel kayıttan okunamadı:", error);
        return null;
    }
}

function savePaperFormState() {
    const projectId = WS.activeProject && WS.activeProject.id;
    if (!projectId) return;

    const agents = {};
    ["title", "abstract", "introduction", "materials_methods",
     "results_discussion", "conclusion"].forEach(key => {
        agents[key] = {
            provider: wsEl(`agent-provider-${key}`)?.value || "ollama",
            model: wsEl(`agent-model-${key}`)?.value || "",
            customModel: wsEl(`agent-model-${key}`)?.dataset.customModel === "true",
        };
    });

    const state = {
        topic: wsEl("research-topic")?.value || "",
        objective: wsEl("research-objective")?.value || "",
        additionalNotes: wsEl("additional-notes")?.value || "",
        provider: wsEl("provider")?.value || "ollama",
        ragModel: wsEl("rag-model")?.value || "",
        agents,
    };
    try {
        localStorage.setItem(paperFormStorageKey(projectId), JSON.stringify(state));
    } catch (error) {
        console.warn("Makale formu yerel kaydedilemedi:", error);
    }
}

function restorePaperFormState(project) {
    const state = readPaperFormState(project && project.id) || {};
    const setValue = (id, value) => {
        const element = wsEl(id);
        if (element && value !== undefined && value !== null) element.value = value;
    };

    setValue("research-topic", state.topic || project?.topic || "");
    setValue("research-objective", state.objective || project?.objective || "");
    setValue("additional-notes", state.additionalNotes || "");

    if (state.provider && wsEl("provider")) {
        wsEl("provider").value = state.provider;
        populateModelSelects();
    }
    if (state.ragModel && wsEl("rag-model") &&
        Array.from(wsEl("rag-model").options).some(option => option.value === state.ragModel)) {
        wsEl("rag-model").value = state.ragModel;
    }

    Object.entries(state.agents || {}).forEach(([key, config]) => {
        const provider = wsEl(`agent-provider-${key}`);
        const model = wsEl(`agent-model-${key}`);
        if (provider && config.provider &&
            Array.from(provider.options).some(option => option.value === config.provider)) {
            provider.value = config.provider;
            agentProviderChanged(key);
        }
        if (model && config.model &&
            Array.from(model.options).some(option => option.value === config.model)) {
            model.value = config.model;
            model.dataset.customModel = config.customModel ? "true" : "false";
        }
    });
    savePaperFormState();
}

function bindPaperFormPersistence() {
    ["research-topic", "research-objective", "additional-notes", "provider", "rag-model"]
        .forEach(id => {
            const element = wsEl(id);
            if (!element || element.dataset.persistenceBound) return;
            element.addEventListener("input", savePaperFormState);
            element.addEventListener("change", savePaperFormState);
            element.dataset.persistenceBound = "true";
        });
}

// ─── Kısayollar ────────────────────────────────────────────────────────
function wsEl(id) {
    return document.getElementById(id);
}

function wsText(value) {
    return (value === null || value === undefined) ? "" : String(value);
}

async function wsFetch(path, options = {}) {
    const { method = "GET", body = null, timeout = 60000 } = options;
    const init = { method, headers: {} };
    if (body !== null) {
        init.headers["Content-Type"] = "application/json";
        init.body = JSON.stringify(body);
    }
    const track = method !== "GET" && !path.endsWith("/draft") && !path.endsWith("/activate");
    if (track) pendingWorkspaceActions++;
    try {
        return await fetchWithTimeout(`${API_BASE}${path}`, { ...init, timeout: timeout });
    } finally {
        if (track) pendingWorkspaceActions--;
    }
}

async function wsJson(path, options = {}) {
    try {
        const resp = await wsFetch(path, options);
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
            const detail = data && data.detail
                ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail))
                : `HTTP ${resp.status}`;
            return { __error: detail };
        }
        return data;
    } catch (e) {
        return { __error: e.message || "İstek başarısız" };
    }
}

function wsToastError(result, prefix = "") {
    const msg = result && result.__error ? result.__error : "Bilinmeyen hata";
    showToast(`${prefix}${msg}`, "error");
    return null;
}

function openModalById(id) {
    const el = wsEl(id);
    if (el) el.classList.remove("hidden");
    if (window.WS && WS.activeProject && id === "export-modal") {
        wsEl("export-style").value = WS.activeProject.citation_style || "";
    }
}

function closeModalById(id) {
    const el = wsEl(id);
    if (el) el.classList.add("hidden");
}

function serializeEditorBlock(block) {
    const tag = block.tagName.toLowerCase();
    if (tag === "pre") {
        const language = block.dataset.codeLanguage || "";
        const text = (block.innerText || block.textContent || "").replace(/\n$/, "");
        return `\`\`\`${language}\n${text}\n\`\`\``;
    }
    if (tag === "blockquote") {
        return (block.innerText || block.textContent || "").trim().split("\n")
            .map(line => `> ${line}`).join("\n");
    }
    if (tag === "hr") return "---";
    if (tag === "img") {
        const src = block.getAttribute("src") || "";
        const alt = block.getAttribute("alt") || "figür";
        return `![${alt}](${src})`;
    }
    const image = block.querySelector(":scope > img");
    if (image) {
        const src = image.getAttribute("src") || "";
        const alt = image.getAttribute("alt") || "figür";
        return `![${alt}](${src})`;
    }
    const text = (block.innerText || block.textContent || "").trim();
    if (!text) return "";
    if (/^h[1-6]$/.test(tag)) return `${"#".repeat(Number(tag[1]))} ${text}`;
    if (block.dataset.equation !== undefined) return `\\[${text}\\]`;
    if (tag === "table") {
        const rows = Array.from(block.querySelectorAll("tr")).map(row =>
            Array.from(row.cells).map(cell => (cell.innerText || cell.textContent || "")
                .trim().replace(/\|/g, "\\|")).join(" | ")
        );
        if (!rows.length) return "";
        const separator = rows[0].split(" | ").map(() => "---").join(" | ");
        return `| ${rows[0]} |\n| ${separator} |\n${rows.slice(1).map(row => `| ${row} |`).join("\n")}`;
    }
    if (tag === "ul" || tag === "ol") {
        return Array.from(block.children).map((item, index) =>
            `${tag === "ol" ? `${index + 1}. ` : "- "}${item.textContent.trim()}`
        ).join("\n");
    }
    return text;
}

function getEditorText() {
    const editor = wsEl("editor");
    if (!editor) return "";
    if (!editor.children.length) return editor.innerText || editor.textContent || "";
    return Array.from(editor.children).map(serializeEditorBlock).filter(Boolean).join("\n\n");
}

function currentEditorBlock() {
    const selection = window.getSelection();
    const node = selection?.anchorNode;
    const anchor = node?.nodeType === Node.ELEMENT_NODE ? node : node?.parentElement;
    return anchor?.closest("#editor > *") || null;
}

function applySavedBlockDocument(result) {
    drafts.content = result.content;
    drafts.document = result.document || drafts.document;
    drafts.pending = null;
    try { drafts.storage.removeItem(drafts.key(WS.activeProject.id)); } catch (_) { /* server save is authoritative */ }
    setEditorText(result.content, drafts.document);
}

async function editCurrentBlock() {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");
    const block = currentEditorBlock();
    const blockId = block?.dataset.blockId;
    if (!block || !blockId || blockId.startsWith("legacy-")) {
        return showToast("Önce kaydedilmiş bir blokta imleci konumlandırın", "error");
    }
    const current = serializeEditorBlock(block);
    const replacement = window.prompt("Bu Markdown bloğunu güncelleyin:", current);
    if (replacement === null || replacement.trim() === current.trim()) return;
    const result = await wsJson(
        `/api/projects/${encodeURIComponent(WS.activeProject.id)}/draft/blocks/${encodeURIComponent(blockId)}`,
        { method: "PATCH", body: { content: replacement.trim() } }
    );
    if (result.__error) return wsToastError(result, "Blok güncellenemedi: ");
    applySavedBlockDocument(result);
    showToast("Blok güvenli biçimde güncellendi", "success");
}

async function moveCurrentBlock(direction) {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");
    const block = currentEditorBlock();
    const blockId = block?.dataset.blockId;
    if (!block || !blockId || blockId.startsWith("legacy-")) {
        return showToast("Önce kaydedilmiş bir blokta imleci konumlandırın", "error");
    }
    const result = await wsJson(
        `/api/projects/${encodeURIComponent(WS.activeProject.id)}/draft/blocks/${encodeURIComponent(blockId)}/move`,
        { method: "POST", body: { direction } }
    );
    if (result.__error) return wsToastError(result, "Blok taşınamadı: ");
    applySavedBlockDocument(result);
    showToast(direction === "up" ? "Blok yukarı taşındı" : "Blok aşağı taşındı", "success");
}

async function deleteCurrentBlock() {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");
    const block = currentEditorBlock();
    const blockId = block?.dataset.blockId;
    if (!block || !blockId || blockId.startsWith("legacy-")) {
        return showToast("Önce kaydedilmiş bir blokta imleci konumlandırın", "error");
    }
    if (!window.confirm("Seçili blok taslaktan silinsin mi?")) return;
    const result = await wsJson(
        `/api/projects/${encodeURIComponent(WS.activeProject.id)}/draft/blocks/${encodeURIComponent(blockId)}`,
        { method: "DELETE" }
    );
    if (result.__error) return wsToastError(result, "Blok silinemedi: ");
    applySavedBlockDocument(result);
    showToast("Blok silindi", "success");
}

function setEditorText(text, documentModel = null) {
    const editor = wsEl("editor");
    if (!editor) return;
    const lines = wsText(text).replace(/\r\n?/g, "\n").split("\n");
    const blocks = [];
    let paragraph = [];
    let list = null;
    let quote = [];
    let code = null;

    const flushParagraph = () => {
        if (paragraph.length) {
            blocks.push(`<p>${escapeHtml(paragraph.join("\n")).replace(/\n/g, "<br>")}</p>`);
            paragraph = [];
        }
    };
    const flushList = () => {
        if (!list) return;
        if (list.type === "table") {
            blocks.push(`<table class="editor-table"><tbody>${list.items.map((row, index) =>
                `<tr>${row.map(cell => `<${index === 0 ? "th" : "td"}>${escapeHtml(cell)}</${index === 0 ? "th" : "td"}>`).join("")}</tr>`
            ).join("")}</tbody></table>`);
            list = null;
            return;
        }
        blocks.push(`<${list.type}>${list.items.map(item => `<li>${escapeHtml(item)}</li>`).join("")}</${list.type}>`);
        list = null;
    };
    const flushQuote = () => {
        if (!quote.length) return;
        blocks.push(`<blockquote>${escapeHtml(quote.join("\n")).replace(/\n/g, "<br>")}</blockquote>`);
        quote = [];
    };
    const flushCode = () => {
        if (!code) return;
        blocks.push(`<pre data-code-language="${escapeHtml(code.language)}"><code>${escapeHtml(code.lines.join("\n"))}</code></pre>`);
        code = null;
    };

    lines.forEach(line => {
        if (code) {
            if (/^\s*```\s*$/.test(line)) flushCode();
            else code.lines.push(line);
            return;
        }
        const fence = line.match(/^\s*```([^`]*)\s*$/);
        const tableRow = line.match(/^\s*\|(.+)\|\s*$/);
        const tableSeparator = /^\s*\|(?:\s*:?-+:?\s*\|)+\s*$/.test(line);
        const equation = line.match(/^\s*\\\[(.*?)\\\]\s*$/);
        const image = line.match(/^!\[([^\]]*)\]\((https?:\/\/[^\s)]+)\)$/);
        const heading = line.match(/^(#{1,6})\s+(.+)$/);
        const bullet = line.match(/^\s*[-*]\s+(.+)$/);
        const numbered = line.match(/^\s*\d+[.)]\s+(.+)$/);
        const quoted = line.match(/^\s*>\s?(.*)$/);
        const rule = /^\s*(?:---+|\*\*\*+|___+)\s*$/.test(line);
        if (fence) {
            flushParagraph();
            flushList();
            flushQuote();
            code = { language: fence[1].trim(), lines: [] };
        } else if (quoted) {
            flushParagraph();
            flushList();
            quote.push(quoted[1]);
        } else if (image) {
            flushParagraph();
            flushList();
            flushQuote();
            blocks.push(`<p class="editor-image"><img src="${escapeHtml(image[2])}" alt="${escapeHtml(image[1] || "figür")}"></p>`);
        } else if (equation) {
            flushParagraph();
            flushList();
            flushQuote();
            blocks.push(`<div class="editor-equation" data-equation="true">${escapeHtml(equation[1])}</div>`);
        } else if (rule) {
            flushParagraph();
            flushList();
            flushQuote();
            blocks.push("<hr>");
        } else if (tableRow && !tableSeparator) {
            flushParagraph();
            flushQuote();
            if (!list || list.type !== "table") {
                flushList();
                list = { type: "table", items: [] };
            }
            list.items.push(tableRow[1].split("|").map(cell => cell.trim().replace(/\\\|/g, "|")));
        } else if (tableSeparator && list && list.type === "table") {
            list.hasSeparator = true;
        } else if (heading) {
            flushParagraph();
            flushList();
            flushQuote();
            blocks.push(`<h${heading[1].length}>${escapeHtml(heading[2])}</h${heading[1].length}>`);
        } else if (bullet || numbered) {
            flushParagraph();
            flushQuote();
            const type = bullet ? "ul" : "ol";
            if (!list || list.type !== type) {
                flushList();
                list = { type, items: [] };
            }
            list.items.push((bullet || numbered)[1]);
        } else if (!line.trim()) {
            flushParagraph();
            flushList();
            flushQuote();
        } else {
            flushList();
            flushQuote();
            paragraph.push(line);
        }
    });
    flushParagraph();
    flushList();
    flushQuote();
    flushCode();
    editor.innerHTML = blocks.join("");
    const blockIds = (documentModel?.blocks || []).map(block => block.id);
    Array.from(editor.children).forEach((block, index) => {
        if (blockIds[index]) block.dataset.blockId = blockIds[index];
        else block.dataset.blockId = `legacy-${index + 1}`;
    });
    if (typeof updateCounts === "function") updateCounts();
}

function fillSelect(select, items, valueKey, labelKey, selected, titleKey) {
    if (!select) return;
    select.innerHTML = "";
    items.forEach(item => {
        const option = new Option(item[labelKey], item[valueKey]);
        if (titleKey && item[titleKey]) option.title = item[titleKey];
        if (wsText(item[valueKey]) === wsText(selected)) option.selected = true;
        select.add(option);
    });
}

// API erişilemezse referans formatı menüsünün boş kalmaması için yedek liste.
// Etiketler kısa tutulur (uzun etiketler açılır menüde kesiliyordu); dergi/alan
// bilgisi tooltip'e taşınır.
const FALLBACK_CITATION_STYLES = [
    { key: "ieee", label: "IEEE", mode: "numeric", field: "Mühendislik, malzeme, elektrik-elektronik (IEEE dergileri)" },
    { key: "elsevier_num", label: "Elsevier (Numaralı)", mode: "numeric", field: "Mater. Sci. Eng. A, Acta Materialia, Materials Today" },
    { key: "springer_basic", label: "Springer", mode: "numeric", field: "J. Mater. Sci., Metall. Mater. Trans. A" },
    { key: "isij", label: "ISIJ International", mode: "numeric", field: "ISIJ International, Tetsu-to-Hagané" },
    { key: "aip", label: "AIP", mode: "numeric", field: "J. Appl. Phys., Appl. Phys. Lett." },
    { key: "vancouver", label: "Vancouver", mode: "numeric", field: "Tıp, sağlık ve biyomedikal dergileri" },
    { key: "nature", label: "Nature", mode: "numeric", field: "Nature standart numaralı stili" },
    { key: "science_partner", label: "Science Partner Journals", mode: "numeric", field: "Research, Ultrafast Science vb." },
    { key: "plos", label: "PLOS", mode: "numeric", field: "PLOS'un Vancouver tabanlı stili" },
    { key: "acs", label: "ACS", mode: "numeric", field: "American Chemical Society dergileri" },
    { key: "apa7", label: "APA 7", mode: "author_date", field: "Psikoloji, eğitim, sosyal bilimler" },
    { key: "harvard", label: "Harvard", mode: "author_date", field: "Genel bilimsel dergiler" },
    { key: "chicago_author_date", label: "Chicago (Yazar-Tarih)", mode: "author_date", field: "Sosyal bilimler, tarih" },
    { key: "chicago_notes", label: "Chicago (Dipnot)", mode: "note", field: "Tarih, edebiyat, kültür" },
    { key: "mla9", label: "MLA 9", mode: "author_date", field: "Dil, edebiyat, beşeri bilimler" },
    { key: "tridizin", label: "TR Dizin (Türkçe)", mode: "author_date", field: "Türkiye'deki hakemli dergiler" },
];

const CITATION_STYLE_MODE_LABELS = {
    numeric: "Numaralı stiller",
    author_date: "Yazar–tarih stilleri",
    note: "Dipnot stilleri",
};

function citationStyleOptionMarkup(styles) {
    const grouped = Object.keys(CITATION_STYLE_MODE_LABELS).map(mode => [
        mode, (styles || []).filter(style => (style.mode || "numeric") === mode),
    ]).filter(([, stylesInGroup]) => stylesInGroup.length);
    return grouped.map(([mode, stylesInGroup]) => `
        <optgroup label="${CITATION_STYLE_MODE_LABELS[mode]}">
            ${stylesInGroup.map(style => `<option value="${escapeHtml(style.key)}" title="${escapeHtml(style.field || "")}">${escapeHtml(style.label)}</option>`).join("")}
        </optgroup>`).join("");
}

function fillCitationStyleSelect(select, styles, selected) {
    if (!select) return;
    select.innerHTML = citationStyleOptionMarkup(styles);
    const known = (styles || []).some(style => style.key === selected);
    select.value = known ? selected : ((styles || [])[0] || {}).key || "";
}

// ─── Sistem Durumu ─────────────────────────────────────────────────────
async function loadWorkspaceStatus() {
    const data = await wsJson("/api/system/status");
    if (data.__error) return;

    const memoryPill = wsEl("memory-pill");
    const embedderPill = wsEl("embedder-pill");

    if (memoryPill) {
        const open = (data.memory_policy && data.memory_policy.open_projects) || [];
        memoryPill.textContent = `🧠 ${open.length}/${data.memory_policy.max_open_vector_dbs} kasa açık`;
        memoryPill.className = `status-pill ${open.length ? "online" : "offline"}`;
        memoryPill.title = open.length ? `Açık: ${open.join(", ")}` : "Açık kasa yok";
    }
    if (embedderPill) {
        const emb = data.embedder || {};
        embedderPill.textContent = emb.semantic ? "🔎 Semantik embedding" : "🔎 Hashing yedeği";
        embedderPill.className = `status-pill ${emb.semantic ? "online" : "offline"}`;
        embedderPill.title = `Arka uç: ${emb.backend} (${emb.dimension} boyut)`;
    }
}

// ─── Referans Formatları ve Stil Profilleri ────────────────────────────
async function loadCitationStyles() {
    let styles = [];
    let defaultKey = "ieee";

    const data = await wsJson("/api/citations/styles");
    if (data && !data.__error && Array.isArray(data.styles) && data.styles.length) {
        styles = data.styles;
        defaultKey = data.default || defaultKey;
    } else {
        // API erişilemese bile menü dolu kalsın
        styles = FALLBACK_CITATION_STYLES;
        console.warn("Referans stilleri API'den alinamadi; yedek liste kullaniliyor.");
    }

    WS.citationStyles = styles;

    const current = WS.activeProject ? WS.activeProject.citation_style : defaultKey;

    fillCitationStyleSelect(wsEl("citation-style"), styles, current);
    fillCitationStyleSelect(wsEl("new-project-style"), styles, defaultKey);
    fillCitationStyleSelect(wsEl("export-style"), styles, current);

    updateCitationStyleHint();
}

function updateCitationStyleHint() {
    const select = wsEl("citation-style");
    const hint = wsEl("citation-style-hint");
    if (!select || !hint) return;

    const style = (WS.citationStyles || []).find(s => s.key === select.value);
    const field = style && style.field ? style.field : "";
    hint.textContent = field ? `(${field})` : "";
    hint.title = field;
}

// ─── Servis Sağlayıcılar (Ollama / LM Studio / OpenAI / OpenRouter) ───
const FALLBACK_MODELS = {
    ollama: ["llama3.2:3b", "qwen2.5:3b", "mistral:7b"],
    lmstudio: ["local-model"],
    openai: ["gpt-4o", "gpt-4o-mini", "gpt-4.1-mini"],
    openrouter: [
        "openai/gpt-4o-mini",
        "anthropic/claude-3.5-sonnet",
        "google/gemini-flash-1.5",
        "meta-llama/llama-3.3-70b-instruct",
        "qwen/qwen-2.5-72b-instruct",
        "deepseek/deepseek-chat",
    ],
};

async function loadProvidersAndModels() {
    const data = await wsJson("/api/models", { timeout: 25000 });
    if (data.__error) {
        // Model listesi alınamasa da seçiciler varsayılanlarla dolu kalsın
        applyProviderOptions();
        populateModelSelects();
        return;
    }

    WS.models = data.models || {};
    WS.providers = data.providers || {};
    applyProviderOptions();
    populateModelSelects();
    await loadExecutionPolicy();
}

async function loadExecutionPolicy() {
    const result = await wsJson("/api/settings/model-policy");
    const select = wsEl("execution-policy");
    if (!result.__error && select) select.value = result.policy || "hybrid";
}

async function setExecutionPolicy(policy) {
    const result = await wsJson("/api/settings/model-policy", {
        method: "POST", body: { policy },
    });
    if (result.__error) {
        await loadExecutionPolicy();
        return wsToastError(result, "Model politikası değiştirilemedi: ");
    }
    showToast(`Model politikası: ${policy}`, "success");
}

/**
 * Sağlayıcı menüsünü, yapılandırma durumunu gösterecek şekilde doldurur.
 * Anahtarı olmayan sağlayıcılar "— anahtar yok" etiketiyle görünür.
 */
function applyProviderOptions() {
    const select = wsEl("provider");
    if (!select) return;

    const current = select.value || "ollama";
    const providers = Object.keys(WS.providers || {});
    if (!providers.length) return;   // HTML'deki statik seçenekler yeterli

    select.innerHTML = "";
    providers.forEach(key => {
        const info = WS.providers[key] || {};
        let label = info.label || key;
        if (info.requires_key && !info.configured) label += " — anahtar yok";
        else if (info.model_count) label += ` (${info.model_count} model)`;
        select.add(new Option(label, key));
    });

    select.value = WS.providers[current] ? current : "ollama";
}

function currentProvider() {
    const select = wsEl("provider");
    return (select && select.value) ? select.value : "ollama";
}

function modelsForProvider(provider) {
    const list = (WS.models && WS.models[provider]) || [];
    return list.length ? list : (FALLBACK_MODELS[provider] || []);
}

// Yalnızca vektör/embedding üreten modeller sohbet edemez; metin üretimi için
// seçilebilir listeden çıkarılır (örn. mxbai-embed-large, nomic-embed-text).
const EMBEDDING_MODEL_HINTS = ["embed", "bge", "mxbai", "nomic", "minilm", "gte-", "e5-", "rerank"];

function isChatModel(name) {
    const low = (name || "").toLowerCase();
    return !EMBEDDING_MODEL_HINTS.some(hint => low.includes(hint));
}

function chatModelsOnly(models) {
    const chat = models.filter(isChatModel);
    return chat.length ? chat : models;   // hepsi süzülürse listeyi boşaltma
}

/**
 * Model açılır menülerini seçili sağlayıcıya göre yeniler.
 * (app.js'teki loadModels() yalnızca ilk açılışta Ollama/OpenAI listesini
 * doldurduğu için burada sağlayıcıya göre tekrar dolduruyoruz.)
 */
function populateModelSelects() {
    const provider = currentProvider();
    const info = (WS.providers || {})[provider] || {};
    const ollamaModels = chatModelsOnly(modelsForProvider("ollama"));
    const providerModels = chatModelsOnly(modelsForProvider(provider));

    const ragModels = ollamaModels.length ? ollamaModels : providerModels;
    const fimModels = providerModels.length ? providerModels : ollamaModels;

    ["rag-model", "region-model"].forEach(id => {
        const select = wsEl(id);
        if (!select) return;
        const previous = select.value;
        const chosen = ragModels.includes(previous) ? previous : ragModels[0];
        fillSelect(select, ragModels.map(m => ({ value: m, label: m })), "value", "label", chosen);
    });

    const fim = wsEl("fim-model");
    if (fim) {
        const previous = fim.value;
        const chosen = fimModels.includes(previous) ? previous : fimModels[0];
        fillSelect(fim, fimModels.map(m => ({ value: m, label: m })), "value", "label", chosen);
    }

    syncAgentModelSelects(true);
}

function onProviderChange() {
    const provider = currentProvider();
    ["title", "abstract", "introduction", "materials_methods",
     "results_discussion", "conclusion"].forEach(key => {
        const agentProvider = wsEl(`agent-provider-${key}`);
        if (agentProvider) agentProvider.value = provider;
    });
    populateModelSelects();

    const info = (WS.providers || {})[provider] || {};
    if (info.requires_key && !info.configured) {
        showToast(`${info.label} için ${info.env_key} anahtarı girilmeli (🔑 API Anahtarları)`, "info");
    }
}

// ─── Sağlayıcı Anahtarları Penceresi ──────────────────────────────────
// ─── Sağlayıcı Anahtarları Penceresi ──────────────────────────────────
async function openProviderSettings() {
    openModalById("provider-settings-modal");
    await loadProviderSettings();
}

/**
 * Çalışan sunucu yeni uç noktaları içermiyorsa (eski süreç) kullanıcıya net
 * bir yönlendirme gösterir. 404/405 yanıtları genellikle isteğin API yerine
 * statik dosya sunucusuna düşmesinden kaynaklanır.
 */
function isStaleServerError(message) {
    const text = wsText(message);
    return text.includes("404") || text.includes("405")
        || text.includes("Not Found") || text.includes("Method Not Allowed");
}

const STALE_SERVER_HINT =
    "⚠️ Çalışan sunucu bu özelliği içermiyor (eski süreç). Terminalde sunucuyu " +
    "durdurup (Ctrl+C) yeniden başlatın: python app.py";

const PROVIDER_FIELD_MAP = {
    openai: {
        apiKey: "openai-api-key",
        baseUrl: "openai-base-url",
        model: "openai-model",
        status: "openai-key-status",
    },
    openrouter: {
        apiKey: "openrouter-api-key",
        baseUrl: "openrouter-base-url",
        model: "openrouter-model",
        status: "openrouter-key-status",
    },
    ollama: {
        baseUrl: "ollama-base-url",
        status: null,
    },
    lmstudio: {
        baseUrl: "lmstudio-base-url",
        model: "lmstudio-model",
        status: null,
    },
};

async function loadProviderSettings() {
    const data = await wsJson("/api/settings/providers");
    if (data.__error) {
        if (isStaleServerError(data.__error)) {
            ["openai-key-status", "openrouter-key-status"].forEach(id => {
                const el = wsEl(id);
                if (!el) return;
                el.textContent = "sunucu eski";
                el.className = "provider-status missing";
            });
            const pathEl = wsEl("provider-env-path");
            if (pathEl) pathEl.textContent = STALE_SERVER_HINT;
            return showToast(STALE_SERVER_HINT, "error");
        }
        return wsToastError(data, "Ayarlar okunamadı: ");
    }

    const providers = data.providers || {};

    Object.entries(PROVIDER_FIELD_MAP).forEach(([key, map]) => {
        const info = providers[key] || {};

        if (map.baseUrl && wsEl(map.baseUrl)) wsEl(map.baseUrl).value = info.base_url || "";
        if (map.model && wsEl(map.model)) wsEl(map.model).value = info.model || "";
        // Anahtar alanı her zaman boş bırakılır: boş gönderilirse değişmez
        if (map.apiKey && wsEl(map.apiKey)) {
            wsEl(map.apiKey).value = "";
            wsEl(map.apiKey).placeholder = info.configured
                ? `${info.api_key_masked} (kayıtlı — değiştirmek için yazın)`
                : "Anahtarı girin (örn. sk-...)";
        }
        if (map.status && wsEl(map.status)) {
            const el = wsEl(map.status);
            el.textContent = info.configured
                ? `✅ kayıtlı: ${info.api_key_masked}`
                : "⚠️ anahtar yok";
            el.className = `provider-status ${info.configured ? "ok" : "missing"}`;
        }
    });

    const pathEl = wsEl("provider-env-path");
    if (pathEl && data.env_path) {
        pathEl.textContent = `Kayıt yeri: ${data.env_path}`;
    }
}

async function saveProviderSettings(provider) {
    const map = PROVIDER_FIELD_MAP[provider];
    if (!map) return;

    const payload = { provider };
    if (map.apiKey && wsEl(map.apiKey) && wsEl(map.apiKey).value.trim()) {
        payload.api_key = wsEl(map.apiKey).value.trim();
    }
    if (map.baseUrl && wsEl(map.baseUrl) && wsEl(map.baseUrl).value.trim()) {
        payload.base_url = wsEl(map.baseUrl).value.trim();
    }
    if (map.model && wsEl(map.model) && wsEl(map.model).value.trim()) {
        payload.model = wsEl(map.model).value.trim();
    }

    if (!payload.api_key && !payload.base_url && !payload.model) {
        return showToast("Değiştirilecek alan yok (anahtar alanı boş)", "info");
    }

    showToast("Kaydediliyor ve model listesi yenileniyor...", "info");
    const result = await wsJson("/api/settings/providers", {
        method: "POST", body: payload, timeout: 30000,
    });
    if (result.__error) {
        if (isStaleServerError(result.__error)) {
            const pathEl = wsEl("provider-env-path");
            if (pathEl) pathEl.textContent = STALE_SERVER_HINT;
            return showToast(STALE_SERVER_HINT, "error");
        }
        return wsToastError(result, "Kaydedilemedi: ");
    }

    const detail = result.model_count
        ? `${result.model_count} model bulundu`
        : "model listesi alınamadı (anahtarı/adresi kontrol edin)";
    showToast(`${provider} ayarları kaydedildi — ${detail}`,
        result.model_count ? "success" : "info");

    await loadProviderSettings();
    await loadProvidersAndModels();
}

async function clearProviderKey(provider) {
    if (!confirm(`${provider} API anahtarı silinsin mi?`)) return;

    const result = await wsJson(`/api/settings/providers/${provider}`, { method: "DELETE" });
    if (result.__error) return wsToastError(result, "Silinemedi: ");

    showToast(`${provider} anahtarı silindi`, "info");
    await loadProviderSettings();
    await loadProvidersAndModels();
}

async function refreshProviderModels() {
    showToast("Model listeleri yenileniyor...", "info");
    // Sunucu tarafındaki listeleri de tazelemek için /api/models çağrılır
    await loadProvidersAndModels();
    await loadProviderSettings();
    await loadWorkspaceStatus();
}

async function loadStyleProfiles() {
    const data = await wsJson("/api/style/profiles");
    if (data.__error) return;
    WS.styleProfiles = data.profiles || [];

    const options = WS.styleProfiles.map(p => ({ key: p.key, label: p.label }));
    const current = WS.activeProject ? WS.activeProject.style_profile : data.default;
    fillSelect(wsEl("style-profile"), options, "key", "label", current);
    fillSelect(wsEl("new-project-profile"), options, "key", "label", data.default);
}

async function loadPersonas() {
    const data = await wsJson("/api/review/personas");
    if (data.__error) return;
    WS.personas = data.personas || [];
    WS.reviewPersonas = data.default || [];

    const container = wsEl("review-personas");
    if (!container) return;
    container.innerHTML = WS.personas.map(p => `
        <label class="persona-item" title="${escapeHtml(p.focus)}">
            <input type="checkbox" value="${p.key}" ${WS.reviewPersonas.includes(p.key) ? "checked" : ""}>
            <span>${escapeHtml(p.label)}</span>
        </label>
    `).join("");
}

function selectedPersonaKeys() {
    const container = wsEl("review-personas");
    if (!container) return WS.reviewPersonas;
    const checked = Array.from(container.querySelectorAll("input[type=checkbox]:checked"))
        .map(input => input.value);
    return checked.length ? checked : WS.reviewPersonas;
}

// ─── Kasa (Proje) Yönetimi ─────────────────────────────────────────────
async function loadProjects(preferredId) {
    const data = await wsJson("/api/projects");
    if (data.__error) return wsToastError(data, "Kasalar yüklenemedi: ");

    WS.projects = data.projects || [];
    const select = wsEl("project-select");
    if (select) {
        select.innerHTML = "";
        WS.projects.forEach(p => select.add(new Option(p.title || p.id, p.id)));
        if (!WS.projects.length) select.add(new Option("— Kasa yok, yeni oluşturun —", ""));
    }

    const wanted = preferredId || data.active || (WS.projects[0] && WS.projects[0].id);
    if (wanted) {
        await activateProject(wanted, true);
    } else {
        WS.activeProject = null;
    }
}

async function activateProject(projectId, silent = false) {
    if (!projectId) return;
    const select = wsEl("project-select");
    if (projectSwitchPending || pendingWorkspaceActions) {
        if (select && WS.activeProject) select.value = WS.activeProject.id;
        return showToast("Devam eden işlem bitince kasa değiştirebilirsiniz", "info");
    }
    captureDraft();
    projectSwitchPending = true;
    const editor = wsEl("editor");
    if (editor) editor.contentEditable = "false";
    if (select) select.disabled = true;
    const previousProject = WS.activeProject;
    try {
    if (!await drafts.flush()) throw new Error("Taslak kaydedilemedi; kasa değişimi durduruldu");
    const detail = await wsJson(`/api/projects/${projectId}`);
    if (detail.__error) throw new Error(detail.__error);
    const result = await wsJson(`/api/projects/${projectId}/activate`, { method: "POST" });
    if (result.__error) throw new Error(result.__error);

    const content = await drafts.load(projectId);
    WS.activeProject = detail;
    setEditorText(content, drafts.document);
    if (draftObserver) draftObserver.takeRecords();
    // Normalize browser paragraph serialization without scheduling a false edit.
    drafts.content = getEditorText();
    WS.savedRange = null;
    window.lastOutput = "";
    if (typeof hideGhostText === "function") hideGhostText();

    if (select) select.value = projectId;
    if (wsEl("citation-style")) wsEl("citation-style").value = WS.activeProject.citation_style || "";
    if (wsEl("style-profile")) wsEl("style-profile").value = WS.activeProject.style_profile || "";
    if (wsEl("humanize-strength")) {
        wsEl("humanize-strength").value = WS.activeProject.humanize_strength || "balanced";
    }
    restorePaperFormState(WS.activeProject);
    bindPaperFormPersistence();
    updateCitationStyleHint();

    if (!silent) showToast(`Kasa açıldı: ${WS.activeProject.title}`, "success");

    await Promise.all([loadVaultTree(), loadReferences(), loadWorkspaceStatus()]);
    await loadRunHistory();
    } catch (error) {
        if (select && previousProject) select.value = previousProject.id;
        showToast(error.message, "error");
    } finally {
        projectSwitchPending = false;
        if (editor) editor.contentEditable = WS.activeProject ? "true" : "false";
        if (select) select.disabled = false;
    }
}

async function onProjectChange() {
    const select = wsEl("project-select");
    if (select && select.value) await activateProject(select.value);
}

async function updateProjectSettings() {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");

    const payload = {
        citation_style: wsEl("citation-style") ? wsEl("citation-style").value : undefined,
        style_profile: wsEl("style-profile") ? wsEl("style-profile").value : undefined,
        humanize_strength: wsEl("humanize-strength") ? wsEl("humanize-strength").value : undefined,
    };
    const result = await wsJson(`/api/projects/${WS.activeProject.id}`,
        { method: "PATCH", body: payload });
    if (result.__error) return wsToastError(result, "Ayar kaydedilemedi: ");

    WS.activeProject = { ...WS.activeProject, ...(result.project || {}) };
    showToast("Kasa ayarları güncellendi", "success");
    updateCitationStyleHint();
    await loadReferences();
}

function openProjectModal() {
    openModalById("project-modal");
}

async function createProject() {
    const title = wsEl("new-project-title").value.trim();
    if (!title) return showToast("Makale başlığı gerekli", "error");

    const payload = {
        title,
        topic: wsEl("new-project-topic").value.trim(),
        objective: wsEl("new-project-objective").value.trim(),
        citation_style: wsEl("new-project-style").value,
        style_profile: wsEl("new-project-profile").value,
        target_journal: wsEl("new-project-journal").value.trim(),
        language: wsEl("new-project-language").value,
    };

    const result = await wsJson("/api/projects", { method: "POST", body: payload });
    if (result.__error) return wsToastError(result, "Kasa oluşturulamadı: ");

    closeModalById("project-modal");
    ["new-project-title", "new-project-topic", "new-project-objective", "new-project-journal"]
        .forEach(id => { if (wsEl(id)) wsEl(id).value = ""; });

    showToast("Yeni kasa oluşturuldu", "success");
    await loadProjects(result.project.id);
}

async function deleteActiveProject() {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");
    const ok = confirm(`"${WS.activeProject.title}" kasası tüm kaynak, not ve vektörleriyle silinsin mi?`);
    if (!ok) return;

    const result = await wsJson(`/api/projects/${WS.activeProject.id}`, { method: "DELETE" });
    if (result.__error) return wsToastError(result, "Silinemedi: ");

    showToast("Kasa silindi", "info");
    WS.activeProject = null;
    await loadProjects();
}

async function backupActiveProject() {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");
    showToast("Kasa yedeği hazırlanıyor...", "info");
    const result = await wsJson(`/api/projects/${encodeURIComponent(WS.activeProject.id)}/backup`, {
        method: "POST", timeout: 600000,
    });
    if (result.__error) return wsToastError(result, "Yedek oluşturulamadı: ");
    const link = document.createElement("a");
    link.href = result.download_url;
    link.download = result.filename || "kasa-yedegi.zip";
    document.body.appendChild(link);
    link.click();
    link.remove();
    showToast(`${result.files} dosyalı yedek indiriliyor`, "success");
}

function chooseProjectBackup() {
    const input = wsEl("project-backup-file");
    if (input) input.click();
}

async function restoreProjectBackup(file) {
    if (!file) return;
    const targetId = window.prompt(
        "Geri yüklenecek yeni kasa kimliği (boş bırakırsanız yedekteki kimlik kullanılır):", ""
    );
    if (targetId === null) return;
    const form = new FormData();
    form.append("file", file);
    const query = targetId.trim() ? `?project_id=${encodeURIComponent(targetId.trim())}` : "";
    showToast("Yedek bütünlüğü doğrulanıp kasa geri yükleniyor...", "info");
    try {
        const response = await fetch(`${API_BASE}/api/projects/restore${query}`, {
            method: "POST", body: form,
        });
        const result = await response.json().catch(() => ({}));
        if (!response.ok) return wsToastError({ __error: result.detail || `HTTP ${response.status}` }, "Geri yükleme başarısız: ");
        showToast("Kasa geri yüklendi", "success");
        await loadProjects(result.project.id);
    } catch (error) {
        wsToastError({ __error: error.message || "İstek başarısız" }, "Geri yükleme başarısız: ");
    }
}

// ─── Kasa (Obsidian) Notları ───────────────────────────────────────────
function renderTreeNodes(nodes, depth) {
    if (!nodes || !nodes.length) return "";
    const indent = 10 + depth * 12;
    return nodes.map(node => {
        if (node.type === "folder") {
            return `
                <div class="tree-folder" style="padding-left:${indent}px">📁 ${escapeHtml(node.name)}</div>
                ${renderTreeNodes(node.children, depth + 1)}
            `;
        }
        const icon = node.name === "00 Index.md" ? "📑" : "📄";
        const active = node.path === WS.activeNotePath ? " active" : "";
        const canDelete = node.path !== "00 Index.md";
        return `
            <div class="tree-note${active}" style="padding-left:${indent}px"
                 onclick="openNote('${encodeURIComponent(node.path)}')"
                 title="${escapeHtml(node.path)}">${icon} ${escapeHtml(node.name)}
                ${canDelete ? `<button class="mini-btn tree-delete" onclick="deleteVaultNote(event, '${encodeURIComponent(node.path)}')" title="Notu sil">🗑️</button>` : ""}
            </div>
        `;
    }).join("");
}

async function loadVaultTree() {
    const container = wsEl("vault-tree");
    if (!container) return;

    if (!WS.activeProject) {
        container.innerHTML = '<p class="placeholder-text">Kasa seçilmedi</p>';
        return;
    }

    const data = await wsJson(`/api/projects/${WS.activeProject.id}/vault/tree`);
    if (data.__error) return wsToastError(data, "Kasa okunamadı: ");

    const stats = data.stats || {};
    container.innerHTML = renderTreeNodes(data.tree, 0)
        || '<p class="placeholder-text">Kasa boş: kaynak yükleyin</p>';

        if (list.type === "table") {
            const rows = list.items;
            blocks.push(`<table class="editor-table"><tbody>${rows.map((row, index) =>
                `<tr>${row.map(cell => `<${index === 0 ? "th" : "td"}>${escapeHtml(cell)}</${index === 0 ? "th" : "td"}>`).join("")}</tr>`
            ).join("")}</tbody></table>`);
            list = null;
            return;
        }
    const summary = wsEl("ref-summary");
    if (summary && stats.notes !== undefined) {
        summary.textContent = `🗂️ ${stats.notes} not · ${stats.concepts} kavram · vektör: ${(WS.activeProject.stats || {}).references || 0} referans`;
    }
}

async function openNote(encodedPath) {
    const path = decodeURIComponent(encodedPath);
    if (!WS.activeProject) return;

    const data = await wsJson(
        `/api/projects/${WS.activeProject.id}/vault/note?path=${encodeURIComponent(path)}`
    );
    if (data.__error) return wsToastError(data, "Not okunamadı: ");

    WS.activeNotePath = path;
    wsEl("note-path").textContent = path;
    wsEl("note-modal-title").textContent = `📝 ${path.split("/").pop()}`;
    wsEl("note-content").value = data.content;
    openModalById("note-modal");
}

async function saveVaultNote() {
    if (!WS.activeProject || !WS.activeNotePath) return showToast("Not seçilmedi", "error");

    const result = await wsJson(`/api/projects/${WS.activeProject.id}/vault/note`, {
        method: "PUT",
        body: { path: WS.activeNotePath, content: wsEl("note-content").value },
    });
    if (result.__error) return wsToastError(result, "Kaydedilemedi: ");

    showToast("Not kaydedildi", "success");
    await loadVaultTree();
}

async function deleteVaultNote(event, encodedPath) {
    event?.stopPropagation();
    if (!WS.activeProject) return;
    const path = decodeURIComponent(encodedPath);
    if (!confirm(`${path} silinsin mi? Kaynak notlarında ilişkili referans ve vektörler de silinir.`)) return;

    const isSource = path.startsWith("sources/");
    const endpoint = isSource ? "vault/source-note" : "vault/note";
    const result = await wsJson(
        `/api/projects/${WS.activeProject.id}/${endpoint}?path=${encodeURIComponent(path)}`,
        { method: "DELETE" }
    );
    if (result.__error) return wsToastError(result, "Not silinemedi: ");

    if (WS.activeNotePath === path) {
        WS.activeNotePath = null;
        closeModalById("note-modal");
    }
    showToast("Not silindi", "info");
    await Promise.all([loadVaultTree(), loadReferences(), loadWorkspaceStatus()]);
}

async function rebuildVaultIndex() {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");

    const result = await wsJson(`/api/projects/${WS.activeProject.id}/vault/index`,
        { method: "POST" });
    if (result.__error) return wsToastError(result, "İndeks oluşturulamadı: ");

    showToast(`İndeks güncellendi (${result.path})`, "success");
    await loadVaultTree();
}

async function reindexVectors() {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");
    showToast("Kasa yeniden vektörleniyor...", "info");

    const result = await wsJson(`/api/projects/${WS.activeProject.id}/vault/reindex-vectors`,
        { method: "POST", timeout: 300000 });
    if (result.__error) return wsToastError(result, "Vektörleme başarısız: ");

    showToast(`${result.notes_indexed} not → ${result.chunks} parça indekslendi`, "success");
    await loadVaultTree();
}

// ─── Editör Komutları ve Seçim Yardımcıları ───────────────────────────
function execCmd(command) {
    document.execCommand(command, false, null);
}

function saveSelectionRange() {
    const sel = window.getSelection();
    return (sel && sel.rangeCount) ? sel.getRangeAt(0).cloneRange() : null;
}

function restoreSelectionRange(range) {
    if (!range) return;
    const sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
}

function replaceSelection(text) {
    if (!text) return;
    document.execCommand("insertText", false, text);
    if (typeof updateCounts === "function") updateCounts();
}

function getCursorIndices() {
    const editor = wsEl("editor");
    const sel = window.getSelection();
    if (!editor || !sel || !sel.rangeCount) return null;
    const range = sel.getRangeAt(0);

    const before = range.cloneRange();
    before.selectNodeContents(editor);
    before.setEnd(range.startContainer, range.startOffset);

    const after = range.cloneRange();
    after.selectNodeContents(editor);
    after.setStart(range.endContainer, range.endOffset);

    const start = before.toString().length;
    return { start, end: start + range.toString().length, full: editor.innerText || "" };
}

// ─── Tablo ve Resim ───────────────────────────────────────────────────
function insertTable() {
    openModalById("table-modal");
}

function insertEquation() {
    openModalById("equation-modal");
    const input = wsEl("equation-content");
    if (input) input.focus();
}

function closeEquationModal() {
    closeModalById("equation-modal");
}

function executeInsertEquation() {
    const equation = wsEl("equation-content")?.value.trim();
    if (!equation) return showToast("Denklem ifadesi gerekli", "error");
    restoreSelectionRange(WS.savedRange);
    document.execCommand(
        "insertHTML",
        false,
        `<div class="editor-equation" data-equation="true">${escapeHtml(equation)}</div><p><br></p>`
    );
    closeEquationModal();
    if (typeof updateCounts === "function") updateCounts();
}

function closeTableModal() {
    closeModalById("table-modal");
}

function executeInsertTable() {
    const rows = Math.max(1, parseInt(wsEl("table-rows").value || "3", 10));
    const cols = Math.max(1, parseInt(wsEl("table-cols").value || "3", 10));
    const caption = wsEl("table-caption").value.trim();

    let html = "";
    if (caption) html += `<p><em>${escapeHtml(caption)}</em></p>`;
    html += '<table class="editor-table"><tbody>';
    for (let r = 0; r < rows; r++) {
        html += "<tr>";
        for (let c = 0; c < cols; c++) {
            html += `<td>${r === 0 ? `Başlık ${c + 1}` : "&nbsp;"}</td>`;
        }
        html += "</tr>";
    }
    html += "</tbody></table><p><br></p>";

    restoreSelectionRange(WS.savedRange);
    document.execCommand("insertHTML", false, html);
    closeTableModal();
    if (typeof updateCounts === "function") updateCounts();
}

function insertImage() {
    const url = prompt("Resim URL'si:");
    if (!url) return;
    let parsed;
    try {
        parsed = new URL(url, window.location.href);
    } catch (_) {
        return showToast("Geçerli bir resim URL'si girin", "error");
    }
    if (!["http:", "https:"].includes(parsed.protocol)) {
        return showToast("Yalnızca HTTP veya HTTPS resim adresleri desteklenir", "error");
    }
    const alt = prompt("Alternatif metin:", "figür") || "figür";
    restoreSelectionRange(WS.savedRange);
    document.execCommand(
        "insertHTML",
        false,
        `<p class="editor-image"><img src="${escapeHtml(parsed.href)}" alt="${escapeHtml(alt)}"></p><p><br></p>`
    );
    if (typeof updateCounts === "function") updateCounts();
}

// ─── Bölge Bazlı Düzenleme ────────────────────────────────────────────
function editSelectedRegion() {
    const selected = getSelectedText();
    if (!selected) return showToast("Önce metin seçin", "error");
    WS.savedRange = saveSelectionRange();
    wsEl("selected-text-preview").textContent = selected.slice(0, 400);
    openModalById("region-modal");
}

function closeRegionModal() {
    closeModalById("region-modal");
}

async function executeRegionEdit() {
    const instruction = wsEl("region-instruction").value.trim();
    if (!instruction) return showToast("Düzenleme komutu gerekli", "error");

    const indices = getCursorIndices();
    if (!indices) return showToast("Seçim bulunamadı", "error");

    const model = wsEl("region-model").value;
    const result = await wsJson("/api/tools/edit-region", {
        method: "POST",
        body: {
            full_text: indices.full,
            start_index: indices.start,
            end_index: indices.end,
            instruction,
            model,
            project_id: WS.activeProject ? WS.activeProject.id : null,
        },
        timeout: 240000,
    });
    if (result.__error) return wsToastError(result, "Düzenleme başarısız: ");

    setEditorText(result.full_text);
    closeRegionModal();
    showToast("Seçili bölge güncellendi", "success");
}

// ─── Seçimi Geliştir / Genişlet ───────────────────────────────────────
async function rewriteSelection() {
    const selected = getSelectedText();
    if (!selected) return showToast("Önce metin seçin", "error");

    const range = saveSelectionRange();
    showToast("Metin geliştiriliyor...", "info");

    const result = await wsJson("/api/tools/rewrite", {
        method: "POST",
        body: { text: selected, model: wsEl("rag-model").value,
                provider: wsEl("provider").value },
        timeout: 240000,
    });
    if (result.__error) return wsToastError(result, "Geliştirme başarısız: ");

    restoreSelectionRange(range);
    replaceSelection(result.rewritten);
    showToast("Seçim geliştirildi", "success");
}

async function expandSelection() {
    const selected = getSelectedText();
    if (!selected) return showToast("Önce metin seçin", "error");

    const range = saveSelectionRange();
    showToast("Paragraf genişletiliyor...", "info");

    const result = await wsJson("/api/tools/expand", {
        method: "POST",
        body: { paragraph: selected, model: wsEl("rag-model").value,
                provider: wsEl("provider").value },
        timeout: 240000,
    });
    if (result.__error) return wsToastError(result, "Genişletme başarısız: ");

    restoreSelectionRange(range);
    replaceSelection(result.expanded);
    showToast("Paragraf genişletildi", "success");
}

// ─── Araç Modalı ──────────────────────────────────────────────────────
function showTool(tool) {
    window.currentTool = tool;

    const titles = {
        rewrite: "✍️ Metni Geliştir",
        expand: "📐 Paragraf Genişlet",
        outline: "🗂️ Taslak Oluştur",
        evaluate: "✅ Kalite Kontrol",
        citation: "📎 Atıfları Dönüştür",
    };
    wsEl("modal-title").textContent = titles[tool] || "Araç";

    const selected = getSelectedText();
    const editorText = getEditorText();
    const styleOptions = citationStyleOptionMarkup(WS.citationStyles);
    const currentStyle = WS.activeProject ? WS.activeProject.citation_style : "ieee";

    const bodies = {
        rewrite: `
            <label>Metin (seçim yoksa tüm editör):</label>
            <textarea id="tool-input" class="input-field textarea-field">${escapeHtml(selected || editorText)}</textarea>
            <label>Sağlayıcı:</label>
            <select id="tool-provider" class="input-field"></select>
            <label>Model:</label>
            <select id="tool-model" class="input-field"></select>
            <label>Özel talimat:</label>
            <textarea id="tool-instructions" class="input-field textarea-field"
                placeholder="Örn: Teknik terimleri koru, cümleleri kısalt ve sonuç bölümüne uygun yaz."></textarea>`,
        expand: `
            <label>Genişletilecek paragraf:</label>
            <textarea id="tool-input" class="input-field textarea-field">${escapeHtml(selected || "")}</textarea>
            <label>Sağlayıcı:</label>
            <select id="tool-provider" class="input-field"></select>
            <label>Model:</label>
            <select id="tool-model" class="input-field"></select>
            <label>Özel talimat:</label>
            <textarea id="tool-instructions" class="input-field textarea-field"
                placeholder="Örn: İki paragraf ekle, mekanizmayı açıkla ve atıfları koru."></textarea>`,
        outline: `
            <label>Araştırma konusu:</label>
            <input id="tool-topic" class="input-field" value="${escapeHtml(wsEl("research-topic").value)}">
            <label>Araştırma amacı:</label>
            <input id="tool-objective" class="input-field" value="${escapeHtml(wsEl("research-objective").value)}">`,
        evaluate: `
            <div class="quick-tip">Editördeki metin üç eksende değerlendirilir: kaynak sadakati,
            atıf doğruluğu ve insansı üslup (AI izi).</div>
            <label class="check-row"><input id="semantic-review" type="checkbox">
            Seçilen kaynak alıntılarıyla anlamsal iddia–kanıt incelemesi yap</label>
            <div class="quick-tip">Bu seçenek ek model çağrıları yapar. Kaynak yetersizse karar “belirsiz” kalır.</div>
            <label>Sağlayıcı:</label><select id="tool-provider" class="input-field"></select>
            <label>Model:</label><select id="tool-model" class="input-field"></select>`,
        citation: `
            <label>Metin (atıf jetonları [[@CiteKey]] içermeli):</label>
            <textarea id="tool-input" class="input-field textarea-field">${escapeHtml(editorText)}</textarea>
            <label>Hedef dergi formatı:</label>
            <select id="tool-format" class="input-field">${styleOptions}</select>`,
    };

    wsEl("modal-body").innerHTML = bodies[tool] || "";
    if (wsEl("tool-format")) wsEl("tool-format").value = currentStyle;
    if (tool === "rewrite" || tool === "expand" || tool === "evaluate") populateToolModelSelectors();
    openModalById("tool-modal");
}

function populateToolModelSelectors() {
    const providerSelect = wsEl("tool-provider");
    const modelSelect = wsEl("tool-model");
    if (!providerSelect || !modelSelect) return;

    providerSelect.innerHTML = "";
    Object.keys(WS.providers || { ollama: {} }).forEach(provider => {
        const info = WS.providers[provider] || {};
        providerSelect.add(new Option(info.label || provider, provider));
    });
    providerSelect.value = currentProvider();

    const refresh = () => {
        const models = chatModelsOnly(modelsForProvider(providerSelect.value));
        fillSelect(modelSelect, models.map(model => ({ value: model, label: model })),
            "value", "label", wsEl("rag-model")?.value);
    };
    providerSelect.addEventListener("change", refresh);
    refresh();
}

function closeModal() {
    closeModalById("tool-modal");
}

async function executeTool() {
    const tool = window.currentTool;
    const model = wsEl("tool-model")?.value || wsEl("rag-model").value;
    const provider = wsEl("tool-provider")?.value || wsEl("provider").value;
    const instructions = wsEl("tool-instructions")?.value.trim() || "";
    const projectId = WS.activeProject ? WS.activeProject.id : null;

    let result = null;

    if (tool === "rewrite") {
        result = await wsJson("/api/tools/rewrite", {
            method: "POST",
            body: { text: wsEl("tool-input").value, model, provider, instructions },
            timeout: 240000,
        });
        if (result.__error) return wsToastError(result, "Hata: ");
        showOutput(result.rewritten, "Geliştirilmiş Metin");

    } else if (tool === "expand") {
        result = await wsJson("/api/tools/expand", {
            method: "POST",
            body: { paragraph: wsEl("tool-input").value, model, provider, instructions },
            timeout: 240000,
        });
        if (result.__error) return wsToastError(result, "Hata: ");
        showOutput(result.expanded, "Genişletilmiş Paragraf");

    } else if (tool === "outline") {
        result = await wsJson("/api/tools/outline", {
            method: "POST",
            body: {
                research_topic: wsEl("tool-topic").value,
                research_objective: wsEl("tool-objective").value,
                model, provider,
            },
            timeout: 240000,
        });
        if (result.__error) return wsToastError(result, "Hata: ");
        showOutput(result.outline, "Taslak");

    } else if (tool === "evaluate") {
        const evaluation = await wsJson("/api/quality/evaluate", {
            method: "POST",
            body: {
                generated_text: getEditorText(), model, provider, project_id: projectId,
                semantic_review: Boolean(wsEl("semantic-review")?.checked),
            },
            timeout: 300000,
        });
        if (evaluation.__error) return wsToastError(evaluation, "Değerlendirme hatası: ");
        renderQualityReport(evaluation);
        if (evaluation.style) renderStyleReport(evaluation.style);
        showToast("Kalite değerlendirmesi tamamlandı", "success");

    } else if (tool === "citation") {
        result = await wsJson("/api/citations/reformat", {
            method: "POST",
            body: {
                text: wsEl("tool-input").value,
                target_format: wsEl("tool-format").value,
                project_id: projectId,
            },
            timeout: 120000,
        });
        if (result.__error) return wsToastError(result, "Dönüşüm hatası: ");

        const missing = (result.unknown_citekeys || []).length
            ? `\n\n⚠️ Eşleşmeyen anahtarlar: ${result.unknown_citekeys.join(", ")}`
            : "";
        const bib = result.bibliography
            ? `\n\n### Kaynakça (${result.format_label})\n\n${result.bibliography}`
            : "";
        showOutput(result.converted_text + bib + missing, `Atıflar — ${result.format_label}`);
        await loadReferences();
    }

    closeModal();
}

function showOutput(text, title) {
    const area = wsEl("output-area");
    if (!area) return;
    window.lastOutput = text;

    area.innerHTML = `
        <div class="output-title">${escapeHtml(title || "Üretim")}</div>
        <div class="output-text">${escapeHtml(text).replace(/\n/g, "<br>")}</div>
    `;
    const insertBtn = wsEl("insert-output-btn");
    if (insertBtn) insertBtn.style.display = "inline-block";
}

function insertOutputToEditor() {
    const text = window.lastOutput;
    if (!text) return showToast("Eklenecek çıktı yok", "error");
    restoreSelectionRange(WS.savedRange);
    document.execCommand("insertHTML", false,
        wsText(text).split(/\n{2,}/)
            .map(b => `<p>${escapeHtml(b).replace(/\n/g, "<br>")}</p>`).join(""));
    if (typeof updateCounts === "function") updateCounts();
    showToast("Çıktı editöre eklendi", "success");
}

// ─── RAG Üretimi ──────────────────────────────────────────────────────
function ragGenerateForCursor() {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");
    WS.savedRange = saveSelectionRange();
    openModalById("rag-modal");
}

function closeRagModal() {
    closeModalById("rag-modal");
}

async function executeRagGenerate() {
    const query = wsEl("rag-query").value.trim();
    if (!query) return showToast("Sorgu gerekli", "error");

    showToast("Kasadan bağlam toplanıyor ve metin üretiliyor...", "info");

    const result = await wsJson("/api/rag/generate", {
        method: "POST",
        body: {
            query,
            section_type: wsEl("rag-section-type").value,
            additional_instructions: wsEl("rag-instructions").value,
            model: wsEl("rag-model").value,
            provider: wsEl("provider").value,
            project_id: WS.activeProject.id,
        },
        timeout: 300000,
    });
    if (result.__error) return wsToastError(result, "Üretim hatası: ");

    const bib = result.bibliography
        ? `\n\n### Kaynakça (${result.citation_style_label})\n\n${result.bibliography}`
        : "";
    const warn = (result.unknown_citekeys || []).length
        ? `\n\n⚠️ Eşleşmeyen anahtarlar: ${result.unknown_citekeys.join(", ")}`
        : "";

    showOutput(result.text + bib + warn,
        `RAG Üretimi (${result.sources_used} kaynak parçası)`);
    renderSources(result.chunks);
    sourceChatHistory.unshift({
        query,
        answer: result.text,
        sources: result.sources_used || 0,
    });
    if (sourceChatHistory.length > 10) sourceChatHistory.pop();
    renderSourceChatHistory();
    closeRagModal();
    showToast("Üretim tamamlandı", "success");
}

function renderSourceChatHistory() {
    const area = wsEl("source-chat-history");
    if (!area) return;
    if (!sourceChatHistory.length) {
        area.innerHTML = '<p class="placeholder-text">Henüz kaynaklı soru sorulmadı</p>';
        return;
    }
    area.innerHTML = sourceChatHistory.map(item => `
        <div class="source-chat-item">
            <div class="source-chat-query">${escapeHtml(item.query)}</div>
            <div class="source-chat-answer">${escapeHtml(item.answer.slice(0, 260))}${item.answer.length > 260 ? "..." : ""}</div>
            <div class="source-chat-meta">${item.sources} kaynak parçası</div>
        </div>
    `).join("");
}

function renderSources(chunks) {
    const area = wsEl("sources-area");
    if (!area) return;

    if (!chunks || !chunks.length) {
        area.innerHTML = '<p class="placeholder-text">Kaynak kullanılmadı</p>';
        return;
    }

    area.innerHTML = chunks.map((chunk, i) => {
        const meta = chunk.metadata || {};
        const citekey = meta.citekey || "";
        const page = meta.page ? `|${meta.page}` : "";
        const sourceUrl = citekey && WS.activeProject
            ? `/api/projects/${encodeURIComponent(WS.activeProject.id)}/references/${encodeURIComponent(citekey)}/source`
            : "";
        return `
            <div class="source-item">
                <div class="source-head">[${i + 1}] ${escapeHtml(meta.citekey || "?")} · ${escapeHtml(meta.year || "")}</div>
                <div class="source-meta">${escapeHtml(meta.title || "")}</div>
                <div class="source-section">${escapeHtml(meta.section || "")} ${meta.page ? "· s. " + escapeHtml(meta.page) : ""}</div>
                <div class="source-text">${escapeHtml(chunk.text || "")}</div>
                ${citekey ? `<button class="mini-btn source-citation-btn" data-citekey="${escapeHtml(citekey)}" data-page="${escapeHtml(page.slice(1))}" title="Bu kanıta atıf ekle">📎 Atıf ekle</button>` : ""}
                ${sourceUrl ? `<a class="mini-btn source-open-btn" href="${sourceUrl}${meta.page ? `#page=${encodeURIComponent(meta.page)}` : ""}" target="_blank" rel="noopener">📄 Kaynağı aç</a>` : ""}
            </div>
        `;
    }).join("");
    area.querySelectorAll(".source-citation-btn").forEach(button => {
        button.addEventListener("click", () => {
            insertSourceCitation(button.dataset.citekey, button.dataset.page);
        });
    });
}

function insertSourceCitation(citekey, page = "") {
    if (!citekey) return;
    restoreSelectionRange(WS.savedRange);
    const token = `[[@${citekey}${page ? `|${page}` : ""}]]`;
    document.execCommand("insertText", false, token);
    if (typeof updateCounts === "function") updateCounts();
    showToast("Kanıt atfı editöre eklendi", "success");
}

// ─── Kalite Raporu ────────────────────────────────────────────────────
function renderQualityReport(evaluation) {
    const area = wsEl("quality-report");
    if (!area) return;

    const passed = evaluation.overall_passed !== undefined
        ? evaluation.overall_passed : evaluation.passed;
    const citations = evaluation.citations || {};
    const style = evaluation.style || {};
    const claimSupport = citations.claim_support || {};
    const semanticReview = claimSupport.semantic_review || null;
    const evidenceClaims = (claimSupport.claims || []).filter(claim =>
        (claim.evidence_links || []).length
    ).slice(0, 5);
    const evidenceHtml = evidenceClaims.map(claim => {
        const links = (claim.evidence_links || []).map(link => {
            const sourceUrl = link.citekey && WS.activeProject
                ? `/api/projects/${encodeURIComponent(WS.activeProject.id)}/references/${encodeURIComponent(link.citekey)}/source`
                : "";
            const location = [link.citekey, link.page ? `s. ${link.page}` : "", link.section]
                .filter(Boolean).join(" · ");
            return `<div class="claim-evidence-link">
                <span>${escapeHtml(location || "Kaynak konumu yok")}</span>
                ${sourceUrl ? `<a href="${sourceUrl}${link.page ? `#page=${encodeURIComponent(link.page)}` : ""}" target="_blank" rel="noopener">Kaynağı aç</a>` : ""}
                <div>${escapeHtml(link.excerpt || "")}</div>
            </div>`;
        }).join("");
        const status = claim.status === "supported" ? "destek sinyali" :
            (claim.status === "contradicted" ? "açık çelişki" : "belirsiz");
        return `<div class="claim-evidence">
            <b>${escapeHtml(status)}:</b> ${escapeHtml(claim.sentence || "")}${links}
        </div>`;
    }).join("");
    const semanticHtml = semanticReview ? (semanticReview.claims || []).map(claim => {
        const label = claim.verdict === "supported" ? "anlamsal destek" :
            (claim.verdict === "contradicted" ? "anlamsal çelişki" : "anlamsal belirsizlik");
        return `<div class="claim-evidence"><b>${escapeHtml(label)}:</b> ${escapeHtml(claim.sentence || "")}<br>` +
            `<span class="metric-inline">${escapeHtml(claim.reason || "")}</span></div>`;
    }).join("") : "";

    area.innerHTML = `
        <div class="quality-line">
            <span class="badge ${passed ? "ok" : "warn"}">${passed ? "GEÇTİ" : "İYİLEŞTİRME GEREKLİ"}</span>
        </div>
        <div class="metric-row"><span>Sadakat (kaynak uyumu)</span>
            <b>${evaluation.faithfulness_score !== undefined ? evaluation.faithfulness_score : "-"}</b></div>
        <div class="metric-row"><span>Atıf denetimi</span>
            <b>${citations.score !== undefined ? citations.score : "-"}</b></div>
        <div class="metric-row"><span>AI izi skoru (düşük iyi)</span>
            <b>${style.ai_trace_score !== undefined ? style.ai_trace_score : "-"}</b></div>
        ${(evaluation.unsupported_statements || []).length
            ? `<div class="issue-list"><b>Desteklenmeyen ifadeler:</b>
                ${evaluation.unsupported_statements.map(s => `<div class="issue">• ${escapeHtml(s)}</div>`).join("")}</div>`
            : ""}
        ${(citations.findings || []).length
            ? `<div class="issue-list"><b>Atıf bulguları:</b>
                ${citations.findings.map(f => `<div class="issue ${f.severity}">[${f.severity}] ${escapeHtml(f.message)}</div>`).join("")}</div>`
            : ""}
        ${evidenceHtml
            ? `<div class="issue-list claim-evidence-list"><b>İddia–kanıt bağlantıları (sezgisel):</b>
                ${evidenceHtml}
                <div class="metric-inline">Konum, iddia metniyle seçilen kaynak parçasını gösterir; bilimsel doğrulama kararı değildir.</div>
               </div>`
            : ""}
        ${semanticHtml
            ? `<div class="issue-list claim-evidence-list"><b>İddia–kanıt anlamsal incelemesi (model destekli):</b>
                ${semanticHtml}
                <div class="metric-inline">${escapeHtml(semanticReview.limitations || "")}</div>
               </div>`
            : ""}
    `;
}

// ─── İnsansı Yazım Raporu ─────────────────────────────────────────────
function renderStyleReport(analysis) {
    const area = wsEl("style-report");
    if (!area || !analysis) return;

    WS.lastAnalysis = analysis;
    const metrics = analysis.metrics || {};
    const riskClass = analysis.risk_level === "low" ? "ok"
        : (analysis.risk_level === "medium" ? "warn" : "bad");

    area.innerHTML = `
        <div class="quality-line">
            <span class="badge ${riskClass}">
                AI izi: ${analysis.ai_trace_score} / 100 (${analysis.risk_level})
            </span>
        </div>
        <div class="metric-row"><span>Cümle ritmi (CV)</span><b>${metrics.burstiness_cv}</b></div>
        <div class="metric-row"><span>Ortalama cümle uzunluğu</span><b>${metrics.mean_sentence_len}</b></div>
        <div class="metric-row"><span>Bağlaç / 100 kelime</span><b>${metrics.connective_per_100w}</b></div>
        <div class="metric-row"><span>Uzun tire / 1000 kelime</span><b>${metrics.em_dash_per_1000w}</b></div>
        ${(analysis.flagged_patterns || []).length
            ? `<div class="issue-list"><b>Tespit edilen kalıplar:</b>
                ${analysis.flagged_patterns.slice(0, 8).map(p =>
                    `<div class="issue">• ${escapeHtml(p.label)} (${p.count}x) — ${escapeHtml(p.suggestion)}</div>`
                ).join("")}</div>`
            : '<div class="metric-row"><span>Kalıp taraması</span><b>temiz</b></div>'}
        ${(analysis.suggestions || []).length
            ? `<div class="issue-list"><b>Öneriler:</b>
                ${analysis.suggestions.slice(0, 5).map(s => `<div class="issue">• ${escapeHtml(s)}</div>`).join("")}</div>`
            : ""}
    `;
}

async function analyzeEditorStyle() {
    const text = getEditorText();
    if (text.trim().length < 40) return showToast("Analiz için metin çok kısa", "error");

    const result = await wsJson("/api/style/analyze", {
        method: "POST",
        body: { text, project_id: WS.activeProject ? WS.activeProject.id : null },
    });
    if (result.__error) return wsToastError(result, "Analiz hatası: ");

    renderStyleReport(result);
    showToast(`AI izi skoru: ${result.ai_trace_score} (${result.risk_level})`, "info");
}

async function humanizeEditor() {
    const text = getEditorText();
    if (text.trim().length < 40) return showToast("Metin çok kısa", "error");

    showToast("Metin insansılaştırılıyor...", "info");
    const result = await wsJson("/api/style/humanize", {
        method: "POST",
        body: {
            text,
            project_id: WS.activeProject ? WS.activeProject.id : null,
            strength: wsEl("humanize-strength") ? wsEl("humanize-strength").value : "balanced",
            model: wsEl("rag-model").value,
            provider: wsEl("provider").value,
            use_model: true,
        },
        timeout: 300000,
    });
    if (result.__error) return wsToastError(result, "İnsansılaştırma hatası: ");

    setEditorText(result.text);
    renderStyleReport(result.after);
    (result.warnings || []).forEach(w => showToast(w, "info"));
    showToast(`AI izi: ${result.before.ai_trace_score} → ${result.after.ai_trace_score}`, "success");

    if (WS.activeProject) {
        await wsJson(`/api/projects/${WS.activeProject.id}/draft`, {
            method: "POST",
            body: { content: result.text, save_version_file: true, label: "insansilastirma" },
        });
    }
}

// ─── Hakem Değerlendirmesi ────────────────────────────────────────────
async function runReviewPanel() {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");
    const draft = getEditorText();
    if (draft.trim().length < 80) return showToast("Hakemlik için metin çok kısa", "error");

    const round = WS.lastReport ? (WS.lastReport.round || 1) + 1 : 1;
    showToast(`Hakemler değerlendiriyor (tur ${round})...`, "info");

    const data = await wsJson(`/api/projects/${WS.activeProject.id}/review/panel`, {
        method: "POST",
        body: {
            draft,
            personas: selectedPersonaKeys(),
            round_number: round,
            save: true,
            model: wsEl("rag-model").value,
            provider: wsEl("provider").value,
        },
        timeout: 600000,
    });
    if (data.__error) return wsToastError(data, "Hakemlik hatası: ");

    WS.lastReport = data.report;
    WS.reportLabel = data.report_label;
    WS.selectedItems = new Set();

    renderReviewReport(data.report);
    showToast(`Rapor hazır: ${data.report.summary.recommendation_label}`, "success");

    await wsJson(`/api/projects/${WS.activeProject.id}/draft`, {
        method: "POST",
        body: { content: draft, save_version_file: true, label: `hakem-tur${round}-oncesi` },
    });
}

function renderReviewReport(report) {
    const area = wsEl("review-report");
    if (!area || !report) return;

    const summary = report.summary || {};
    const items = report.items || [];
    const style = (report.objective_checks || {}).style || {};
    const citations = (report.objective_checks || {}).citations || {};

    const itemHtml = items.map(item => {
        const evidence = item.evidence || {};
        const sourceLinks = (evidence.references || []).filter(ref => ref.known).map(ref => {
            const sourceUrl = WS.activeProject
                ? `/api/projects/${encodeURIComponent(WS.activeProject.id)}/references/${encodeURIComponent(ref.citekey)}/source`
                : "";
            const location = `${ref.citekey}${ref.page ? ` · s. ${ref.page}` : ""}`;
            return sourceUrl
                ? `<a href="${sourceUrl}${ref.page ? `#page=${encodeURIComponent(ref.page)}` : ""}" target="_blank" rel="noopener">📄 ${escapeHtml(location)}</a>`
                : escapeHtml(location);
        });
        const evidenceHtml = evidence.matched
            ? `<div class="review-evidence">📍 Taslak konumu: ${evidence.start + 1}–${evidence.end}${sourceLinks.length ? ` · ${sourceLinks.join(" · ")}` : ""}</div>`
            : evidence.warning
                ? `<div class="review-evidence warning">⚠️ ${escapeHtml(evidence.warning)}</div>`
                : "";
        return `
        <div class="review-item ${item.severity}">
            <label class="review-head">
                <input type="checkbox" value="${escapeHtml(item.id)}"
                       onchange="toggleReviewItem('${escapeHtml(item.id)}', this.checked)">
                <span class="sev-tag ${item.severity}">${item.severity === "major" ? "MAJOR" : "minor"}</span>
                <span class="persona-tag">${escapeHtml(item.persona_label || item.persona)}</span>
            </label>
            ${item.quote ? `<div class="review-quote">“${escapeHtml(item.quote)}”</div>` : ""}
            ${evidenceHtml}
            <div class="review-comment">${escapeHtml(item.comment || "")}</div>
            ${item.suggestion ? `<div class="review-suggestion">➡️ ${escapeHtml(item.suggestion)}</div>` : ""}
        </div>
    `;
    }).join("");

    area.innerHTML = `
        <div class="quality-line">
            <span class="badge ${summary.recommendation === "accept" ? "ok" : "warn"}">
                ${escapeHtml(summary.recommendation_label || "-")}
            </span>
            <span class="metric-inline">${summary.major_count} major · ${summary.minor_count} minor</span>
        </div>
        <div class="metric-row"><span>AI izi (hakem anındaki)</span><b>${style.ai_trace_score}</b></div>
        <div class="metric-row"><span>Atıf denetimi</span><b>${citations.score}</b></div>
        ${(summary.degraded_personas || []).length
            ? `<div class="issue">⚠️ Model yanıtı alınamayan hakemler: ${summary.degraded_personas.join(", ")}</div>`
            : ""}
        <div class="review-items">${itemHtml || '<p class="placeholder-text">Madde yok</p>'}</div>
    `;

    const actions = wsEl("review-actions");
    if (actions) actions.style.display = items.length ? "flex" : "none";
}

function toggleReviewItem(id, checked) {
    if (checked) WS.selectedItems.add(id);
    else WS.selectedItems.delete(id);
}

async function applyReviewItems(auto) {
    if (!WS.activeProject || !WS.lastReport) {
        return showToast("Önce hakem panelini çalıştırın", "error");
    }

    const draft = getEditorText();
    const items = (WS.lastReport.items || []).filter(item =>
        auto ? true : WS.selectedItems.has(item.id));

    if (!items.length) return showToast("Uygulanacak madde seçilmedi", "error");

    let previewId = null;
    if (auto) {
        showToast("Otomatik düzeltme turu çalışıyor...", "info");
    } else {
        showToast("Seçilen maddeler için değişiklik önizlemesi hazırlanıyor...", "info");
        const preview = await wsJson(`/api/projects/${WS.activeProject.id}/review/preview`, {
            method: "POST",
            body: {
                draft, items, use_model: true, run_humanize: true,
                round_number: WS.lastReport.round || 1,
                model: wsEl("rag-model").value,
                provider: wsEl("provider").value,
            },
            timeout: 600000,
        });
        if (preview.__error) return wsToastError(preview, "Önizleme oluşturulamadı: ");
        showOutput(
            `Seçili hakem maddelerinin önerdiği değişiklik\n\n${preview.diff || "Metinsel fark yok."}\n\n` +
            `Uygulanacak: ${(preview.applied || []).length} · Atlanacak: ${(preview.skipped || []).length}\n` +
            "Bu önizleme henüz taslağa yazılmadı.",
            "Hakem Düzeltme Önizlemesi"
        );
        if (!preview.changed) return showToast("Önizleme taslakta değişiklik önermiyor", "info");
        if (!window.confirm("Önizlemedeki değişiklikler taslağa uygulansın mı?")) {
            return showToast("Hakem düzeltmesi uygulanmadı", "info");
        }
        previewId = preview.preview_id;
    }

    const result = await wsJson(`/api/projects/${WS.activeProject.id}/review/apply`, {
        method: "POST",
        body: {
            draft,
            items,
            auto,
            use_model: true,
            run_humanize: true,
            round_number: WS.lastReport.round || 1,
            model: wsEl("rag-model").value,
            provider: wsEl("provider").value,
            preview_id: previewId,
        },
        timeout: 600000,
    });
    if (result.__error) return wsToastError(result, "Düzeltme hatası: ");

    setEditorText(result.text);

    if (result.after && result.after.ai_trace_score !== undefined) {
        const previous = WS.lastAnalysis || {};
        renderStyleReport({
            ...previous,
            ai_trace_score: result.after.ai_trace_score,
            risk_level: result.after.style_ok ? "low" : "medium",
            metrics: previous.metrics || {},
        });
    }

    (result.warnings || []).forEach(w => showToast(w, "info"));
    if (result.rolled_back) showToast("Değişiklik geri alındı (iyileşme yok)", "info");

    showToast(`Uygulanan: ${(result.applied || []).length}, atlanan: ${(result.skipped || []).length}`,
        "success");
    if (result.diff_path) showToast(`Fark kaydı: ${result.diff_path}`, "info");

    await wsJson(`/api/projects/${WS.activeProject.id}/draft`, {
        method: "POST",
        body: { content: result.text, save_version_file: true, label: "hakem-duzeltme" },
    });
}

async function recheckDraft() {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");

    const result = await wsJson(`/api/projects/${WS.activeProject.id}/review/recheck`, {
        method: "POST",
        body: { draft: getEditorText() },
    });
    if (result.__error) return wsToastError(result, "Ölçüm hatası: ");

    renderStyleReport({ ...result.style, risk_level: result.style_ok ? "low" : "medium" });
    showToast(
        `AI izi: ${result.style.ai_trace_score} · atıf: ${result.citations.score} · ` +
        `${result.passed ? "geçti" : "iyileştirme gerekli"}`,
        result.passed ? "success" : "info"
    );
}

// ─── Dışa Aktarma ─────────────────────────────────────────────────────
function openExportModal() {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");
    openModalById("export-modal");
}

async function exportPaper() {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");

    const result = await wsJson(`/api/projects/${WS.activeProject.id}/export`, {
        method: "POST",
        body: {
            format: wsEl("export-format").value,
            draft: getEditorText(),
            style: wsEl("export-style").value,
        },
        timeout: 180000,
    });
    if (result.__error) return wsToastError(result, "Dışa aktarılamadı: ");

    const missing = (result.unknown_citekeys || []).length
        ? `<br>⚠️ Eşleşmeyen anahtarlar: ${result.unknown_citekeys.join(", ")}`
        : "";
    wsEl("export-result").innerHTML =
        `✅ ${escapeHtml(result.filename)} (${result.size} bayt)<br>` +
        `<code>data/projects/${escapeHtml(WS.activeProject.id)}/${escapeHtml(result.rel_path)}</code>` +
        missing;
    showToast("Dışa aktarma tamamlandı", "success");
}

// ─── Makale Üretimi (Paralel Ajanlar) ─────────────────────────────────
async function runMethodReview() {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");
    const topic = wsEl("research-topic").value.trim() || WS.activeProject.topic || "";
    const objective = wsEl("research-objective").value.trim() || WS.activeProject.objective || "";
    const result = await wsJson(
        `/api/projects/${encodeURIComponent(WS.activeProject.id)}/method-review`,
        {
            method: "POST",
            body: {
                research_topic: topic,
                research_objective: objective,
                design: wsEl("additional-notes").value.trim(),
            },
        }
    );
    if (result.__error) return wsToastError(result, "Yöntem kontrolü yapılamadı: ");
    showOutput(result.markdown, "Yöntem Tasarımı Kontrolü");
    showToast(`${result.coverage}/${result.total_checks} tasarım alanı belirtildi`, "info");
}

async function generatePaper() {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");

    const topic = wsEl("research-topic").value.trim() || (WS.activeProject.topic || "");
    const objective = wsEl("research-objective").value.trim() || (WS.activeProject.objective || "");
    if (!topic && !objective) return showToast("Araştırma konusu veya amacı girin", "error");

    const fallbackModel = wsEl("rag-model").value;
    const agentConfigs = {};
    ["title", "abstract", "introduction", "materials_methods", "results_discussion", "conclusion"]
        .forEach(key => {
            const providerSelect = wsEl(`agent-provider-${key}`);
            const select = wsEl(`agent-model-${key}`);
            agentConfigs[key] = {
                model: (select && select.value) ? select.value : fallbackModel,
                provider: (providerSelect && providerSelect.value)
                    ? providerSelect.value : currentProvider(),
            };
        });

    const status = wsEl("agent-status");
    if (status) status.innerHTML = '<div class="agent-running">⏳ Üretim kuyruğa alınıyor...</div>';

    const queued = await wsJson("/api/paper/runs", {
        method: "POST",
        body: {
            research_topic: topic,
            research_objective: objective,
            agent_configs: agentConfigs,
            additional_notes: wsEl("additional-notes").value,
            fim_model: wsEl("fim-model")?.value || fallbackModel,
            project_id: WS.activeProject.id,
            resolve_citations: true,
        },
        timeout: 30000,
    });

    if (queued.__error) {
        if (status) {
            status.innerHTML = `<div class="agent-error">❌ ${escapeHtml(queued.__error)}</div>`;
        }
        return wsToastError(queued, "Üretim kuyruğa alınamadı: ");
    }
    activePaperRun = { projectId: WS.activeProject.id, runId: queued.run_id };
    const cancel = wsEl("cancel-paper-run");
    if (cancel) cancel.hidden = false;
    showToast("Makale üretimi kuyruğa alındı.", "info");
    await loadRunHistory();
    await pollPaperRun(activePaperRun);
}

function renderPaperResult(result) {
    const status = wsEl("agent-status");
    if (status) {
        status.innerHTML = (result.agent_status || []).map(s => `
            <div class="agent-row ${s.status}">
                <span>${escapeHtml(s.section)}</span>
                <span class="agent-model">${escapeHtml(s.model)}</span>
                <span class="agent-state">${escapeHtml(s.status)}</span>
            </div>
        `).join("");
    }

    if (result.full_paper) {
        showOutput(result.full_paper, "Üretilen Makale (atıflar + kaynakça)");
    }
    if (result.status !== "completed") {
        showToast("Bazı bölümler üretilemedi. Ajan hata durumlarını kontrol edin.", "error");
    } else {
        showToast("Makale hazır. Editöre eklediğinizde otomatik kaydedilir.", "success");
    }
}

async function pollPaperRun(activeRun) {
    const status = wsEl("agent-status");
    while (activePaperRun && activePaperRun.runId === activeRun.runId &&
           WS.activeProject && WS.activeProject.id === activeRun.projectId) {
        const response = await wsJson(
            `/api/projects/${encodeURIComponent(activeRun.projectId)}/runs/${encodeURIComponent(activeRun.runId)}`,
            { timeout: 30000 }
        );
        if (response.__error) {
            if (status) status.innerHTML = `<div class="agent-error">❌ ${escapeHtml(response.__error)}</div>`;
            break;
        }
        const run = response.run || {};
        const state = run.status || "queued";
        if (["queued", "running", "cancelling"].includes(state)) {
            if (status) {
                const detail = Object.entries(run.agent_progress || {})
                    .map(([agent, agentState]) => `${escapeHtml(agent.replace("agent_", ""))}: ${escapeHtml(agentState)}`)
                    .join(" · ");
                status.innerHTML = `<div class="agent-running">${state === "queued" ? "⏳ Kuyrukta bekliyor" : "🔄 Bölümler üretiliyor"}${detail ? `<br><small>${detail}</small>` : ""}</div>`;
            }
            await new Promise(resolve => setTimeout(resolve, 1000));
            continue;
        }
        if (state === "completed" || state === "partial" || state === "failed") {
            if (response.result) renderPaperResult(response.result);
            else if (status) status.innerHTML = `<div class="agent-error">⚠️ Çıktı yalnızca önceki uygulama oturumunda tutulur; bu çalıştırmanın metni artık kullanılamıyor.</div>`;
        } else if (state === "cancelled") {
            if (status) status.innerHTML = '<div class="agent-error">Üretim iptal edildi; editöre sonuç yazılmadı.</div>';
            showToast("Makale üretimi iptal edildi.", "info");
        } else if (state === "interrupted") {
            if (status) status.innerHTML = '<div class="agent-error">Uygulama yeniden başlatıldığı için üretim kesildi. Yeniden başlatabilirsiniz.</div>';
        }
        break;
    }
    if (activePaperRun && activePaperRun.runId === activeRun.runId) activePaperRun = null;
    const cancel = wsEl("cancel-paper-run");
    if (cancel) cancel.hidden = true;
    await loadRunHistory();
}

async function cancelActivePaperRun() {
    if (!activePaperRun) return;
    const { projectId, runId } = activePaperRun;
    const cancel = wsEl("cancel-paper-run");
    if (cancel) cancel.disabled = true;
    const result = await wsJson(
        `/api/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/cancel`,
        { method: "POST", timeout: 30000 }
    );
    if (cancel) cancel.disabled = false;
    if (result.__error) return wsToastError(result, "İptal edilemedi: ");
    showToast("İptal isteği gönderildi.", "info");
}

async function loadRunHistory() {
    const area = wsEl("run-history");
    if (!area || !WS.activeProject) return;
    const result = await wsJson(`/api/projects/${WS.activeProject.id}/runs`);
    if (result.__error) return;
    const runs = result.runs || [];
    area.innerHTML = runs.length ? `
        <h4>Çalıştırma geçmişi</h4>
        ${runs.slice(0, 8).map(run => `
            <div class="run-history-item ${escapeHtml(run.status || "unknown")}">
                <span>${escapeHtml(run.status || "bilinmiyor")}</span>
                <span>${escapeHtml(run.started_at || "")}</span>
                <span title="${escapeHtml(run.run_id || "")}">${escapeHtml((run.run_id || "").slice(0, 8))}</span>
            </div>
        `).join("")}
    ` : '<p class="placeholder-text">Henüz çalıştırma geçmişi yok</p>';
}

// ─── Başlatma ─────────────────────────────────────────────────────────
function syncAgentModelSelects(force = false) {
    const defaultProvider = currentProvider();
    ["title", "abstract", "introduction", "materials_methods",
     "results_discussion", "conclusion"].forEach(key => {
        const providerSelect = wsEl(`agent-provider-${key}`);
        const select = wsEl(`agent-model-${key}`);
        if (!select) return;
        const selectedProvider = providerSelect && providerSelect.value
            ? providerSelect.value : defaultProvider;

        if (providerSelect && (force || !providerSelect.options.length)) {
            providerSelect.innerHTML = "";
            Object.keys(WS.providers || { ollama: {} }).forEach(provider => {
                const info = WS.providers[provider] || {};
                const label = info.label || provider;
                providerSelect.add(new Option(label, provider));
            });
            providerSelect.value = selectedProvider;
        }

        const models = chatModelsOnly(modelsForProvider(selectedProvider));
        const previous = select.value;
        const fimModel = wsEl("fim-model")?.value;
        const defaultModel = models.includes(fimModel) ? fimModel : models[0];
        const chosen = select.dataset.customModel === "true" && models.includes(previous)
            ? previous : defaultModel;
        fillSelect(select, models.map(model => ({ value: model, label: model })),
            "value", "label", chosen);
        if (providerSelect && !providerSelect.dataset.persistenceBound) {
            providerSelect.addEventListener("change", savePaperFormState);
            providerSelect.dataset.persistenceBound = "true";
        }
        if (!select.dataset.persistenceBound) {
            select.addEventListener("change", () => {
                select.dataset.customModel = "true";
                savePaperFormState();
            });
            select.dataset.persistenceBound = "true";
        }
    });
}

async function loadInstructionFile(file) {
    if (!file) return;
    try {
        let text;
        if (/\.(txt|md|markdown)$/i.test(file.name)) {
            text = await file.text();
        } else {
            const formData = new FormData();
            formData.append("file", file);
            const response = await fetch(`${API_BASE}/api/instructions/extract`, {
                method: "POST",
                body: formData,
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.detail || "Dosya okunamadı");
            text = data.text || "";
        }
        const notes = wsEl("additional-notes");
        if (!notes) return;
        const separator = notes.value.trim() ? "\n\n" : "";
        notes.value += `${separator}${text}`;
        notes.dispatchEvent(new Event("input", { bubbles: true }));
        showToast(`${file.name} talimatlara eklendi`, "success");
    } catch (error) {
        showToast(`Talimat dosyası okunamadı: ${error.message}`, "error");
    }
}

function agentProviderChanged(section) {
    const provider = wsEl(`agent-provider-${section}`);
    const model = wsEl(`agent-model-${section}`);
    if (!provider || !model) return;
    const models = chatModelsOnly(modelsForProvider(provider.value));
    fillSelect(model, models.map(value => ({ value, label: value })),
        "value", "label", models[0]);
    savePaperFormState();
}

document.addEventListener("DOMContentLoaded", async () => {
    initDraftPersistence();
    // Proje seçici olayları (HTML'de inline tanımlı olmadığı için burada bağlanır)
    const projectSelect = wsEl("project-select");
    if (projectSelect) projectSelect.addEventListener("change", onProjectChange);

    // Referans formatı / profil menüleri hemen doldurulur (kasa olmasa da dolu görünür)
    await loadCitationStyles();
    await loadStyleProfiles();
    await loadPersonas();

    // Sağlayıcı + model listeleri (Ollama / OpenAI / OpenRouter)
    await loadProvidersAndModels();

    const instructionFile = wsEl("instruction-file");
    if (instructionFile) {
        instructionFile.addEventListener("change", event => {
            loadInstructionFile(event.target.files?.[0]);
            event.target.value = "";
        });
    }
    const fimModel = wsEl("fim-model");
    if (fimModel && !fimModel.dataset.agentSyncBound) {
        fimModel.addEventListener("change", () => {
            syncAgentModelSelects(false);
            savePaperFormState();
        });
        fimModel.dataset.agentSyncBound = "true";
    }

    await loadProjects();
    await loadWorkspaceStatus();

    // app.js'in loadModels() çağrısı 3 sn zaman aşımıyla sonradan bitebildiği için
    // model seçicilerini sağlayıcıya göre birkaç kez tazeliyoruz.
    [1200, 4000].forEach(delay => setTimeout(() => {
        populateModelSelects();
        syncAgentModelSelects(true);
    }, delay));

    // Yükleme akışını kasa yenilemesiyle sarmala (app.js'teki fonksiyonu genişletir)
    if (typeof window.handleFiles === "function") {
        const originalHandleFiles = window.handleFiles;
        window.handleFiles = async function (files) {
            await originalHandleFiles(files);
            await loadVaultTree();
            await loadReferences();
            await loadWorkspaceStatus();
        };
    }

    // Editörde imleç değiştiğinde ekleme noktasını hatırla
    const editor = wsEl("editor");
    if (editor) {
        editor.addEventListener("keyup", () => { WS.savedRange = saveSelectionRange(); });
        editor.addEventListener("mouseup", () => { WS.savedRange = saveSelectionRange(); });
    }

    // Referans formatı değişince ipucu metnini güncelle
    const styleSelect = wsEl("citation-style");
    if (styleSelect) styleSelect.addEventListener("change", updateCitationStyleHint);
});

async function loadReferences() {
    const container = wsEl("ref-list");
    if (!container) return;

    if (!WS.activeProject) {
        container.innerHTML = '<p class="placeholder-text">Kasa seçilmedi</p>';
        return;
    }

    const style = wsEl("citation-style") ? wsEl("citation-style").value : "";
    const data = await wsJson(
        `/api/projects/${WS.activeProject.id}/references?style=${encodeURIComponent(style)}`
    );
    if (data.__error) return wsToastError(data, "Referanslar yüklenemedi: ");

    if (!data.references.length) {
        container.innerHTML = '<p class="placeholder-text">Referans yok: kaynak yükleyin veya elle ekleyin</p>';
        return;
    }

    container.innerHTML = data.references.map(ref => `
        <div class="ref-item">
            <input type="checkbox" class="ref-check" value="${escapeHtml(ref.citekey)}"
                   aria-label="${escapeHtml(ref.citekey)} seç">
            <div class="ref-citekey" title="${escapeHtml(ref.citekey)}">
                [[@${escapeHtml(ref.citekey)}]]
            </div>
            <div class="ref-title">${escapeHtml(ref.title || "(başlık yok)")}</div>
            <div class="ref-formatted">${escapeHtml(ref.formatted || "")}</div>
            <div class="ref-actions">
                <button class="mini-btn" onclick="copyText('${escapeHtml(ref.citekey)}')" title="Atıf jetonunu kopyala">[[@]]</button>
                <button class="mini-btn" onclick="verifyReference('${escapeHtml(ref.citekey)}')" title="DOI/künye doğrula">✓</button>
                <button class="mini-btn" onclick='editReference(${JSON.stringify(ref).replace(/'/g, "&apos;")})' title="Düzenle">✏️</button>
                <button class="mini-btn" onclick="deleteReference('${escapeHtml(ref.citekey)}')" title="Sil">🗑️</button>
            </div>
        </div>
    `).join("");

    const summary = wsEl("ref-summary");
    if (summary) summary.textContent = `📚 ${data.count} referans · stil: ${escapeHtml(data.style || style)}`;
}

function copyText(value) {
    const token = `[[@${value}]]`;
    navigator.clipboard?.writeText(token).then(
        () => showToast(`Kopyalandı: ${token}`, "success"),
        () => showToast("Kopyalanamadı", "error")
    );
}

async function verifyReference(citekey) {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");
    showToast("Crossref ile doğrulanıyor…", "info");
    const projectId = encodeURIComponent(WS.activeProject.id);
    const result = await wsJson(
        `/api/projects/${projectId}/references/${encodeURIComponent(citekey)}/verify`,
        { method: "POST", timeout: 30000 }
    );
    if (result.__error) return wsToastError(result, "Doğrulama yapılamadı: ");

    const differences = result.differences || [];
    const details = differences.length
        ? differences.map(d => `- ${d.field}: yerel “${d.local}” → Crossref “${d.crossref}”`).join("\n")
        : "Kayıttaki dolu bibliyografik alanlar Crossref DOI kaydıyla uyuşuyor.";
    const remote = result.reference || {};
    const proposed = differences.length
        ? `\n\nCrossref kaydı: ${remote.title || "(başlık yok)"}${remote.doi ? `\nDOI: ${remote.doi}` : ""}`
        : "";
    showOutput(
        `[[@${citekey}]] için Crossref doğrulaması: ${result.status}\n\n${details}${proposed}\n\n` +
        "Bu işlem yerel referansı değiştirmedi. Her düzeltmeyi referans düzenleme formunda kullanıcı onayıyla uygulayın.",
        "Bibliyografik Doğrulama"
    );
    showToast(differences.length ? "Künye uyuşmazlığı bulundu" : "Künye doğrulandı", differences.length ? "warning" : "success");
}

async function verifySelectedReferences() {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");
    const citekeys = Array.from(document.querySelectorAll(".ref-check:checked"))
        .map(input => input.value);
    if (!citekeys.length) return showToast("Doğrulanacak referansları seçin", "info");
    showToast("Seçilen kaynaklar Crossref ile doğrulanıyor…", "info");
    const projectId = encodeURIComponent(WS.activeProject.id);
    const verification = await wsJson(
        `/api/projects/${projectId}/references/verify-batch`,
        { method: "POST", body: { citekeys }, timeout: 60000 }
    );
    if (verification.__error) return wsToastError(verification, "Doğrulama yapılamadı: ");

    const results = verification.results || [];
    const mismatches = results.filter(item => item.status === "mismatch");
    const lines = results.map(item => {
        if (item.status === "mismatch") {
            const changes = (item.differences || []).map(change =>
                `${change.field}: “${change.local}” → “${change.crossref}”`
            ).join("; ");
            return `- [[@${item.citekey}]]: uyuşmazlık — ${changes}`;
        }
        if (item.status === "verified") return `- [[@${item.citekey}]]: uyuşuyor`;
        return `- [[@${item.citekey}]]: ${item.error || "doğrulanamadı"}`;
    });
    showOutput(
        `Seçili kaynakların Crossref doğrulaması\n\n${lines.join("\n")}\n\n` +
        "Hiçbir kayıt bu aşamada değiştirilmedi.",
        "Toplu Bibliyografik Doğrulama"
    );
    if (!mismatches.length) return showToast("Seçilen kaynaklarda uygulanacak fark yok", "success");

    const preview = mismatches.slice(0, 4).map(item =>
        `${item.citekey}: ${(item.differences || []).map(change => change.field).join(", ")}`
    ).join("\n");
    if (!window.confirm(
        `${mismatches.length} kayıtta aşağıdaki Crossref alanları güncellensin mi?\n\n${preview}\n\nBu işlem seçili alanları kasaya yazar.`
    )) return showToast("Crossref önerileri uygulanmadı", "info");

    const applied = await wsJson(
        `/api/projects/${projectId}/references/apply-crossref`,
        {
            method: "POST",
            body: {
                confirm: true,
                updates: mismatches.map(item => ({
                    citekey: item.citekey,
                    reference: item.reference,
                    fields: (item.differences || []).map(change => change.field),
                })),
            },
        }
    );
    if (applied.__error) return wsToastError(applied, "Crossref değişiklikleri uygulanamadı: ");
    await loadReferences();
    showToast(`${(applied.updated || []).length} referans güncellendi`, "success");
}

async function searchBibliography() {
    const queryInput = wsEl("ref-search-query");
    const query = (queryInput?.value || wsEl("ref-doi")?.value || wsEl("ref-title")?.value || "").trim();
    if (query.length < 3) return showToast("Arama için en az 3 karakter girin", "error");
    const resultsArea = wsEl("ref-search-results");
    if (resultsArea) resultsArea.textContent = "Crossref aranıyor…";
    const result = await wsJson(`/api/bibliography/search?query=${encodeURIComponent(query)}&limit=8`, {
        timeout: 30000,
    });
    if (result.__error) {
        if (resultsArea) resultsArea.textContent = "Arama yapılamadı.";
        return wsToastError(result, "Arama yapılamadı: ");
    }
    WS.bibliographySearchResults = result.results || [];
    if (!resultsArea) return;
    if (!WS.bibliographySearchResults.length) {
        resultsArea.textContent = "Eşleşen kayıt bulunamadı.";
        return;
    }
    resultsArea.innerHTML = WS.bibliographySearchResults.map((ref, index) => `
        <button type="button" class="search-result" onclick="applyBibliographySearchResult(${index})">
            <strong>${escapeHtml(ref.title || "Başlık yok")}</strong>
            <span>${escapeHtml([ref.authors?.[0], ref.year, ref.journal].filter(Boolean).join(" · "))}</span>
        </button>
    `).join("");
}

function applyBibliographySearchResult(index) {
    const ref = (WS.bibliographySearchResults || [])[index];
    if (!ref) return;
    wsEl("ref-authors").value = (ref.authors || []).join("; ");
    wsEl("ref-year").value = ref.year || "";
    wsEl("ref-title").value = ref.title || "";
    wsEl("ref-journal").value = ref.journal || "";
    wsEl("ref-volume").value = ref.volume || "";
    wsEl("ref-issue").value = ref.issue || "";
    wsEl("ref-pages").value = ref.pages || "";
    wsEl("ref-doi").value = ref.doi || "";
    const resultsArea = wsEl("ref-search-results");
    if (resultsArea) resultsArea.textContent = "Crossref kaydı forma aktarıldı; kasaya eklemek için Kaydet'i seçin.";
    showToast("Künye forma aktarıldı; kaydetme onayınızı bekliyor", "info");
}

function openReferenceModal(ref) {
    const r = ref || {};
    wsEl("ref-citekey").value = r.citekey || "";
    wsEl("ref-authors").value = Array.isArray(r.authors)
        ? r.authors.map(a => typeof a === "object"
            ? `${a.family || ""}, ${a.given || ""}`.replace(/, $/, "") : a).join("; ")
        : (r.authors || "");
    wsEl("ref-year").value = r.year || "";
    wsEl("ref-title").value = r.title || "";
    wsEl("ref-journal").value = r.journal || "";
    wsEl("ref-volume").value = r.volume || "";
    wsEl("ref-issue").value = r.issue || "";
    wsEl("ref-pages").value = r.pages || "";
    wsEl("ref-doi").value = r.doi || "";
    wsEl("ref-search-query").value = "";
    wsEl("ref-search-results").textContent = "";
    openModalById("reference-modal");
}

function editReference(ref) {
    openReferenceModal(ref);
}

async function saveReference() {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");

    const title = wsEl("ref-title").value.trim();
    if (!title) return showToast("Başlık gerekli", "error");

    const payload = {
        authors: wsEl("ref-authors").value.split(";").map(s => s.trim()).filter(Boolean),
        year: wsEl("ref-year").value.trim(),
        title,
        journal: wsEl("ref-journal").value.trim(),
        volume: wsEl("ref-volume").value.trim(),
        issue: wsEl("ref-issue").value.trim(),
        pages: wsEl("ref-pages").value.trim(),
        doi: wsEl("ref-doi").value.trim(),
    };

    const citekey = wsEl("ref-citekey").value;
    const result = citekey
        ? await wsJson(`/api/projects/${WS.activeProject.id}/references/${citekey}`,
            { method: "PATCH", body: payload })
        : await wsJson(`/api/projects/${WS.activeProject.id}/references`,
            { method: "POST", body: payload });

    if (result.__error) return wsToastError(result, "Kaydedilemedi: ");

    closeModalById("reference-modal");
    showToast(citekey ? "Referans güncellendi" : "Referans eklendi", "success");
    await loadReferences();
}

async function deleteReference(citekey) {
    if (!WS.activeProject) return;
    if (!confirm(`${citekey} referansı silinsin mi?`)) return;

    const result = await wsJson(
        `/api/projects/${WS.activeProject.id}/references/${citekey}`, { method: "DELETE" }
    );
    if (result.__error) return wsToastError(result, "Silinemedi: ");

    showToast("Referans silindi", "info");
    await loadReferences();
}

async function deleteSelectedReferences() {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");
    const citekeys = Array.from(document.querySelectorAll(".ref-check:checked"))
        .map(input => input.value);
    if (!citekeys.length) return showToast("Silinecek referans seçin", "info");
    if (!confirm(`${citekeys.length} referans, kaynak notu ve vektörleriyle silinsin mi?`)) return;

    const result = await wsJson(`/api/projects/${WS.activeProject.id}/references/delete-many`, {
        method: "POST", body: { citekeys },
    });
    if (result.__error) return wsToastError(result, "Referanslar silinemedi: ");
    showToast(`${result.references_removed} referans silindi`, "info");
    await Promise.all([loadReferences(), loadVaultTree(), loadWorkspaceStatus()]);
}

function openImportModal() {
    openModalById("import-modal");
}

async function importReferences() {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");

    const content = wsEl("import-content").value.trim();
    if (!content) return showToast("İçerik boş", "error");

    const result = await wsJson(`/api/projects/${WS.activeProject.id}/references/import`, {
        method: "POST",
        body: { content, format: wsEl("import-format").value },
    });
    if (result.__error) return wsToastError(result, "İçe aktarılamadı: ");

    closeModalById("import-modal");
    wsEl("import-content").value = "";
    showToast(`${result.created} yeni, ${result.skipped} mükerrer kayıt`, "success");
    await loadReferences();
}

async function copyBibliography() {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");

    const style = wsEl("citation-style") ? wsEl("citation-style").value : "";
    const data = await wsJson(
        `/api/projects/${WS.activeProject.id}/bibliography?style=${encodeURIComponent(style)}`
    );
    if (data.__error) return wsToastError(data, "Kaynakça üretilemedi: ");

    if (!data.text) return showToast("Kaynakça boş", "info");

    navigator.clipboard?.writeText(data.text).then(
        () => showToast(`Kaynakça kopyalandı (${data.style_label})`, "success"),
        () => showToast("Kopyalanamadı", "error")
    );
}

async function generateLiteratureMatrix() {
    if (!WS.activeProject) return showToast("Önce bir kasa seçin", "error");
    const query = wsEl("research-topic")?.value.trim() || WS.activeProject.topic || "";
    const result = await wsJson(
        `/api/projects/${encodeURIComponent(WS.activeProject.id)}/literature-matrix?query=${encodeURIComponent(query)}`,
        { timeout: 60000 }
    );
    if (result.__error) return wsToastError(result, "Literatür matrisi oluşturulamadı: ");
    showOutput(result.markdown, "Kaynaklı Literatür Matrisi");
    showToast(`${result.count} kaynak matrise eklendi.`, "success");
}
