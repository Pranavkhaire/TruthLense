(function () {
  "use strict";

  const DEFAULT_SETTINGS = {
    detectionEnabled: true,
    multiSource: true,
    includeNews: false,
    showHighlights: true,
    backendUrl: "http://localhost:3001",
    thresholds: { low: 0.45, high: 0.72 }
  };

  let settings = { ...DEFAULT_SETTINGS };
  let latestAnalysis = null;
  let lastAnalyzedText = "";
  let lastObservedText = "";
  let debounceTimer = null;
  let badgeEl = null;
  let tooltipEl = null;
  let inspectorEl = null;
  let activeContainer = null;
  let currentPlatform = detectPlatform(location.href);
  const htmlSnapshots = new WeakMap();
  const FRONTEND_CACHE_TTL_MS = 30 * 1000;

  function detectPlatform(url) {
    if (url.includes("chatgpt.com") || url.includes("chat.openai.com")) return "ChatGPT";
    if (url.includes("claude.ai")) return "Claude";
    if (url.includes("gemini.google.com")) return "Gemini";
    return "AI Assistant";
  }

  function sentenceLabel(score) {
    const numericScore = typeof score === "number" ? score : 0;
    const { low, high } = settings.thresholds || DEFAULT_SETTINGS.thresholds;
    if (numericScore >= Math.max(0.75, high)) return "high";
    if (numericScore >= Math.max(0.5, low)) return "likely_correct";
    return "possible_hallucination";
  }

  function resolveLabel(sentence) {
    if (sentence?.label_key) return sentence.label_key;
    if (sentence?.label === "high" || sentence?.label === "likely_correct" || sentence?.label === "possible_hallucination") {
      return sentence.label;
    }
    if (typeof sentence?.label === "string") {
      const lowered = sentence.label.toLowerCase();
      if (lowered.includes("high confidence")) return "high";
      if (lowered.includes("likely correct")) return "likely_correct";
      if (lowered.includes("hallucination")) return "possible_hallucination";
    }
    return sentenceLabel(sentence?.score);
  }

  function scoreToRisk(score) {
    if (score >= 0.72) return "Low risk";
    if (score >= 0.45) return "Medium risk";
    return "High risk";
  }

  function labelColor(label) {
    return {
      high: "#3f8f73",
      likely_correct: "#c08446",
      possible_hallucination: "#c05b55"
    }[label] || "#7b8190";
  }

  function fmtPct(score) {
    return `${Math.round((score || 0) * 100)}%`;
  }

  function escapeHtml(text) {
    return (text || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function hashText(text) {
    let hash = 0;
    for (let i = 0; i < text.length; i += 1) {
      hash = (hash * 31 + text.charCodeAt(i)) >>> 0;
    }
    return hash.toString(16);
  }

  function cacheGet(key) {
    try {
      const raw = sessionStorage.getItem(`tl_cache_${key}`);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (parsed.exp < Date.now()) {
        sessionStorage.removeItem(`tl_cache_${key}`);
        return null;
      }
      return parsed.value;
    } catch {
      return null;
    }
  }

  function cacheSet(key, value, ttl = FRONTEND_CACHE_TTL_MS) {
    try {
      sessionStorage.setItem(
        `tl_cache_${key}`,
        JSON.stringify({ value, exp: Date.now() + ttl })
      );
    } catch {}
  }

  function getAssistantContainers() {
    const selectors = [
      '[data-message-author-role="assistant"]',
      '[data-testid="conversation-turn-2"]',
      'div[data-is-streaming]',
      'main [role="presentation"] .font-claude-message',
      '.model-response-text',
      '.response-container',
      'message-content'
    ];

    for (const selector of selectors) {
      const items = Array.from(document.querySelectorAll(selector)).filter((node) =>
        (node.innerText || "").trim().length > 20
      );
      if (items.length) return items;
    }
    return [];
  }

  function getLatestContainer() {
    const containers = getAssistantContainers();
    return containers[containers.length - 1] || null;
  }

  function getLatestResponseText() {
    const container = getLatestContainer();
    if (!container) return "";
    activeContainer = container;
    return (container.innerText || "").replace(/\n{2,}/g, "\n").trim();
  }

  function createBadge() {
    if (badgeEl) return;
    badgeEl = document.createElement("section");
    badgeEl.id = "truthlens-badge";
    badgeEl.innerHTML = `
      <div class="tl-badge-top">
        <span class="tl-badge-chip">TruthLens</span>
        <button class="tl-badge-open" type="button">Details</button>
      </div>
      <div class="tl-badge-score">
        <span class="tl-badge-value">--</span>
        <span class="tl-badge-label">reliability</span>
      </div>
      <div class="tl-badge-meta">
        <span class="tl-badge-risk">Waiting…</span>
        <span class="tl-badge-count">0 flagged</span>
      </div>
    `;
    document.body.appendChild(badgeEl);
    badgeEl.querySelector(".tl-badge-open").addEventListener("click", toggleInspector);
  }

  function createTooltip() {
    if (tooltipEl) return;
    tooltipEl = document.createElement("aside");
    tooltipEl.id = "tl-tooltip";
    document.body.appendChild(tooltipEl);
  }

  function createInspector() {
    if (inspectorEl) return;
    inspectorEl = document.createElement("aside");
    inspectorEl.id = "tl-inspector";
    inspectorEl.innerHTML = `
      <div class="tl-inspector-head">
        <div>
          <div class="tl-inspector-kicker">Live analysis</div>
          <h2>TruthLens dashboard</h2>
        </div>
        <button class="tl-inspector-close" type="button">Close</button>
      </div>
      <div class="tl-inspector-summary">
        <div class="tl-progress">
          <div class="tl-progress-bar"></div>
        </div>
        <div class="tl-summary-row">
          <div>
            <div class="tl-summary-label">Overall reliability</div>
            <div class="tl-summary-value" data-role="score">--</div>
          </div>
          <div>
            <div class="tl-summary-label">Risk level</div>
            <div class="tl-summary-value" data-role="risk">Waiting…</div>
          </div>
          <div>
            <div class="tl-summary-label">Flagged</div>
            <div class="tl-summary-value" data-role="flagged">0</div>
          </div>
        </div>
      </div>
      <div class="tl-inspector-list"></div>
    `;
    document.body.appendChild(inspectorEl);
    inspectorEl
      .querySelector(".tl-inspector-close")
      .addEventListener("click", () => inspectorEl.classList.remove("open"));
  }

  function toggleInspector() {
    createInspector();
    inspectorEl.classList.toggle("open");
  }

  function updateBadge(result) {
    createBadge();
    const score = result?.overall_score ?? 0;
    const flagged = result?.flagged_sentences ?? 0;
    badgeEl.querySelector(".tl-badge-value").textContent = fmtPct(score);
    badgeEl.querySelector(".tl-badge-risk").textContent = scoreToRisk(score);
    badgeEl.querySelector(".tl-badge-count").textContent = `${flagged} flagged`;
    badgeEl.style.setProperty("--tl-score-color", labelColor(sentenceLabel(score)));
  }

  function setBadgeLoading() {
    createBadge();
    badgeEl.querySelector(".tl-badge-value").textContent = "...";
    badgeEl.querySelector(".tl-badge-risk").textContent = "Analyzing";
  }

  function renderInspector(result) {
    createInspector();
    const score = result?.overall_score ?? 0;
    inspectorEl.querySelector('[data-role="score"]').textContent = fmtPct(score);
    inspectorEl.querySelector('[data-role="risk"]').textContent = result?.risk_level || scoreToRisk(score);
    inspectorEl.querySelector('[data-role="flagged"]').textContent = String(
      result?.flagged_sentences ?? 0
    );
    inspectorEl.querySelector(".tl-progress-bar").style.width = fmtPct(score);
    inspectorEl.querySelector(".tl-inspector-list").innerHTML = (result?.sentences || [])
      .map((sentence, index) => {
        const label = resolveLabel(sentence);
        const color = labelColor(label);
        const evidence = (sentence.evidence || []).slice(0, 3);
        return `
          <article class="tl-inspector-item" style="--tl-item-color:${color}">
            <div class="tl-item-line">
              <span class="tl-item-index">${index + 1}</span>
              <span class="tl-item-score">${fmtPct(sentence.score)}</span>
            </div>
            <div class="tl-item-text">${escapeHtml(sentence.text)}</div>
            <div class="tl-item-expl">${escapeHtml(sentence.explanation || "No explanation available.")}</div>
            ${
              evidence.length
                ? `<details class="tl-item-details"><summary>Show sources</summary>${evidence
                    .map(
                      (item) => `
                        <a class="tl-item-source" href="${item.url}" target="_blank" rel="noreferrer">
                          <strong>${escapeHtml(item.source)}</strong>
                          <span>${escapeHtml(item.text.slice(0, 160))}${item.text.length > 160 ? "…" : ""}</span>
                        </a>
                      `
                    )
                    .join("")}</details>`
                : ""
            }
          </article>
        `;
      })
      .join("");
  }

  function showTooltip(target, sentence) {
    createTooltip();
        const label = resolveLabel(sentence);
    const color = labelColor(label);
    const evidence = (sentence.evidence || []).slice(0, 2);
    tooltipEl.innerHTML = `
      <div class="tl-tooltip-head">
        <div class="tl-tooltip-score" style="color:${color}">${fmtPct(sentence.score)}</div>
        <div class="tl-tooltip-pill" style="--tl-pill-color:${color}">${label}</div>
      </div>
      <div class="tl-tooltip-copy">${escapeHtml(sentence.explanation || "Score is based on source agreement and entity checks.")}</div>
      ${
        sentence.inconsistencies?.length
          ? `<div class="tl-tooltip-alert">${escapeHtml(sentence.inconsistencies[0])}</div>`
          : ""
      }
      ${
        evidence.length
          ? `<div class="tl-tooltip-sources">${evidence
              .map(
                (item) => `
                  <a href="${item.url}" target="_blank" rel="noreferrer">
                    <strong>${escapeHtml(item.source)}</strong>
                    <span>${escapeHtml(item.text.slice(0, 110))}${item.text.length > 110 ? "…" : ""}</span>
                  </a>
                `
              )
              .join("")}</div>`
          : `<div class="tl-tooltip-alert">No live sources were available for this sentence.</div>`
      }
    `;

    const rect = target.getBoundingClientRect();
    tooltipEl.style.display = "block";
    const width = 320;
    const left = Math.max(12, Math.min(window.innerWidth - width - 12, rect.left + window.scrollX));
    tooltipEl.style.left = `${left}px`;
    tooltipEl.style.top = `${rect.bottom + window.scrollY + 10}px`;
  }

  function hideTooltip() {
    if (tooltipEl) tooltipEl.style.display = "none";
  }

  function clearHighlights(container) {
    if (!container) return;
    const html = htmlSnapshots.get(container);
    if (html) {
      container.innerHTML = html;
    }
  }

  function applyHighlights(container, sentences) {
    if (!container) return;
    if (!htmlSnapshots.has(container)) {
      htmlSnapshots.set(container, container.innerHTML);
    } else {
      clearHighlights(container);
    }

    if (settings.showHighlights === false) return;

    let html = container.innerHTML;
    const sorted = [...sentences]
      .filter((item) => item.text && item.text.length > 10)
      .sort((a, b) => b.text.length - a.text.length);

    sorted.forEach((sentence, index) => {
      const label = sentence.label || sentenceLabel(sentence.score);
      const escapedSentence = sentence.text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const matcher = new RegExp(escapedSentence.replace(/\s+/g, "\\s+"), "g");
      html = html.replace(
        matcher,
        `<span class="tl-mark tl-mark-${label}" data-index="${index}">$&</span>`
      );
    });

    container.innerHTML = html;
    container.querySelectorAll(".tl-mark").forEach((node) => {
      node.addEventListener("mouseenter", () => {
        const sentence = sorted[Number(node.dataset.index)];
        if (sentence) showTooltip(node, sentence);
      });
      node.addEventListener("mouseleave", hideTooltip);
    });
  }

  async function fetchCorrection(text) {
    const response = await fetch(`${settings.backendUrl}/api/correct`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text })
    });
    if (!response.ok) throw new Error(`Correction failed: ${response.status}`);
    return response.json();
  }

  async function analyzeText(text, force = false) {
    if (!text || text.length < 20 || settings.detectionEnabled === false) return;
    const key = hashText(`${text}|${JSON.stringify(settings.thresholds)}|${settings.includeNews}|${settings.multiSource}`);
    if (!force && text === lastAnalyzedText) return;

    // Keep frontend caching very short so the backend response remains the source of truth.
    const cached = cacheGet(key);
    if (cached && !force) {
      lastAnalyzedText = text;
      latestAnalysis = cached;
      updateBadge(cached);
      renderInspector(cached);
      applyHighlights(activeContainer, cached.sentences || []);
      console.log("Backend response:", cached);
      chrome.runtime.sendMessage({ type: "ANALYSIS_RESULT", data: cached }).catch(() => {});
      return;
    }

    setBadgeLoading();
    try {
      const response = await fetch(`${settings.backendUrl}/api/analyze`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text,
          multiSource: settings.multiSource,
          includeNews: settings.includeNews,
          thresholds: settings.thresholds
        })
      });
      if (!response.ok) throw new Error(`Backend error ${response.status}`);
      const result = await response.json();
      console.log("Backend response:", result);
      latestAnalysis = result;
      lastAnalyzedText = text;
      cacheSet(key, result);
      updateBadge(result);
      renderInspector(result);
      applyHighlights(activeContainer, result.sentences || []);
      chrome.runtime.sendMessage({ type: "ANALYSIS_RESULT", data: result }).catch(() => {});
    } catch (error) {
      if (badgeEl) badgeEl.querySelector(".tl-badge-value").textContent = "!";
      chrome.runtime.sendMessage({ type: "BACKEND_ERROR", error: String(error.message || error) }).catch(() => {});
    }
  }

  function scheduleAnalysis(force = false) {
    if (debounceTimer) clearTimeout(debounceTimer);
    debounceTimer = setTimeout(() => {
      const text = getLatestResponseText();
      if (!text || text === lastObservedText) return;
      lastObservedText = text;
      analyzeText(text, force);
    }, 1200);
  }

  function startObserver() {
    const observer = new MutationObserver(() => {
      const text = getLatestResponseText();
      if (!text || text.length < 20 || text === lastObservedText) return;
      scheduleAnalysis(false);
    });
    observer.observe(document.body, { childList: true, subtree: true, characterData: true });
  }

  function getVerifiedTextOnly() {
    if (!latestAnalysis?.sentences?.length) return "";
    return latestAnalysis.sentences
      .map((sentence) => {
        if (sentence.label === "high") return sentence.text;
        if (sentence.verified_text) return sentence.verified_text;
        return "";
      })
      .filter(Boolean)
      .join(" ");
  }

  async function loadSettings() {
    const stored = await chrome.storage.local.get("settings");
    settings = {
      ...DEFAULT_SETTINGS,
      ...(stored.settings || {}),
      thresholds: {
        ...DEFAULT_SETTINGS.thresholds,
        ...((stored.settings || {}).thresholds || {})
      }
    };
  }

  chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (message.type === "GET_PLATFORM") {
      sendResponse({ platform: currentPlatform });
      return true;
    }

    if (message.type === "REANALYZE") {
      lastAnalyzedText = "";
      lastObservedText = "";
      scheduleAnalysis(true);
      sendResponse({ ok: true });
      return true;
    }

    if (message.type === "TOGGLE_HIGHLIGHTS") {
      settings.showHighlights = !!message.show;
      if (activeContainer && latestAnalysis?.sentences) {
        if (settings.showHighlights) {
          applyHighlights(activeContainer, latestAnalysis.sentences);
        } else {
          clearHighlights(activeContainer);
        }
      }
      sendResponse({ ok: true });
      return true;
    }

    if (message.type === "SETTINGS_UPDATED") {
      settings = {
        ...settings,
        ...message.settings,
        thresholds: {
          ...settings.thresholds,
          ...(message.settings?.thresholds || {})
        }
      };
      if (settings.detectionEnabled) scheduleAnalysis(true);
      else if (activeContainer) clearHighlights(activeContainer);
      sendResponse({ ok: true });
      return true;
    }

    if (message.type === "GET_VERIFIED_TEXT") {
      sendResponse({ text: getVerifiedTextOnly() });
      return true;
    }

    if (message.type === "GET_CORRECTION" && message.text) {
      fetchCorrection(message.text)
        .then((data) => sendResponse({ ok: true, data }))
        .catch((error) => sendResponse({ ok: false, error: String(error.message || error) }));
      return true;
    }

    return false;
  });

  async function init() {
    await loadSettings();
    createBadge();
    createTooltip();
    createInspector();
    startObserver();
    setTimeout(() => scheduleAnalysis(false), 1800);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
