# TruthLens 2.0

TruthLens is a browser extension that reviews AI responses from ChatGPT, Claude, and Gemini and flags potential hallucinations with source-backed evidence, hybrid confidence scoring, and a friendlier product-style UI.

## What changed

- Python backend with modular verifier pipeline
- Hybrid scoring: semantic similarity, keyword overlap, entity consistency, and source agreement
- Multi-source evidence retrieval from Wikipedia, DuckDuckGo, and optionally News API
- Configurable confidence thresholds
- Richer extension UX with soft inline highlights, hover evidence, and a dashboard-style popup
- Better handling of streaming assistant responses with debounced re-checks and local caching

## Project structure

```text
TruthLens/
├── backend/
│   ├── app.py              # Python HTTP API on port 3001
│   ├── cache.py            # TTL cache
│   ├── config.py           # Runtime configuration
│   ├── models.py           # Response models
│   ├── scoring.py          # Hybrid confidence scoring
│   ├── sources.py          # Wikipedia/DDG/News fetchers
│   ├── verifier.py         # End-to-end sentence verification
│   └── requirements.txt    # Optional ML dependencies
├── background.js           # Extension background relay/state
├── content.js              # In-page detection, highlights, tooltip, mini dashboard
├── popup.html              # Popup / side panel dashboard
├── popup.js                # Popup logic and settings
├── styles.css              # In-page TruthLens styling
└── manifest.json
```

## Running the backend

The backend runs without third-party packages using the Python standard library.

```bash
python3 backend/app.py
```

Health check:

```bash
curl http://127.0.0.1:3001/health
```

Optional upgrades for stronger semantic similarity and NER:

```bash
pip install -r backend/requirements.txt
python -m spacy download en_core_web_sm
```

If `sentence-transformers` and `spaCy` are present, TruthLens automatically uses them. If not, it falls back to lexical similarity and regex-based entity extraction so the API still works.

## Loading the extension

1. Open `chrome://extensions/`
2. Enable Developer Mode
3. Click `Load unpacked`
4. Select the repository root folder
5. Open ChatGPT, Claude, or Gemini and let a response finish streaming

## API overview

### `POST /api/analyze`

Request body:

```json
{
  "text": "Albert Einstein won the 1921 Nobel Prize in Physics.",
  "multiSource": true,
  "includeNews": false,
  "thresholds": {
    "low": 0.45,
    "high": 0.72
  }
}
```

Response highlights:

- `sentences[].score`
- `sentences[].label`
- `sentences[].explanation`
- `sentences[].metrics`
- `sentences[].inconsistencies`
- `sentences[].evidence`
- `overall_score`
- `risk_level`

### `POST /api/correct`

Returns a best-effort corrected statement plus evidence snippets for low-confidence claims.

## Notes

- `NEWS_API_KEY` is optional. If set, the backend includes recent news evidence.
- Existing legacy Node artifacts inside `backend/` from the original version are no longer used by the app runtime.
- The current scoring stack is meaningfully stronger than the original cosine-only approach, but source retrieval quality still matters. Installing the optional ML dependencies gives the best results.
