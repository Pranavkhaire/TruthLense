"""TruthLens Python backend entrypoint.

The service intentionally uses the Python standard library so it can run in
constrained environments. If optional ML dependencies are installed, the same
API automatically upgrades to use SentenceTransformers and spaCy.
"""

from __future__ import annotations

import json
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Dict
from urllib.parse import urlparse

from config import CONFIG
from verifier import Verifier


VERIFIER = Verifier(CONFIG)


def json_response(handler: BaseHTTPRequestHandler, status: int, payload: Dict[str, object]) -> None:
    body = json.dumps(payload).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Access-Control-Allow-Headers", "Content-Type")
    handler.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
    handler.end_headers()
    handler.wfile.write(body)


class TruthLensHandler(BaseHTTPRequestHandler):
    server_version = "TruthLensPython/2.0"

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/health":
            json_response(
                self,
                200,
                {
                    "status": "ok",
                    "version": "2.0.0",
                    "service": "TruthLens Python API",
                    "semantic_model": CONFIG.embedding_model,
                    "spacy_model": CONFIG.spacy_model,
                },
            )
            return

        if path == "/api/stats":
            json_response(
                self,
                200,
                {
                    "cache_size": VERIFIER.analysis_cache.size() + VERIFIER.source_fetcher.cache.size(),
                    "host": CONFIG.host,
                    "port": CONFIG.port,
                    "max_workers": CONFIG.max_workers,
                },
            )
            return

        json_response(self, 404, {"error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(content_length).decode("utf-8") if content_length else "{}"
            payload = json.loads(raw_body or "{}")
        except json.JSONDecodeError:
            json_response(self, 400, {"error": "Invalid JSON payload"})
            return

        try:
            if path == "/api/analyze":
                text = payload.get("text", "")
                if not isinstance(text, str) or not text.strip():
                    json_response(self, 400, {"error": "text is required"})
                    return

                result = VERIFIER.analyze_text(text, payload)
                json_response(self, 200, result)
                return

            if path == "/api/correct":
                text = payload.get("text", "")
                if not isinstance(text, str) or not text.strip():
                    json_response(self, 400, {"error": "text is required"})
                    return

                result = VERIFIER.correction_for_text(text)
                json_response(self, 200, result)
                return

            json_response(self, 404, {"error": "Not found"})
        except ValueError as exc:
            json_response(self, 400, {"error": str(exc)})
        except Exception as exc:  # pragma: no cover - defensive API boundary
            traceback.print_exc()
            json_response(self, 500, {"error": str(exc)})

    def log_message(self, format: str, *args) -> None:
        return


def serve() -> None:
    server = ThreadingHTTPServer((CONFIG.host, CONFIG.port), TruthLensHandler)
    print(
        "\n╔══════════════════════════════════════╗\n"
        "║     TruthLens Python Backend        ║\n"
        f"║     Running on {CONFIG.host}:{CONFIG.port:<14}║\n"
        "╚══════════════════════════════════════╝\n"
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    serve()
