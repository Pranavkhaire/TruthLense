// background.js — TruthLens v1 Service Worker (Manifest V3)

// Store latest analysis results per tab
const analysisStore = {};
const trendStore = {}; // { tabId: [{ ts, score }] }

function getActiveTabId() {
  return chrome.tabs.query({ active: true, currentWindow: true }).then((tabs) => tabs[0]?.id || null);
}

async function persistTabAnalysis(tabId, data) {
  const stored = await chrome.storage.local.get(["analysisByTab", "trendByTab"]);
  const analysisByTab = { ...(stored.analysisByTab || {}) };
  const trendByTab = { ...(stored.trendByTab || {}) };

  analysisByTab[String(tabId)] = data;
  trendByTab[String(tabId)] = trendStore[tabId] || [];

  await chrome.storage.local.set({
    analysisByTab,
    trendByTab,
    latestTabId: tabId,
    lastAnalysis: data,
    lastTrend: trendStore[tabId] || []
  });
}

async function clearTabAnalysis(tabId) {
  const stored = await chrome.storage.local.get(["analysisByTab", "trendByTab", "latestTabId"]);
  const analysisByTab = { ...(stored.analysisByTab || {}) };
  const trendByTab = { ...(stored.trendByTab || {}) };

  delete analysisByTab[String(tabId)];
  delete trendByTab[String(tabId)];

  const nextPayload = {
    analysisByTab,
    trendByTab
  };

  if (stored.latestTabId === tabId) {
    nextPayload.latestTabId = null;
    nextPayload.lastAnalysis = null;
    nextPayload.lastTrend = [];
  }

  await chrome.storage.local.set(nextPayload);
}

chrome.runtime.onInstalled.addListener(() => {
  console.log('[TruthLens] Extension installed');
  chrome.storage.local.set({
    settings: {
      detectionEnabled: true,
      multiSource: true,
      includeNews: false,
      showHighlights: true,
      backendUrl: 'http://localhost:3001',
      thresholds: {
        low: 0.45,
        high: 0.72
      }
    }
  });
});

// Relay messages between content script and popup
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  const tabId = sender.tab?.id;

  if (msg.type === 'ANALYSIS_RESULT') {
    // Store result for this tab
    if (tabId) {
      analysisStore[tabId] = msg.data;
      // Track trend
      if (!trendStore[tabId]) trendStore[tabId] = [];
      trendStore[tabId].push({ ts: Date.now(), score: msg.data.overall_score });
      if (trendStore[tabId].length > 20) trendStore[tabId].shift();
      persistTabAnalysis(tabId, msg.data).catch(() => {});
    }

    console.log('[TruthLens] Backend response:', msg.data);
    // Update badge icon color based on trust score
    updateActionBadge(tabId, msg.data.overall_score);
    // Forward to popup if open
    chrome.runtime.sendMessage({ type: 'ANALYSIS_RESULT', data: msg.data, tabId }).catch(() => {});
  }

  if (msg.type === 'BACKEND_ERROR') {
    if (tabId) chrome.action.setBadgeText({ text: '!', tabId });
    chrome.runtime.sendMessage({ type: 'BACKEND_ERROR', error: msg.error }).catch(() => {});
  }

  if (msg.type === 'GET_LATEST_RESULT') {
    getActiveTabId().then((id) => {
      const liveData = id ? (analysisStore[id] || null) : null;
      const liveTrend = id ? (trendStore[id] || []) : [];

      if (liveData) {
        sendResponse({
          data: liveData,
          trend: liveTrend,
          tabId: id
        });
        return;
      }

      chrome.storage.local.get(['analysisByTab', 'trendByTab', 'lastAnalysis', 'lastTrend'], (stored) => {
        const analysisByTab = stored.analysisByTab || {};
        const trendByTab = stored.trendByTab || {};
        const tabKey = id != null ? String(id) : null;

        sendResponse({
          data: (tabKey && analysisByTab[tabKey]) || stored.lastAnalysis || null,
          trend: (tabKey && trendByTab[tabKey]) || stored.lastTrend || [],
          tabId: id
        });
      });
    });
    return true; // async
  }

  if (msg.type === 'REANALYZE_TAB') {
    chrome.tabs.query({ active: true, currentWindow: true }, tabs => {
      const id = tabs[0]?.id;
      if (id) {
        chrome.tabs.sendMessage(id, { type: 'REANALYZE' }).catch(() => {});
      }
      sendResponse({ ok: true });
    });
    return true;
  }

  if (msg.type === 'TOGGLE_HIGHLIGHTS') {
    chrome.tabs.query({ active: true, currentWindow: true }, tabs => {
      const id = tabs[0]?.id;
      if (id) {
        chrome.tabs.sendMessage(id, { type: 'TOGGLE_HIGHLIGHTS', show: msg.show }).catch(() => {});
      }
    });
    return false;
  }

  if (msg.type === 'SETTINGS_UPDATED') {
    chrome.tabs.query({ active: true, currentWindow: true }, tabs => {
      const id = tabs[0]?.id;
      if (id) {
        chrome.tabs.sendMessage(id, { type: 'SETTINGS_UPDATED', settings: msg.settings }).catch(() => {});
      }
    });
  }

  return false;
});

function updateActionBadge(tabId, score) {
  const pct = Math.round(score * 100);
  const text = pct + '%';
  const color = pct >= 70 ? '#22c55e' : pct >= 40 ? '#eab308' : '#ef4444';
  if (tabId) {
    chrome.action.setBadgeText({ text, tabId });
    chrome.action.setBadgeBackgroundColor({ color, tabId });
  }
}

// Clean up stored data when tab closes
chrome.tabs.onRemoved.addListener(tabId => {
  delete analysisStore[tabId];
  delete trendStore[tabId];
  clearTabAnalysis(tabId).catch(() => {});
});
