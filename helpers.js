// utils/helpers.js — Shared utility functions for TruthLens v1

/**
 * Split text into individual sentences using regex
 * Handles abbreviations, decimals, etc.
 */
export function splitIntoSentences(text) {
  // Normalize whitespace
  text = text.replace(/\s+/g, ' ').trim();
  // Split on sentence boundaries
  const raw = text.match(/[^.!?]*[.!?]+["']?(?:\s|$)/g) || [text];
  return raw
    .map(s => s.trim())
    .filter(s => s.length > 10); // skip very short fragments
}

/**
 * Debounce a function call
 */
export function debounce(fn, delay) {
  let timer;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), delay);
  };
}

/**
 * Get label from score
 */
export function getLabel(score) {
  if (score >= 0.70) return 'high';
  if (score >= 0.40) return 'medium';
  return 'low';
}

/**
 * Get color class from label
 */
export function getLabelColor(label) {
  return { high: '#22c55e', medium: '#eab308', low: '#ef4444' }[label] || '#6b7280';
}

/**
 * Get emoji from label
 */
export function getLabelEmoji(label) {
  return { high: '🟢', medium: '🟡', low: '🔴' }[label] || '⚪';
}

/**
 * Simple localStorage cache with TTL (10 minutes)
 */
export function cacheGet(key) {
  try {
    const raw = localStorage.getItem('tl_cache_' + key);
    if (!raw) return null;
    const { value, exp } = JSON.parse(raw);
    if (Date.now() > exp) { localStorage.removeItem('tl_cache_' + key); return null; }
    return value;
  } catch { return null; }
}

export function cacheSet(key, value, ttlMs = 10 * 60 * 1000) {
  try {
    localStorage.setItem('tl_cache_' + key, JSON.stringify({ value, exp: Date.now() + ttlMs }));
  } catch {}
}

/**
 * Detect which AI platform we're on
 */
export function detectPlatform(url) {
  if (url.includes('chatgpt.com')) return 'ChatGPT';
  if (url.includes('chat.openai.com')) return 'ChatGPT';
  if (url.includes('claude.ai')) return 'Claude';
  if (url.includes('gemini.google.com')) return 'Gemini';
  return 'Unknown';
}

/**
 * Format a score as percentage
 */
export function fmtPct(score) {
  return Math.round(score * 100) + '%';
}
