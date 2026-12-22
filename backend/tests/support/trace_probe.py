"""Subprocess probe for tests/test_observability.py.

Runs a tiny LangGraph with tracing aimed at a LOCAL capture server and reports, as one JSON line, whether the canary
strings in its input/output left the process. No external network is used.
"""

import gzip
import json
import os
import sys
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import TypedDict

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
os.environ.update(APP_ENV="test", MOCK_MODE="true")

from langgraph.graph import END, StateGraph  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.observability.tracing import configure_tracing, trace_metadata  # noqa: E402

captured: list[bytes] = []


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        body = self.rfile.read(int(self.headers.get("content-length", 0)))
        encoding = self.headers.get("content-encoding", "")
        try:
            if encoding == "gzip":
                body = gzip.decompress(body)
            elif encoding == "deflate":
                body = zlib.decompress(body)
        except (OSError, zlib.error):
            pass
        captured.append(body)
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(b"{}")

    do_PATCH = do_POST

    def log_message(self, *args):
        pass


class State(TypedDict):
    text: str
    out: str


def node(state: State):
    return {"out": "REPLY-CANARY-" + state["text"][-3:]}


def main(mode: str) -> None:
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    settings = Settings(
        _env_file=None, langsmith_tracing=True, langsmith_api_key="fake-key",
        langsmith_endpoint=f"http://127.0.0.1:{server.server_address[1]}", tracing_include_content=(mode == "include"),
    )
    configure_tracing(settings)

    graph = StateGraph(State)
    graph.add_node("n", node)
    graph.set_entry_point("n")
    graph.add_edge("n", END)
    graph.compile().invoke(
        {"text": "COMPLAINT-CANARY-SECRET-123"},
        {"run_name": "probe", "tags": ["resolveai"], "metadata": trace_metadata("inv-1", True)},
    )
    try:
        from langchain_core.tracers.langchain import wait_for_all_tracers

        wait_for_all_tracers()
    except ImportError:
        pass
    time.sleep(1.5)
    blob = b"\n".join(captured)
    print(json.dumps({
        "requests": len(captured),
        "input_leaked": b"COMPLAINT-CANARY-SECRET-123" in blob,
        "output_leaked": b"REPLY-CANARY" in blob,
        "investigation_id_sent": b"inv-1" in blob,
    }))


if __name__ == "__main__":
    main(sys.argv[1])
