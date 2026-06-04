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
  let currentAnalysis = null;
  let currentTabId = null;

  const $ = (id) => document.getElementById(id);

  function sentenceColor(label) {
    return {
      high: "#4f8f79",
      likely_correct: "#bc874f",
      possible_hallucination: "#c1635e"
    }[label] || "#7b8190";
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
    if ((sentence?.score || 0) >= 0.75) return "high";
    if ((sentence?.score || 0) >= 0.5) return "likely_correct";
    return "possible_hallucination";
  }

  function fmtPct(score) {
    return `${Math.round((score || 0) * 100)}%`;
  }

  function overallConfidencePercent(result) {
    return Math.round((result?.overall_score || 0) * 100);
  }

  function getVerdict(score) {
    if (score >= 0.72) return "Mostly reliable";
    if (score >= 0.45) return "Mixed reliability";
    return "Likely hallucination risk";
  }

  function getRiskPill(score, explicitRisk) {
    const text = explicitRisk || (score >= 0.72 ? "Low risk" : score >= 0.45 ? "Medium risk" : "High risk");
    const color = score >= 0.72 ? "#4f8f79" : score >= 0.45 ? "#bc874f" : "#c1635e";
    return { text, color };
  }

  function applyToggle(toggleEl, enabled) {
    toggleEl.classList.toggle("active", !!enabled);
    const input = toggleEl.querySelector("input");
    if (input) input.checked = !!enabled;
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

    $("backend-url").value = settings.backendUrl;
    $("low-threshold").value = String(settings.thresholds.low);
    $("high-threshold").value = String(settings.thresholds.high);
    $("low-value").textContent = Number(settings.thresholds.low).toFixed(2);
    $("high-value").textContent = Number(settings.thresholds.high).toFixed(2);
    applyToggle(document.querySelector('[data-toggle="multiSource"]'), settings.multiSource);
    applyToggle(document.querySelector('[data-toggle="includeNews"]'), settings.includeNews);
    syncActionButtons();
  }

  function syncActionButtons() {
    $("btn-toggle-detection").textContent = settings.detectionEnabled ? "Detection on" : "Detection off";
    $("btn-toggle-highlights").textContent = settings.showHighlights ? "Highlights on" : "Highlights off";
  }

  async function saveSettings() {
    settings = {
      ...settings,
      backendUrl: $("backend-url").value.trim() || DEFAULT_SETTINGS.backendUrl,
      thresholds: {
        low: Number($("low-threshold").value),
        high: Number($("high-threshold").value)
      }
    };
    await chrome.storage.local.set({ settings });
    chrome.runtime.sendMessage({ type: "SETTINGS_UPDATED", settings }).catch(() => {});
    $("btn-save-settings").textContent = "Saved";
    setTimeout(() => {
      $("btn-save-settings").textContent = "Save settings";
    }, 1200);
    checkBackend();
  }

  async function sendToActiveTab(message) {
    const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tabs[0]?.id) return null;
    try {
      return await chrome.tabs.sendMessage(tabs[0].id, message);
    } catch {
      return null;
    }
  }

  async function checkBackend() {
    try {
      const response = await fetch(`${settings.backendUrl}/health`);
      if (!response.ok) throw new Error("bad health");
      $("backend-state").textContent = "Online";
    } catch {
      $("backend-state").textContent = "Offline";
    }
  }

  function updateHero(result) {
    const score = result?.overall_score ?? 0;
    const ring = $("score-ring");
    const pct = overallConfidencePercent(result);
    const risk = getRiskPill(score, result?.risk_level);

    $("score-pct").textContent = result ? `${pct}%` : "--";
    $("score-title").textContent = result ? getVerdict(score) : "Waiting for analysis";
    $("score-sub").textContent = result
      ? `${result.flagged_sentences} flagged sentence(s) across ${result.sentence_count} analyzed sentence(s).`
      : "Open ChatGPT, Claude, or Gemini and let the assistant finish streaming a response.";
    $("risk-pill").textContent = risk.text;
    $("risk-pill").style.color = risk.color;
    $("risk-pill").style.background = `${risk.color}14`;
    $("flagged-count").textContent = String(result?.flagged_sentences ?? 0);
    $("sentence-count").textContent = String(result?.sentence_count ?? 0);
    $("score-ring").setAttribute("stroke", risk.color);
    ring.setAttribute("stroke-dasharray", `${pct},100`);
  }

  function renderSentences(result) {
    const host = $("sentence-list");
    if (!result?.sentences?.length) {
      host.innerHTML = '<div class="empty">No analysis yet. Once a response is analyzed, the detailed sentence review will appear here.</div>';
      return;
    }

    host.innerHTML = result.sentences
      .map((sentence, index) => {
        const label = resolveLabel(sentence);
        const color = sentenceColor(label);
        const metrics = sentence.metrics || {};
        const evidence = sentence.evidence || [];
        const inconsistencies = sentence.inconsistencies || [];
        return `
          <article class="sentence-card" style="border-left:4px solid ${color}">
            <div class="sentence-head">
              <strong>#${index + 1}</strong>
              <span class="sentence-score" style="color:${color}">${fmtPct(sentence.score)}</span>
            </div>
            <div class="sentence-text">${sentence.text}</div>
            <div class="sentence-expl">${sentence.explanation || "No explanation available."}</div>
            <div class="metric-row">
              <span class="tiny-pill">Semantic ${fmtPct(metrics.semantic)}</span>
              <span class="tiny-pill">Entity ${fmtPct(metrics.entity_match)}</span>
              <span class="tiny-pill">Agreement ${fmtPct(metrics.source_agreement)}</span>
              <span class="tiny-pill">Keywords ${fmtPct(metrics.keyword_overlap)}</span>
            </div>
            ${
              inconsistencies.length
                ? `<div class="sentence-expl"><strong>Inconsistencies:</strong> ${inconsistencies.join(" ")}</div>`
                : ""
            }
            ${
              evidence.length
                ? `<details><summary>Show sources</summary>${evidence
                    .map(
                      (item) => `
                        <a class="source-item" href="${item.url}" target="_blank" rel="noreferrer">
                          <strong>${item.source} · ${fmtPct(item.similarity)}</strong>
                          <span>${item.text}</span>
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

  function displayAnalysis(result) {
    console.log("Backend response:", result);
    currentAnalysis = result;
    updateHero(result);
    renderSentences(result);
    $("status-line").textContent = result?.cached
      ? "Showing cached verification for this exact response."
      : `Last analysis updated at ${new Date(result.analyzed_at).toLocaleTimeString()}.`;
  }

  async function loadLatestAnalysis() {
    const runtimeData = await chrome.runtime.sendMessage({ type: "GET_LATEST_RESULT" }).catch(() => null);
    if (runtimeData?.data) {
      currentTabId = runtimeData.tabId ?? null;
      displayAnalysis(runtimeData.data);
      return;
    }
    const stored = await chrome.storage.local.get(["analysisByTab", "latestTabId", "lastAnalysis"]);
    currentTabId = stored.latestTabId ?? null;
    const byTab = currentTabId != null ? (stored.analysisByTab || {})[String(currentTabId)] : null;
    if (byTab) displayAnalysis(byTab);
    else if (stored.lastAnalysis) displayAnalysis(stored.lastAnalysis);
  }

  async function copyVerifiedText() {
    let response = await sendToActiveTab({ type: "GET_VERIFIED_TEXT" });
    const text = response?.text || currentAnalysis?.sentences?.map((item) => item.verified_text || item.text).filter(Boolean).join(" ");
    if (!text) {
      $("status-line").textContent = "No verified text is available yet.";
      return;
    }
    await navigator.clipboard.writeText(text);
    $("status-line").textContent = "Verified text copied to clipboard.";
  }

  async function recheck() {
    $("status-line").textContent = "Re-checking the current response…";
    await chrome.runtime.sendMessage({ type: "REANALYZE_TAB" }).catch(() => null);
  }

  function bindEvents() {
    $("btn-recheck").addEventListener("click", recheck);
    $("btn-copy-verified").addEventListener("click", copyVerifiedText);

    $("btn-toggle-detection").addEventListener("click", async () => {
      settings.detectionEnabled = !settings.detectionEnabled;
      syncActionButtons();
      await chrome.storage.local.set({ settings });
      chrome.runtime.sendMessage({ type: "SETTINGS_UPDATED", settings }).catch(() => {});
    });

    $("btn-toggle-highlights").addEventListener("click", async () => {
      settings.showHighlights = !settings.showHighlights;
      syncActionButtons();
      await chrome.storage.local.set({ settings });
      chrome.runtime.sendMessage({ type: "TOGGLE_HIGHLIGHTS", show: settings.showHighlights }).catch(() => {});
    });

    $("btn-save-settings").addEventListener("click", saveSettings);
    $("low-threshold").addEventListener("input", (event) => {
      $("low-value").textContent = Number(event.target.value).toFixed(2);
    });
    $("high-threshold").addEventListener("input", (event) => {
      $("high-value").textContent = Number(event.target.value).toFixed(2);
    });

    document.querySelectorAll(".toggle").forEach((toggle) => {
      toggle.addEventListener("click", () => {
        const key = toggle.dataset.toggle;
        settings[key] = !settings[key];
        applyToggle(toggle, settings[key]);
      });
    });

    chrome.runtime.onMessage.addListener((message) => {
      if (message.type === "ANALYSIS_RESULT" && message.data) {
        if (currentTabId != null && message.tabId != null && currentTabId !== message.tabId) return;
        displayAnalysis(message.data);
      }
      if (message.type === "BACKEND_ERROR") {
        $("status-line").textContent = "Backend error. Make sure the Python service is running on the configured URL.";
      }
    });

    chrome.storage.onChanged.addListener((changes, areaName) => {
      if (areaName !== "local") return;
      if (!changes.analysisByTab && !changes.lastAnalysis && !changes.latestTabId) return;

      const nextTabId = changes.latestTabId?.newValue ?? currentTabId;
      const nextAnalysisByTab = changes.analysisByTab?.newValue || null;
      const nextLastAnalysis = changes.lastAnalysis?.newValue || null;
      currentTabId = nextTabId ?? currentTabId;

      if (currentTabId != null && nextAnalysisByTab?.[String(currentTabId)]) {
        displayAnalysis(nextAnalysisByTab[String(currentTabId)]);
        return;
      }

      if (nextLastAnalysis) {
        displayAnalysis(nextLastAnalysis);
      }
    });
  }

  async function init() {
    await loadSettings();
    bindEvents();
    await checkBackend();
    const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
    if (tabs[0]?.id) {
      const response = await chrome.tabs.sendMessage(tabs[0].id, { type: "GET_PLATFORM" }).catch(() => null);
      $("platform-badge").textContent = response?.platform || "Unknown";
    }
    await loadLatestAnalysis();
  }

  init();
})();
