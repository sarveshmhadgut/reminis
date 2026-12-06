(() => {
  "use strict";

  const MODEL_MODES_STORAGE_KEY = "reminis_model_modes_v2";
  const MODEL_NODES = ["generation", "title", "summary", "memory"];
  const MODEL_NODE_LABELS = {
    generation: "Generation",
    title: "Title",
    summary: "Summary",
    memory: "Memory",
  };
  const MODEL_MODES = {
    online: {
      mode: "online",
      badge: "Gemini",
      name: "Gemini 4 Hydrogen",
    },
    local: {
      mode: "local",
      badge: "Ollama",
      name: "Qwen 2.5 3B",
    },
  };

  const state = {
    currentThreadId: null,
    conversations: [],
    activeDocuments: [],
    isStreaming: false,
    isUploading: false,
    awaitingApproval: false,
    requiredTools: [],
    modelModes: {
      generation: "online",
      title: "online",
      summary: "online",
      memory: "online",
    },
    activeAbortController: null,
  };

  const els = {
    sidebar: document.getElementById("sidebar"),
    sidebarBackdrop: document.getElementById("sidebar-backdrop"),
    sidebarToggle: document.getElementById("sidebar-toggle"),
    newChatBtn: document.getElementById("new-chat-btn"),
    conversationsList: document.getElementById("conversations-list"),
    conversationsEmpty: document.getElementById("conversations-empty"),
    documentsEmpty: document.getElementById("documents-empty"),
    activeDocument: document.getElementById("active-document"),
    chatTitle: document.getElementById("chat-title"),
    messagesList: document.getElementById("messages-list"),
    emptyState: document.getElementById("empty-state"),
    toolStatus: document.getElementById("tool-status"),
    toolStatusText: document.getElementById("tool-status-text"),
    approvalBanner: document.getElementById("approval-banner"),
    approvalToolsText: document.getElementById("approval-tools-text"),
    approveBtn: document.getElementById("approve-btn"),
    rejectBtn: document.getElementById("reject-btn"),
    statusBanner: document.getElementById("status-banner"),
    statusBannerText: document.getElementById("status-banner-text"),
    statusProgress: document.getElementById("status-progress"),
    statusSpinner: document.getElementById("status-spinner"),
    statusClock: document.getElementById("status-clock"),
    statusTimer: document.getElementById("status-timer"),
    chatForm: document.getElementById("chat-form"),
    fileInput: document.getElementById("file-input"),
    attachBtn: document.getElementById("attach-btn"),
    chatInput: document.getElementById("chat-input"),
    modelToggleBtn: document.getElementById("model-toggle-btn"),
    modelToggleName: document.getElementById("model-toggle-name"),
    modelMenu: document.getElementById("model-menu"),
    sendBtn: document.getElementById("send-btn"),
    cancelBtn: document.getElementById("cancel-btn"),
  };

  const appShell = document.querySelector(".app-shell");
  const mobileMediaQuery = window.matchMedia("(max-width: 768px)");

  let wakeHalftoneCanvas = () => {};

  function setStreamingVisualState(isStreaming) {
    document.body.classList.toggle("is-streaming", isStreaming);
    if (isStreaming) {
      wakeHalftoneCanvas();
    }
  }

  function syncSidebarExpanded(isExpanded) {
    const expanded = String(isExpanded);
    const label = isExpanded ? "Collapse sidebar" : "Open sidebar";
    if (!els.sidebarToggle) return;
    els.sidebarToggle.setAttribute("aria-expanded", expanded);
    els.sidebarToggle.setAttribute("aria-label", label);
    els.sidebarToggle.setAttribute("title", label);
  }

  function setSidebarOpen(isOpen) {
    if (!mobileMediaQuery.matches) return;
    els.sidebar.classList.toggle("open", isOpen);
    els.sidebarBackdrop.hidden = !isOpen;
    syncSidebarExpanded(isOpen);
  }

  function toggleSidebar() {
    if (mobileMediaQuery.matches) {
      const isOpen = !els.sidebar.classList.contains("open");
      setSidebarOpen(isOpen);
      return;
    }
    if (!appShell) return;
    const isCollapsed = appShell.classList.toggle("sidebar-collapsed");
    els.sidebarBackdrop.hidden = true;
    syncSidebarExpanded(!isCollapsed);
  }

  let statusHideTimer = null;
  let statusInterval = null;
  let statusStartTime = 0;
  let toolStatusActive = false;

  function showStatus(message, isError = false, options = {}) {
    const { loading = false } = options;
    clearTimeout(statusHideTimer);
    clearInterval(statusInterval);

    if (!message) {
      statusStartTime = 0;
      els.statusBanner.hidden = true;
      els.statusBannerText.textContent = "";
      els.statusBanner.classList.remove("status-banner--error", "status-banner--success");
      if (els.statusProgress) els.statusProgress.hidden = true;
      if (els.statusSpinner) els.statusSpinner.hidden = true;
      if (els.statusClock) els.statusClock.hidden = true;
      return;
    }

    els.statusBannerText.textContent = message;
    els.statusBanner.classList.toggle("status-banner--error", isError);
    els.statusBanner.classList.toggle("status-banner--success", !loading && !isError);
    els.statusBanner.hidden = false;

    if (loading) {
      statusStartTime = performance.now();
      if (els.statusProgress) els.statusProgress.hidden = false;
      if (els.statusSpinner) els.statusSpinner.hidden = false;
      if (els.statusClock) els.statusClock.hidden = false;
      if (els.statusTimer) els.statusTimer.textContent = "0.0s";
      statusInterval = setInterval(() => {
        if (els.statusTimer && statusStartTime > 0) {
          const elapsed = ((performance.now() - statusStartTime) / 1000).toFixed(1);
          els.statusTimer.textContent = `${elapsed}s`;
        }
      }, 100);
      return;
    }

    if (els.statusProgress) els.statusProgress.hidden = true;
    if (els.statusSpinner) els.statusSpinner.hidden = true;
    if (statusStartTime > 0 && els.statusClock && els.statusTimer) {
      const elapsed = ((performance.now() - statusStartTime) / 1000).toFixed(1);
      els.statusTimer.textContent = `${elapsed}s`;
      els.statusClock.hidden = false;
    } else if (els.statusClock) {
      els.statusClock.hidden = true;
    }
    statusStartTime = 0;

    const autoHideMs = options.autoHideMs ?? (isError ? 5000 : 3000);
    if (autoHideMs > 0) {
      statusHideTimer = setTimeout(() => {
        showStatus("");
      }, autoHideMs);
    }
  }

  function setToolStatus(toolName) {
    if (els.toolStatus) els.toolStatus.hidden = true;
    if (els.toolStatusText) els.toolStatusText.textContent = "";
    if (!toolName) {
      if (toolStatusActive) {
        toolStatusActive = false;
        showStatus("");
      }
      return;
    }
    toolStatusActive = true;
    showStatus(`Using ${toolName}...`, false, { loading: true });
  }

  function setApprovalBanner(requiredTools) {
    if (!requiredTools || requiredTools.length === 0) {
      state.awaitingApproval = false;
      state.requiredTools = [];
      els.approvalBanner.hidden = true;
      els.approvalToolsText.textContent = "";
      updateInputState();
      return;
    }
    state.awaitingApproval = true;
    state.requiredTools = [...requiredTools];
    els.approvalToolsText.textContent = `Pending tools: ${requiredTools.join(", ")}`;
    els.approveBtn.disabled = false;
    els.rejectBtn.disabled = false;
    els.approvalBanner.hidden = false;
    updateInputState();
  }

  function normalizeModelMode(mode) {
    return mode === "local" ? "local" : "online";
  }

  function loadModelModes() {
    const defaults = {
      generation: "online",
      title: "online",
      summary: "online",
      memory: "online",
    };
    try {
      const saved = window.localStorage.getItem(MODEL_MODES_STORAGE_KEY);
      if (saved) {
        const parsed = JSON.parse(saved);
        if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
          const normalized = {};
          for (const node of MODEL_NODES) {
            normalized[node] = normalizeModelMode(parsed[node]);
          }
          return normalized;
        }
      }
      return defaults;
    } catch {
      return defaults;
    }
  }

  function setModelModes(nextModes, options = {}) {
    const { persist = true } = options;
    const normalized = {};
    for (const node of MODEL_NODES) {
      normalized[node] = normalizeModelMode(nextModes?.[node]);
    }
    state.modelModes = normalized;

    if (persist) {
      try {
        window.localStorage.setItem(MODEL_MODES_STORAGE_KEY, JSON.stringify(normalized));
      } catch {
        // Ignore storage errors (e.g. private browsing / quota)
      }
    }

    const values = MODEL_NODES.map((node) => normalized[node]);
    const allOnline = values.every((v) => v === "online");
    const allLocal = values.every((v) => v === "local");
    const overallMode = allOnline ? "online" : allLocal ? "local" : "mixed";
    const displayText = allOnline ? "Gemini" : allLocal ? "Ollama" : "Mixed";
    const details = MODEL_NODES
      .map((node) => `${MODEL_NODE_LABELS[node]} ${MODEL_MODES[normalized[node]].badge}`)
      .join(", ");
    const labelText = `Choose models: ${displayText} (${details})`;

    if (els.modelToggleBtn) {
      els.modelToggleBtn.dataset.mode = overallMode;
      els.modelToggleBtn.dataset.genMode = normalized.generation;
      els.modelToggleBtn.setAttribute("aria-label", labelText);
      els.modelToggleBtn.title = labelText;
    }
    if (els.modelToggleName) {
      els.modelToggleName.textContent = displayText;
    }
    if (els.modelMenu) {
      for (const option of els.modelMenu.querySelectorAll(".model-option[data-node]")) {
        const node = option.dataset.node;
        const mode = option.dataset.mode;
        if (node && Object.hasOwn(normalized, node)) {
          option.setAttribute("aria-checked", String(normalized[node] === mode));
        }
      }
      for (const allBtn of els.modelMenu.querySelectorAll(".model-option[data-all-mode]")) {
        const allMode = allBtn.dataset.allMode;
        const isChecked = (allMode === "online" && allOnline) || (allMode === "local" && allLocal);
        allBtn.setAttribute("aria-checked", String(isChecked));
      }
    }
  }

  function setNodeModelMode(node, mode, options = {}) {
    if (!MODEL_NODES.includes(node)) return;
    setModelModes(
      {
        ...state.modelModes,
        [node]: normalizeModelMode(mode),
      },
      options
    );
  }

  function updateInputState() {
    const disabled = state.isStreaming || state.awaitingApproval;
    els.chatInput.disabled = disabled;
    els.sendBtn.disabled = disabled || els.chatInput.value.trim().length === 0;
    els.sendBtn.hidden = state.isStreaming;
    if (els.cancelBtn) {
      els.cancelBtn.hidden = !state.isStreaming;
      els.cancelBtn.disabled = !state.isStreaming;
    }
    els.attachBtn.disabled = state.isStreaming;
    if (els.modelToggleBtn) {
      els.modelToggleBtn.disabled = state.isStreaming;
    }
  }

  function scrollToBottom() {
    els.messagesList.scrollTop = els.messagesList.scrollHeight;
  }

  function setChatTitle(title) {
    if (!els.chatTitle) return;
    els.chatTitle.textContent = title || "";
  }

  function createGlyphSvg() {
    const svgNS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(svgNS, "svg");
    svg.setAttribute("class", "glyph-icon");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("viewBox", "0 0 16 16");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "1.5");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    return { svg, svgNS };
  }

  function createTrashIconSvg() {
    const { svg, svgNS } = createGlyphSvg();
    const paths = [
      "M3 4.5h10",
      "M6 4.5V3a1 1 0 0 1 1-1h2a1 1 0 0 1 1 1v1.5",
      "M4.5 4.5l.65 8a1.25 1.25 0 0 0 1.25 1.15h3.2a1.25 1.25 0 0 0 1.25-1.15l.65-8",
    ];
    for (const d of paths) {
      const path = document.createElementNS(svgNS, "path");
      path.setAttribute("d", d);
      svg.appendChild(path);
    }
    return svg;
  }

  function createCopyIconSvg() {
    const { svg, svgNS } = createGlyphSvg();
    const rect = document.createElementNS(svgNS, "rect");
    rect.setAttribute("x", "5.5");
    rect.setAttribute("y", "5.5");
    rect.setAttribute("width", "8");
    rect.setAttribute("height", "8");
    rect.setAttribute("rx", "1.75");
    svg.appendChild(rect);

    const path = document.createElementNS(svgNS, "path");
    path.setAttribute("d", "M3.5 10.5H3a1.5 1.5 0 0 1-1.5-1.5V3A1.5 1.5 0 0 1 3 1.5h6A1.5 1.5 0 0 1 10.5 3v.5");
    svg.appendChild(path);
    return svg;
  }

  function createCheckIconSvg() {
    const { svg, svgNS } = createGlyphSvg();
    const path = document.createElementNS(svgNS, "path");
    path.setAttribute("d", "M3.5 8.5l3 3 6-6.5");
    svg.appendChild(path);
    return svg;
  }

  async function deleteDocument(filename) {
    if (!state.currentThreadId || state.isStreaming || !filename) return;
    try {
      const res = await fetch(
        `/api/conversations/${encodeURIComponent(state.currentThreadId)}/documents?filename=${encodeURIComponent(filename)}`,
        { method: "DELETE", credentials: "same-origin" }
      );
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `Failed to delete document (${res.status})`);
      }
      setActiveDocuments(state.activeDocuments.filter((doc) => doc !== filename));
      showStatus(`Deleted ${filename}.`);
    } catch (err) {
      showStatus(err.message || "Failed to delete document.", true);
    }
  }

  function setActiveDocuments(filenames) {
    const uniqueDocs = [];
    const seen = new Set();
    for (const name of Array.isArray(filenames) ? filenames : []) {
      const trimmed = String(name || "").trim();
      if (trimmed && !seen.has(trimmed)) {
        seen.add(trimmed);
        uniqueDocs.push(trimmed);
      }
    }
    state.activeDocuments = uniqueDocs;
    els.activeDocument.replaceChildren();
    if (els.documentsEmpty) {
      els.documentsEmpty.hidden = uniqueDocs.length > 0;
    }
    if (uniqueDocs.length === 0) {
      els.activeDocument.hidden = true;
      return;
    }
    els.activeDocument.hidden = false;
    for (const filename of uniqueDocs) {
      const badge = document.createElement("div");
      badge.className = "doc-badge";

      const halftone = document.createElement("span");
      halftone.className = "btn-halftone";
      halftone.setAttribute("aria-hidden", "true");

      const ripple = document.createElement("span");
      ripple.className = "btn-ripple";
      ripple.setAttribute("aria-hidden", "true");

      const nameSpan = document.createElement("span");
      nameSpan.className = "doc-name";
      nameSpan.textContent = filename;
      nameSpan.title = filename;

      const actions = document.createElement("div");
      actions.className = "doc-badge-actions";

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "doc-del-btn";
      delBtn.setAttribute("aria-label", `Delete ${filename}`);
      delBtn.title = `Delete ${filename}`;
      delBtn.appendChild(createTrashIconSvg());
      delBtn.addEventListener("click", () => deleteDocument(filename));

      actions.appendChild(delBtn);
      badge.appendChild(halftone);
      badge.appendChild(ripple);
      badge.appendChild(nameSpan);
      badge.appendChild(actions);
      attachHalftoneHandlers(badge);
      els.activeDocument.appendChild(badge);
    }
  }

  // Safe inline markdown renderer using DOM nodes (no innerHTML)
  function appendInlineFormatted(parent, text) {
    const pattern = /(`[^`]+`|\*\*[^*]+\*\*|\[[^\]]+\]\(https?:\/\/[^)\s]+\))/g;
    let lastIndex = 0;
    let match;

    while ((match = pattern.exec(text)) !== null) {
      if (match.index > lastIndex) {
        parent.appendChild(document.createTextNode(text.slice(lastIndex, match.index)));
      }
      const token = match[0];
      if (token.startsWith("`") && token.endsWith("`")) {
        const code = document.createElement("code");
        code.textContent = token.slice(1, -1);
        parent.appendChild(code);
      } else if (token.startsWith("**") && token.endsWith("**")) {
        const strong = document.createElement("strong");
        strong.textContent = token.slice(2, -2);
        parent.appendChild(strong);
      } else if (token.startsWith("[")) {
        const linkMatch = /^\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)$/.exec(token);
        if (linkMatch) {
          const a = document.createElement("a");
          a.href = linkMatch[2];
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          a.textContent = linkMatch[1];
          parent.appendChild(a);
        } else {
          parent.appendChild(document.createTextNode(token));
        }
      }
      lastIndex = pattern.lastIndex;
    }

    if (lastIndex < text.length) {
      parent.appendChild(document.createTextNode(text.slice(lastIndex)));
    }
  }

  function highlightCodeTokens(codeEl, text) {
    const tokenPattern =
      /(\/\/[^\n]*|#[^\n]*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|\b(?:def|class|return|import|from|as|async|await|const|let|var|function|if|else|elif|for|while|in|try|except|finally|raise|throw|new|export|default|true|false|null|undefined|None|True|False)\b|\b\d+(?:\.\d+)?\b|#[0-9a-fA-F]{3,8}\b)/g;
    let lastIndex = 0;
    let match;
    while ((match = tokenPattern.exec(text)) !== null) {
      if (match.index > lastIndex) {
        codeEl.appendChild(document.createTextNode(text.slice(lastIndex, match.index)));
      }
      const token = match[0];
      const span = document.createElement("span");
      if (token.startsWith("//") || (token.startsWith("#") && !/^#[0-9a-fA-F]{3,8}$/.test(token))) {
        span.className = "tok-cmt";
      } else if (token.startsWith('"') || token.startsWith("'") || token.startsWith("`")) {
        span.className = "tok-str";
      } else if (/^\d/.test(token)) {
        span.className = "tok-num";
      } else if (/^#[0-9a-fA-F]{3,8}$/.test(token)) {
        span.className = "tok-str";
      } else {
        span.className = "tok-kw";
      }
      span.textContent = token;
      codeEl.appendChild(span);
      lastIndex = tokenPattern.lastIndex;
    }
    if (lastIndex < text.length) {
      codeEl.appendChild(document.createTextNode(text.slice(lastIndex)));
    }
  }

  function createCodeBlock(lang, codeText) {
    const wrapper = document.createElement("div");
    wrapper.className = "code-block";

    const header = document.createElement("div");
    header.className = "code-block-header";

    const langLabel = document.createElement("span");
    langLabel.className = "code-lang";
    langLabel.textContent = lang || "code";

    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "code-copy-btn";
    copyBtn.setAttribute("aria-label", "Copy code");
    copyBtn.title = "Copy code";
    copyBtn.appendChild(createCopyIconSvg());

    let timer = null;
    copyBtn.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(codeText);
        copyBtn.classList.add("is-copied");
        copyBtn.replaceChildren(createCheckIconSvg());
        if (timer) clearTimeout(timer);
        timer = setTimeout(() => {
          copyBtn.classList.remove("is-copied");
          copyBtn.replaceChildren(createCopyIconSvg());
        }, 1400);
      } catch {
        showStatus("Could not copy code to clipboard.", true);
      }
    });

    header.appendChild(langLabel);
    header.appendChild(copyBtn);

    const pre = document.createElement("pre");
    const code = document.createElement("code");
    highlightCodeTokens(code, codeText);
    pre.appendChild(code);

    wrapper.appendChild(header);
    wrapper.appendChild(pre);
    return wrapper;
  }

  function renderMarkdownBlocks(container, text) {
    const blocks = text.trim().split(/\n{2,}/);
    for (const block of blocks) {
      if (!block.trim()) continue;
      const lines = block.split("\n");

      // Markdown table: | h1 | h2 | \n | --- | --- |
      if (
        lines.length >= 2 &&
        lines[0].trim().startsWith("|") &&
        /^\s*\|[\s:-]+\|/.test(lines[1])
      ) {
        const parseRow = (row) =>
          row.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
        const table = document.createElement("table");
        table.className = "md-table";
        const thead = document.createElement("thead");
        const headRow = document.createElement("tr");
        for (const cell of parseRow(lines[0])) {
          const th = document.createElement("th");
          appendInlineFormatted(th, cell);
          headRow.appendChild(th);
        }
        thead.appendChild(headRow);
        table.appendChild(thead);

        const tbody = document.createElement("tbody");
        for (let i = 2; i < lines.length; i++) {
          if (!lines[i].trim().startsWith("|")) continue;
          const tr = document.createElement("tr");
          for (const cell of parseRow(lines[i])) {
            const td = document.createElement("td");
            appendInlineFormatted(td, cell);
            tr.appendChild(td);
          }
          tbody.appendChild(tr);
        }
        table.appendChild(tbody);
        const tableWrap = document.createElement("div");
        tableWrap.className = "table-scroll";
        tableWrap.appendChild(table);
        container.appendChild(tableWrap);
        continue;
      }

      // Single-line or multi-line blocks
      if (lines.every((l) => /^\s*>\s?/.test(l))) {
        const bq = document.createElement("blockquote");
        lines.forEach((l, idx) => {
          if (idx > 0) bq.appendChild(document.createElement("br"));
          appendInlineFormatted(bq, l.replace(/^\s*>\s?/, ""));
        });
        container.appendChild(bq);
        continue;
      }

      if (lines.every((l) => /^\s*[-*]\s+/.test(l))) {
        const ul = document.createElement("ul");
        for (const line of lines) {
          const li = document.createElement("li");
          appendInlineFormatted(li, line.replace(/^\s*[-*]\s+/, ""));
          ul.appendChild(li);
        }
        container.appendChild(ul);
        continue;
      }

      if (lines.every((l) => /^\s*\d+\.\s+/.test(l))) {
        const ol = document.createElement("ol");
        for (const line of lines) {
          const li = document.createElement("li");
          appendInlineFormatted(li, line.replace(/^\s*\d+\.\s+/, ""));
          ol.appendChild(li);
        }
        container.appendChild(ol);
        continue;
      }

      // Split out headings mixed into a block
      let paraLines = [];
      const flushPara = () => {
        if (paraLines.length === 0) return;
        const p = document.createElement("p");
        paraLines.forEach((l, idx) => {
          if (idx > 0) p.appendChild(document.createElement("br"));
          appendInlineFormatted(p, l);
        });
        container.appendChild(p);
        paraLines = [];
      };

      for (const line of lines) {
        const hMatch = line.match(/^\s*(#{1,3})\s+(.+)$/);
        if (hMatch) {
          flushPara();
          const level = hMatch[1].length;
          const h = document.createElement(`h${level}`);
          h.className = "md-heading";
          appendInlineFormatted(h, hMatch[2].trim());
          container.appendChild(h);
        } else {
          paraLines.push(line);
        }
      }
      flushPara();
    }
  }

  function renderAssistantContent(container, text) {
    container.replaceChildren();
    if (!text) return;

    const parts = text.split(/(```[\s\S]*?```)/g);
    for (const part of parts) {
      if (!part) continue;
      if (part.startsWith("```") && part.endsWith("```") && part.length >= 6) {
        const raw = part.slice(3, -3);
        const nlIdx = raw.indexOf("\n");
        const lang = nlIdx !== -1 ? raw.slice(0, nlIdx).trim() : "";
        const codeText = nlIdx !== -1 ? raw.slice(nlIdx + 1) : raw;
        container.appendChild(createCodeBlock(lang, codeText));
        continue;
      }
      renderMarkdownBlocks(container, part);
    }
  }

  function appendMessageElement(role, content) {
    els.emptyState.hidden = true;

    const row = document.createElement("div");
    row.className = `message-row ${role === "user" ? "user" : "assistant"}`;

    const bubble = document.createElement("div");
    bubble.className = "message-bubble";

    if (role === "user") {
      bubble.textContent = content;
    } else {
      renderAssistantContent(bubble, content);
    }

    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "btn-secondary msg-copy-btn";
    copyBtn.setAttribute("aria-label", "Copy message");
    copyBtn.title = "Copy message";

    const halftone = document.createElement("span");
    halftone.className = "btn-halftone";
    halftone.setAttribute("aria-hidden", "true");

    const ripple = document.createElement("span");
    ripple.className = "btn-ripple";
    ripple.setAttribute("aria-hidden", "true");

    const label = document.createElement("span");
    label.className = "btn-label";
    label.appendChild(createCopyIconSvg());

    copyBtn.appendChild(halftone);
    copyBtn.appendChild(ripple);
    copyBtn.appendChild(label);
    attachHalftoneHandlers(copyBtn);

    let copyResetTimer = null;
    copyBtn.addEventListener("click", async () => {
      const text = (bubble.innerText || bubble.textContent || "").trim();
      if (!text) return;
      try {
        await navigator.clipboard.writeText(text);
        copyBtn.classList.add("is-copied");
        copyBtn.setAttribute("aria-label", "Copied");
        copyBtn.title = "Copied";
        label.replaceChildren(createCheckIconSvg());
        if (copyResetTimer) clearTimeout(copyResetTimer);
        copyResetTimer = setTimeout(() => {
          copyBtn.classList.remove("is-copied");
          copyBtn.setAttribute("aria-label", "Copy message");
          copyBtn.title = "Copy message";
          label.replaceChildren(createCopyIconSvg());
        }, 1500);
      } catch {
        showStatus("Could not copy message to clipboard.", true);
      }
    });

    const group = document.createElement("div");
    group.className = "message-group";
    group.appendChild(copyBtn);
    group.appendChild(bubble);

    row.appendChild(group);
    els.messagesList.appendChild(row);
    scrollToBottom();
    return bubble;
  }

  function renderMessages(messages) {
    els.messagesList.replaceChildren(els.emptyState);
    if (!messages || messages.length === 0) {
      els.emptyState.hidden = false;
      return;
    }
    els.emptyState.hidden = true;
    for (const msg of messages) {
      appendMessageElement(msg.role, msg.content || "");
    }
  }

  async function deleteConversation(threadId) {
    if (state.isStreaming) return;
    try {
      const res = await fetch(
        `/api/conversations/${encodeURIComponent(threadId)}`,
        { method: "DELETE", credentials: "same-origin" }
      );
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `Failed to delete conversation (${res.status})`);
      }

      state.conversations = state.conversations.filter((c) => c.thread_id !== threadId);
      renderConversations();

      if (threadId === state.currentThreadId) {
        state.currentThreadId = null;
        if (state.conversations.length > 0) {
          await loadConversation(state.conversations[0].thread_id);
        } else {
          await createConversation();
        }
      }
      showStatus("Conversation deleted.");
    } catch (err) {
      showStatus(err.message || "Failed to delete conversation.", true);
    }
  }

  function renderConversations() {
    els.conversationsList.replaceChildren();
    const visible = state.conversations.filter((c) => c.title && c.title.trim().length > 0);
    els.conversationsEmpty.hidden = visible.length > 0;

    for (const conv of visible) {
      const li = document.createElement("li");
      li.className = "conversation-item";

      const halftone = document.createElement("span");
      halftone.className = "btn-halftone";
      halftone.setAttribute("aria-hidden", "true");

      const ripple = document.createElement("span");
      ripple.className = "btn-ripple";
      ripple.setAttribute("aria-hidden", "true");

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "conversation-btn";
      if (conv.thread_id === state.currentThreadId) {
        btn.classList.add("active");
        btn.setAttribute("aria-current", "true");
      }

      const label = document.createElement("span");
      label.className = "conversation-btn-label";
      label.textContent = conv.title;
      btn.appendChild(label);

      btn.addEventListener("click", () => {
        loadConversation(conv.thread_id);
        setSidebarOpen(false);
      });

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "conv-del-btn";
      delBtn.setAttribute("aria-label", "Delete conversation");
      delBtn.title = "Delete conversation";
      delBtn.appendChild(createTrashIconSvg());
      delBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        deleteConversation(conv.thread_id);
      });

      li.appendChild(halftone);
      li.appendChild(ripple);
      li.appendChild(btn);
      li.appendChild(delBtn);
      attachHalftoneHandlers(li);
      els.conversationsList.appendChild(li);
    }
  }

  function upsertConversationTitle(threadId, title) {
    const existing = state.conversations.find((c) => c.thread_id === threadId);
    if (existing) {
      existing.title = title;
    } else {
      state.conversations.unshift({ thread_id: threadId, title });
    }
    if (threadId === state.currentThreadId) {
      setChatTitle(title);
    }
    renderConversations();
  }

  async function ensureSession() {
    const res = await fetch("/api/auth/session", {
      method: "POST",
      credentials: "same-origin",
    });
    if (!res.ok) {
      throw new Error(`Failed to establish session (${res.status})`);
    }
    return res.json();
  }

  async function fetchConversations() {
    const res = await fetch("/api/conversations", { credentials: "same-origin" });
    if (!res.ok) {
      throw new Error(`Failed to load conversations (${res.status})`);
    }
    state.conversations = await res.json();
    renderConversations();
  }

  async function createConversation() {
    showStatus("");
    setApprovalBanner([]);
    setToolStatus("");
    const res = await fetch("/api/conversations", {
      method: "POST",
      credentials: "same-origin",
    });
    if (!res.ok) {
      throw new Error(`Failed to create conversation (${res.status})`);
    }
    const data = await res.json();
    state.currentThreadId = data.thread_id;
    state.conversations.unshift({ thread_id: data.thread_id, title: data.title || "" });
    setChatTitle(data.title || "");
    setActiveDocuments([]);
    renderMessages([]);
    renderConversations();
    updateInputState();
    els.chatInput.focus();
    return data.thread_id;
  }

  let loadAbortController = null;

  async function loadConversation(threadId) {
    if (state.isStreaming || state.isUploading) return;
    if (loadAbortController) loadAbortController.abort();
    loadAbortController = new AbortController();
    showStatus("");
    setToolStatus("");
    let res;
    try {
      res = await fetch(`/api/conversations/${encodeURIComponent(threadId)}`, {
        credentials: "same-origin",
        signal: loadAbortController.signal,
      });
    } catch (err) {
      if (err && err.name === "AbortError") return;
      showStatus("Network error while loading conversation.", true);
      return;
    }
    if (!res.ok) {
      showStatus(`Failed to load conversation (${res.status})`, true);
      return;
    }
    const data = await res.json();
    state.currentThreadId = data.thread_id;
    setChatTitle(data.title || "");
    const docs = Array.isArray(data.active_documents) && data.active_documents.length > 0
      ? data.active_documents
      : (data.active_document ? [data.active_document] : []);
    setActiveDocuments(docs);
    renderMessages(data.messages || []);
    setApprovalBanner(data.awaiting_approval ? data.required_tools || ["tool"] : []);
    renderConversations();
    updateInputState();
  }

  async function streamSSE(url, payload) {
    state.isStreaming = true;
    setStreamingVisualState(true);
    showStatus("");
    setToolStatus("");
    updateInputState();

    const controller = new AbortController();
    state.activeAbortController = controller;

    let assistantBubble = null;
    let assistantText = "";
    let streamOk = true;

    try {
      const response = await fetch(url, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal: controller.signal,
      });

      if (!response.ok || !response.body) {
        throw new Error(`Request failed (${response.status})`);
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const events = buffer.split(/\r?\n\r?\n/);
        buffer = events.pop() || "";

        for (const rawEvent of events) {
          const lines = rawEvent.split(/\r?\n/);
          for (const line of lines) {
            if (!line.startsWith("data:")) continue;
            const jsonStr = line.slice(5).trim();
            if (!jsonStr) continue;

            let evt;
            try {
              evt = JSON.parse(jsonStr);
            } catch {
              continue;
            }

            if (evt.type === "token") {
              setToolStatus("");
              if (!assistantBubble) {
                assistantBubble = appendMessageElement("assistant", "");
              }
              assistantText += evt.content || "";
              renderAssistantContent(assistantBubble, assistantText);
              scrollToBottom();
            } else if (evt.type === "tool") {
              setToolStatus(evt.name || "tool");
            } else if (evt.type === "interrupt") {
              setToolStatus("");
              setApprovalBanner(evt.required_tools || ["tool"]);
            } else if (evt.type === "title") {
              if (state.currentThreadId && evt.title) {
                upsertConversationTitle(state.currentThreadId, evt.title);
              }
            } else if (evt.type === "error") {
              if (!assistantText) streamOk = false;
              setToolStatus("");
              showStatus(evt.detail || "An error occurred while streaming.", true);
            } else if (evt.type === "done") {
              setToolStatus("");
            }
          }
        }
      }
    } catch (err) {
      streamOk = false;
      if (err && err.name === "AbortError") {
        showStatus("Execution cancelled.");
      } else {
        showStatus(err.message || "Streaming error occurred.", true);
      }
    } finally {
      state.activeAbortController = null;
      state.isStreaming = false;
      setStreamingVisualState(false);
      setToolStatus("");
      updateInputState();
      if (!state.awaitingApproval) {
        els.chatInput.focus();
      } else {
        els.approveBtn.focus();
      }
    }
    return streamOk;
  }

  async function handleChatSubmit(event) {
    event.preventDefault();
    const message = els.chatInput.value.trim();
    if (!message || state.isStreaming || state.awaitingApproval) return;

    if (!state.currentThreadId) {
      try {
        await createConversation();
      } catch (err) {
        showStatus(err.message || "Could not start conversation.", true);
        return;
      }
    }

    els.chatInput.value = "";
    const userMsgEl = appendMessageElement("user", message);

    const ok = await streamSSE(
      `/api/conversations/${encodeURIComponent(state.currentThreadId)}/chat`,
      {
        message,
        model_mode: state.modelModes.generation,
        model_modes: { ...state.modelModes },
      }
    );
    if (ok === false) {
      const row = userMsgEl ? userMsgEl.closest(".message-row") : null;
      if (row) row.remove();
      els.chatInput.value = message;
      updateInputState();
    }
  }

  async function handleApproval(approve) {
    if (!state.currentThreadId || state.isStreaming) return;
    const prevTools = state.requiredTools ? [...state.requiredTools] : ["tool"];
    els.approveBtn.disabled = true;
    els.rejectBtn.disabled = true;
    setApprovalBanner([]);

    const ok = await streamSSE(
      `/api/conversations/${encodeURIComponent(state.currentThreadId)}/approve`,
      {
        approve,
        model_mode: state.modelModes.generation,
        model_modes: { ...state.modelModes },
      }
    );
    if (ok === false) {
      setApprovalBanner(prevTools);
    }
  }

  async function handleFileUpload() {
    const files = Array.from(els.fileInput.files || []);
    if (files.length === 0) return;

    if (!state.currentThreadId) {
      try {
        await createConversation();
      } catch (err) {
        showStatus(err.message || "Could not start conversation for upload.", true);
        els.fileInput.value = "";
        return;
      }
    }

    const targetThreadId = state.currentThreadId;
    state.isUploading = true;
    els.attachBtn.disabled = true;
    let totalChunks = 0;
    const uploadedNames = [];

    try {
      for (let i = 0; i < files.length; i += 1) {
        const file = files[i];
        const progressLabel = files.length > 1
          ? `Uploading ${file.name} (${i + 1}/${files.length})...`
          : `Uploading ${file.name}...`;
        showStatus(progressLabel, false, { loading: true });

        const formData = new FormData();
        formData.append("file", file);

        const res = await fetch(
          `/api/conversations/${encodeURIComponent(targetThreadId)}/upload`,
          {
            method: "POST",
            credentials: "same-origin",
            body: formData,
          }
        );
        if (!res.ok) {
          const errData = await res.json().catch(() => ({}));
          throw new Error(errData.detail || `Upload failed for ${file.name} (${res.status})`);
        }
        const data = await res.json();
        const savedName = data.filename || file.name;
        uploadedNames.push(savedName);
        totalChunks += Number(data.chunks ?? 0);
        if (state.currentThreadId === targetThreadId) {
          setActiveDocuments([...state.activeDocuments, savedName]);
        }
      }

      if (uploadedNames.length === 1) {
        showStatus(`Uploaded ${uploadedNames[0]} (${totalChunks} chunks).`);
      } else {
        showStatus(`Uploaded ${uploadedNames.length} files (${totalChunks} chunks).`);
      }
    } catch (err) {
      showStatus(err.message || "File upload failed.", true);
    } finally {
      state.isUploading = false;
      els.attachBtn.disabled = false;
      els.fileInput.value = "";
    }
  }

  function attachHalftoneHandlers(el) {
    let lastX = null;
    let lastY = null;

    el.addEventListener("pointermove", (e) => {
      if (el.classList.contains("is-hover-suppressed") && e.clientX === lastX && e.clientY === lastY) {
        return;
      }
      el.classList.remove("is-hover-suppressed");
      lastX = e.clientX;
      lastY = e.clientY;
      const rect = el.getBoundingClientRect();
      el.style.setProperty("--btn-x", `${e.clientX - rect.left}px`);
      el.style.setProperty("--btn-y", `${e.clientY - rect.top}px`);
    });

    el.addEventListener("pointerleave", () => {
      el.classList.remove("is-hover-suppressed");
      lastX = null;
      lastY = null;
      el.style.setProperty("--btn-x", "-9999px");
      el.style.setProperty("--btn-y", "-9999px");
    });

    el.addEventListener("click", (e) => {
      if (el.disabled) return;
      if (e.detail > 0) {
        el.classList.add("is-hover-suppressed");
        lastX = e.clientX;
        lastY = e.clientY;
      }
      const rect = el.getBoundingClientRect();
      const x = e.clientX ? e.clientX - rect.left : rect.width / 2;
      const y = e.clientY ? e.clientY - rect.top : rect.height / 2;
      const maxDist = Math.hypot(Math.max(x, rect.width - x), Math.max(y, rect.height - y));
      const durationMs = Math.round(Math.min(1400, Math.max(420, 320 + maxDist * 3.5)));
      el.style.setProperty("--ripple-x", `${x}px`);
      el.style.setProperty("--ripple-y", `${y}px`);
      el.style.setProperty("--ripple-duration", `${durationMs}ms`);
      el.classList.remove("is-rippling");
      void el.offsetWidth;
      el.classList.add("is-rippling");
    });

    el.addEventListener("animationend", (e) => {
      if (e.animationName === "ripple-wave" || e.animationName === "ripple-wave-round") {
        el.classList.remove("is-rippling");
      }
    });
  }

  function initHalftoneButtons() {
    const buttons = document.querySelectorAll(
      ".btn-primary, .btn-secondary, .model-toggle-pill, .model-node-trigger, .model-option",
    );
    for (const btn of buttons) {
      attachHalftoneHandlers(btn);
    }
  }

  function initHalftoneCanvas() {
    const canvas = document.getElementById("bg-halftone-canvas");
    if (!canvas) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    const gl = canvas.getContext("webgl2", {
      alpha: true,
      antialias: false,
      depth: false,
      stencil: false,
      powerPreference: "low-power",
    });
    if (!gl) return;

    const vsSource = `#version 300 es
      in vec2 a_pos;
      void main() {
        gl_Position = vec4(a_pos, 0.0, 1.0);
      }
    `;

    const fsSource = `#version 300 es
      precision highp float;
      uniform vec2 u_res;
      uniform float u_time;
      uniform float u_cell;
      uniform float u_presence;
      out vec4 outColor;

      float hash21(vec2 p) {
        p = fract(p * vec2(123.34, 456.21));
        p += dot(p, p + 45.32);
        return fract(p.x * p.y);
      }

      float noise(vec2 p) {
        vec2 i = floor(p);
        vec2 f = fract(p);
        vec2 u = f * f * (3.0 - 2.0 * f);
        float a = hash21(i);
        float b = hash21(i + vec2(1.0, 0.0));
        float c = hash21(i + vec2(0.0, 1.0));
        float d = hash21(i + vec2(1.0, 1.0));
        return mix(mix(a, b, u.x), mix(c, d, u.x), u.y);
      }

      float fluidNoise(vec2 p) {
        float v = 0.65 * noise(p);
        v += 0.35 * noise(p * 1.85 + vec2(11.3, 7.1));
        return v;
      }

      vec3 geminiPalette(float t) {
        vec3 cBlue   = vec3(0.259, 0.522, 0.957); // #4285F4
        vec3 cCyan   = vec3(0.325, 0.765, 0.965); // #53C3F6
        vec3 cViolet = vec3(0.608, 0.447, 0.796); // #9B72CB
        vec3 cCoral  = vec3(0.851, 0.396, 0.439); // #D96570
        vec3 cAmber  = vec3(0.949, 0.659, 0.475); // #F2A879

        float x = fract(t) * 5.0;
        if (x < 1.0) return mix(cBlue, cViolet, smoothstep(0.0, 1.0, x));
        if (x < 2.0) return mix(cViolet, cCoral, smoothstep(0.0, 1.0, x - 1.0));
        if (x < 3.0) return mix(cCoral, cAmber, smoothstep(0.0, 1.0, x - 2.0));
        if (x < 4.0) return mix(cAmber, cCyan, smoothstep(0.0, 1.0, x - 3.0));
        return mix(cCyan, cBlue, smoothstep(0.0, 1.0, x - 4.0));
      }

      void main() {
        vec2 cellIdx = floor(gl_FragCoord.xy / u_cell);
        vec2 cellCenter = (cellIdx + 0.5) * u_cell;
        vec2 uv = cellCenter / u_res;
        float aspect = u_res.x / max(u_res.y, 1.0);

        float t = u_time * 0.48;
        float x = uv.x * aspect;
        float flow = t * 0.34 + 0.10 * sin(t * 0.65);

        float warp = fluidNoise(vec2(x * 0.65 - flow * 0.6, t * 0.18));
        float swell1 = 0.5 + 0.5 * sin(x * 2.4 - flow * 2.2 + warp * 1.4);
        float swell2 = 0.5 + 0.5 * sin(x * 3.9 - flow * 3.1 + 1.7 - warp * 1.1);
        float swell3 = 0.5 + 0.5 * sin(x * 1.5 + flow * 1.1 + 3.1);
        float waterCrest = 0.48 * swell1 + 0.32 * swell2 + 0.20 * swell3;

        float presence = smoothstep(0.0, 1.0, u_presence);
        float edgeTaper = smoothstep(0.0, 0.14, uv.x) * smoothstep(1.0, 0.86, uv.x);
        float waveHeight = 2.0 * (0.14 + 0.22 * waterCrest + 0.05 * warp) * mix(0.65, 1.0, edgeTaper) * mix(0.25, 1.0, presence);
        float topDist = 1.0 - uv.y;
        float topMask = 1.0 - smoothstep(0.0, max(waveHeight, 0.001), topDist);
        topMask = pow(topMask, 1.75) * mix(0.45, 1.0, edgeTaper);

        float caustic = fluidNoise(vec2(x * 1.35 - flow * 0.9, topDist * 3.2 - t * 0.28));
        float shimmer = 0.80 + 0.24 * smoothstep(0.25, 0.85, caustic);
        float intensity = clamp(topMask * shimmer * presence, 0.0, 1.0);

        vec2 local = (gl_FragCoord.xy - cellCenter) / (0.5 * u_cell);
        float dist = length(local);
        float dotRadius = sqrt(intensity) * 0.90;
        float dotAlpha = 1.0 - smoothstep(dotRadius - 0.28, dotRadius + 0.18, dist);

        float colorPhase = uv.x * 0.82 - t * 0.18 + 0.18 * swell1 + 0.12 * caustic;
        vec3 col = geminiPalette(colorPhase);

        float alpha = dotAlpha * smoothstep(0.0, 0.58, intensity) * presence;
        outColor = vec4(col * alpha, alpha);
      }
    `;

    function compile(type, src) {
      const s = gl.createShader(type);
      gl.shaderSource(s, src);
      gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) {
        gl.deleteShader(s);
        return null;
      }
      return s;
    }

    const vs = compile(gl.VERTEX_SHADER, vsSource);
    const fs = compile(gl.FRAGMENT_SHADER, fsSource);
    if (!vs || !fs) return;

    const prog = gl.createProgram();
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return;

    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);

    const aPos = gl.getAttribLocation(prog, "a_pos");
    gl.enableVertexAttribArray(aPos);
    gl.vertexAttribPointer(aPos, 2, gl.FLOAT, false, 0, 0);

    const uRes = gl.getUniformLocation(prog, "u_res");
    const uTime = gl.getUniformLocation(prog, "u_time");
    const uCell = gl.getUniformLocation(prog, "u_cell");
    const uPresence = gl.getUniformLocation(prog, "u_presence");

    let presence = 0;
    let rafId = 0;

    function resize() {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.floor(window.innerWidth * dpr);
      canvas.height = Math.floor(window.innerHeight * dpr);
      gl.viewport(0, 0, canvas.width, canvas.height);
    }

    window.addEventListener("resize", resize);
    resize();

    function scheduleFrame() {
      if (!rafId && !document.hidden && (state.isStreaming || presence > 0.002)) {
        rafId = requestAnimationFrame(frame);
      }
    }

    function frame(now) {
      rafId = 0;
      if (document.hidden) return;

      const target = state.isStreaming ? 1.0 : 0.0;
      presence += (target - presence) * 0.08;

      if (presence > 0.002) {
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        gl.useProgram(prog);
        gl.clearColor(0, 0, 0, 0);
        gl.clear(gl.COLOR_BUFFER_BIT);
        gl.uniform2f(uRes, canvas.width, canvas.height);
        gl.uniform1f(uTime, now * 0.001);
        gl.uniform1f(uCell, 2.5 * dpr);
        gl.uniform1f(uPresence, presence);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      } else {
        presence = 0;
        gl.clearColor(0, 0, 0, 0);
        gl.clear(gl.COLOR_BUFFER_BIT);
      }

      scheduleFrame();
    }

    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        if (rafId) {
          cancelAnimationFrame(rafId);
          rafId = 0;
        }
      } else {
        scheduleFrame();
      }
    });

    wakeHalftoneCanvas = scheduleFrame;
    scheduleFrame();
  }

  async function init() {
    setModelModes(loadModelModes(), { persist: false });
    initHalftoneButtons();
    initHalftoneCanvas();

    let supportsDisplayTransition;
    function canTransitionDisplay() {
      if (supportsDisplayTransition !== undefined) return supportsDisplayTransition;
      if (!window.CSS?.supports?.("transition-behavior", "allow-discrete") || !document.body) {
        return false;
      }
      const probe = document.createElement("div");
      probe.style.cssText = "transition: display 1s allow-discrete !important; display: block;";
      document.body.appendChild(probe);
      getComputedStyle(probe).display;
      probe.style.display = "none";
      supportsDisplayTransition = getComputedStyle(probe).display === "block";
      probe.remove();
      return supportsDisplayTransition;
    }

    function supportsTopLayerExit() {
      return Boolean(window.CSS?.supports?.("overlay", "auto") && canTransitionDisplay());
    }

    async function closePopoverAnimated(element) {
      if (!element) return;
      if (!supportsTopLayerExit()) {
        element.setAttribute("data-closing", "");
        const animations = element.getAnimations({ subtree: true });
        if (animations.length > 0) {
          await Promise.race([
            Promise.allSettled(animations.map((a) => a.finished)),
            new Promise((resolve) => setTimeout(resolve, 600)),
          ]);
        }
        if (!element.hasAttribute("data-closing")) return;
        element.removeAttribute("data-closing");
      }
      element.hidePopover?.();
    }

    // MWG 2-Panel Cascading Model Menu (P1: Nodes, P2: Models)
    if (els.modelMenu) {
      const canHover = window.matchMedia("(hover: hover)");
      const submenus = [...els.modelMenu.querySelectorAll(".model-submenu")];
      const nodeTriggers = [...els.modelMenu.querySelectorAll(".model-node-trigger")];
      const enterOnOpen = new WeakSet();
      let pointerOpen = false;
      let previewTimer = null;
      let closeMenuTimer = null;

      function getMenuItems(menuEl) {
        const group = menuEl?.querySelector("[focusgroup~='menu']");
        if (!group) return [];
        return [...group.querySelectorAll("button")]
          .filter((item) => item.closest("[focusgroup]") === group)
          .filter((item) => !item.disabled && item.getAttribute("aria-disabled") !== "true");
      }

      function positionMenuFallback(menuEl, triggerEl, isSubmenu) {
        if (!menuEl || !triggerEl || CSS.supports("position-area", "block-start")) return;
        const tRect = triggerEl.getBoundingClientRect();
        const mRect = menuEl.getBoundingClientRect();
        const gap = isSubmenu ? 15 : 14;
        let top;
        let left;
        if (isSubmenu) {
          left = tRect.right + gap;
          if (left + mRect.width > window.innerWidth - 8) {
            left = Math.max(8, tRect.left - mRect.width - gap);
          }
          top = Math.min(tRect.top, window.innerHeight - mRect.height - 8);
          top = Math.max(8, top);
        } else {
          top = Math.max(8, tRect.top - mRect.height - gap);
          left = Math.max(8, Math.min(tRect.right - mRect.width, window.innerWidth - mRect.width - 8));
        }
        menuEl.style.top = `${top}px`;
        menuEl.style.left = `${left}px`;
      }

      function startBridge(submenu, event) {
        if (!canHover.matches || !submenu.matches(":popover-open")) return;
        const rect = submenu.getBoundingClientRect();
        const left = event.clientX < rect.left;
        if (!left && event.clientX <= rect.right) return;
        submenu.style.setProperty("--pointer-x", `${event.clientX - rect.left}px`);
        submenu.style.setProperty("--pointer-y", `${event.clientY - rect.top}px`);
        submenu.dataset.bridge = "";
        let timer;
        let lastX = event.clientX;
        const stop = () => {
          clearTimeout(timer);
          submenu.removeEventListener("pointermove", extend);
          submenu.removeAttribute("data-bridge");
        };
        const extend = ({ target, clientX }) => {
          if (target !== submenu || (left ? clientX < lastX : clientX > lastX)) return stop();
          lastX = clientX;
          clearTimeout(timer);
          timer = setTimeout(stop, 300);
        };
        timer = setTimeout(stop, 300);
        submenu.addEventListener("pointermove", extend);
        submenu.addEventListener("toggle", stop, { once: true });
      }

      function closeOtherSubmenus(activeSubmenu) {
        for (const sub of submenus) {
          if (sub !== activeSubmenu && sub.matches(":popover-open")) {
            sub.hidePopover?.();
          }
        }
      }

      // Invoker fallback for browsers without commandfor / command="toggle-popover"
      if (!("commandForElement" in HTMLButtonElement.prototype)) {
        for (const trigger of [els.modelToggleBtn, ...nodeTriggers].filter(Boolean)) {
          trigger.addEventListener("click", () => {
            const targetId = trigger.getAttribute("commandfor");
            const target = targetId ? document.getElementById(targetId) : null;
            target?.togglePopover?.({ source: trigger });
          });
        }
      }

      // Focusgroup fallback for browsers without native focusgroup="menu"
      if (!("focusGroup" in HTMLElement.prototype)) {
        for (const group of els.modelMenu.querySelectorAll("[focusgroup~='menu']")) {
          group.setAttribute("role", "menu");
          for (const item of group.querySelectorAll("button:not([role])")) {
            if (item.closest("[focusgroup]") === group) {
              item.setAttribute("role", "menuitem");
            }
          }
          group.addEventListener(
            "keydown",
            (event) => {
              if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
              const items = [...group.querySelectorAll("button")]
                .filter((item) => item.closest("[focusgroup]") === group)
                .filter((item) => !item.disabled && item.getAttribute("aria-disabled") !== "true");
              if (!items.length) return;
              const current = items.indexOf(document.activeElement);
              if (current < 0) return;
              const next =
                event.key === "Home"
                  ? 0
                  : event.key === "End"
                    ? items.length - 1
                    : (current + (event.key === "ArrowUp" ? -1 : 1) + items.length) % items.length;
              event.preventDefault();
              event.stopImmediatePropagation();
              items[next].focus({ preventScroll: true });
            },
            true
          );
        }
      }

      els.modelToggleBtn?.addEventListener("pointerdown", () => {
        pointerOpen = true;
      });

      els.modelToggleBtn?.addEventListener("keydown", (event) => {
        if (event.key === "ArrowDown") {
          event.preventDefault();
          if (!els.modelMenu.matches(":popover-open")) {
            enterOnOpen.add(els.modelMenu);
            els.modelMenu.showPopover?.({ source: els.modelToggleBtn });
          } else {
            getMenuItems(els.modelMenu)[0]?.focus({ preventScroll: true });
          }
        } else if (event.key === "Enter" || event.key === " ") {
          pointerOpen = false;
          enterOnOpen.add(els.modelMenu);
        }
      });

      els.modelMenu.addEventListener("toggle", ({ newState }) => {
        const isOpen = newState === "open";
        if (isOpen) {
          clearTimeout(closeMenuTimer);
          els.modelMenu.removeAttribute("data-closing");
          positionMenuFallback(els.modelMenu, els.modelToggleBtn, false);
          if (enterOnOpen.has(els.modelMenu) && !pointerOpen) {
            enterOnOpen.delete(els.modelMenu);
            getMenuItems(els.modelMenu)[0]?.focus({ preventScroll: true });
          }
          pointerOpen = false;
        } else {
          clearTimeout(previewTimer);
          closeOtherSubmenus(null);
        }
        els.modelToggleBtn?.setAttribute("aria-expanded", String(isOpen));
      });

      for (const trigger of nodeTriggers) {
        const subId = trigger.getAttribute("commandfor");
        const submenu = subId ? document.getElementById(subId) : null;
        if (!submenu) continue;

        submenu.addEventListener("toggle", ({ newState }) => {
          const isOpen = newState === "open";
          trigger.setAttribute("aria-expanded", String(isOpen));
          if (isOpen) {
            closeOtherSubmenus(submenu);
            positionMenuFallback(submenu, trigger, true);
            if (enterOnOpen.has(submenu)) {
              enterOnOpen.delete(submenu);
              getMenuItems(submenu)[0]?.focus({ preventScroll: true });
            }
          }
        });

        trigger.addEventListener("pointermove", (event) => {
          if (!canHover.matches) return;
          if (document.elementFromPoint(event.clientX, event.clientY)?.closest(".model-node-trigger") !== trigger) {
            return;
          }
          trigger.focus({ preventScroll: true });
          clearTimeout(previewTimer);
          if (!submenu.matches(":popover-open")) {
            previewTimer = setTimeout(() => {
              if (els.modelMenu.matches(":popover-open") && !submenu.matches(":popover-open")) {
                submenu.showPopover?.({ source: trigger });
              }
            }, 75);
          }
        });

        trigger.addEventListener("pointerleave", (event) => {
          clearTimeout(previewTimer);
          startBridge(submenu, event);
        });

        trigger.addEventListener("keydown", (event) => {
          if (event.key === "ArrowRight") {
            event.preventDefault();
            event.stopPropagation();
            if (!submenu.matches(":popover-open")) {
              enterOnOpen.add(submenu);
              submenu.showPopover?.({ source: trigger });
            } else {
              getMenuItems(submenu)[0]?.focus({ preventScroll: true });
            }
          }
        });

        submenu.addEventListener("keydown", (event) => {
          if (event.key === "ArrowLeft" || event.key === "Escape") {
            event.preventDefault();
            event.stopPropagation();
            trigger.focus({ preventScroll: true });
            submenu.hidePopover?.();
          }
        });
      }

      els.modelMenu.addEventListener("keydown", (event) => {
        if (event.key === "Escape" && !event.target.closest(".model-submenu")) {
          event.preventDefault();
          els.modelToggleBtn?.focus({ preventScroll: true });
          els.modelMenu.hidePopover?.();
        } else if (event.key === "Tab") {
          els.modelMenu.hidePopover?.();
        }
      });

      els.modelMenu.addEventListener("click", (event) => {
        const allBtn = event.target.closest(".model-option[data-all-mode]");
        if (allBtn && !state.isStreaming) {
          const targetMode = normalizeModelMode(allBtn.dataset.allMode);
          const nextModes = {};
          for (const node of MODEL_NODES) {
            nextModes[node] = targetMode;
          }
          setModelModes(nextModes);
          clearTimeout(closeMenuTimer);
          closeMenuTimer = setTimeout(() => els.modelMenu.hidePopover?.(), 220);
          return;
        }
        const option = event.target.closest(".model-option[data-node]");
        if (!option || state.isStreaming) return;
        const { node, mode } = option.dataset;
        setNodeModelMode(node, mode);
        clearTimeout(closeMenuTimer);
        closeMenuTimer = setTimeout(() => els.modelMenu.hidePopover?.(), 220);
      });
    }

    syncSidebarExpanded(!mobileMediaQuery.matches);
    els.sidebarToggle?.addEventListener("click", toggleSidebar);
    els.sidebarBackdrop.addEventListener("click", () => setSidebarOpen(false));

    els.newChatBtn.addEventListener("click", async () => {
      if (state.isStreaming) return;
      try {
        await createConversation();
        setSidebarOpen(false);
      } catch (err) {
        showStatus(err.message || "Could not create conversation.", true);
      }
    });

    els.chatForm.addEventListener("submit", handleChatSubmit);

    els.chatInput.addEventListener("input", () => {
      updateInputState();
    });

    els.chatInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        if (e.isComposing || e.keyCode === 229) {
          return;
        }
        if (!els.sendBtn.disabled) {
          els.chatForm.requestSubmit();
        }
      }
    });

    els.attachBtn.addEventListener("click", () => {
      if (!state.isStreaming) {
        els.fileInput.click();
      }
    });
    els.cancelBtn?.addEventListener("click", () => {
      state.activeAbortController?.abort();
    });
    els.fileInput.addEventListener("change", handleFileUpload);

    els.approveBtn.addEventListener("click", () => handleApproval(true));
    els.rejectBtn.addEventListener("click", () => handleApproval(false));

    try {
      await ensureSession();
      await fetchConversations();
      if (state.conversations.length > 0) {
        const latest = state.conversations[0];
        await loadConversation(latest.thread_id);
      } else {
        await createConversation();
      }
    } catch (err) {
      showStatus(err.message || "Failed to initialize Reminis UI.", true);
    }
    updateInputState();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
