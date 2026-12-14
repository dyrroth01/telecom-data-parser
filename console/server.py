#!/usr/bin/env python3
"""
Read-only console for the Night Shift Handover.

Serves the built React console (console/static) and a JSON API on top of
output/processed.json. Standard library only (http.server + json), so there
is nothing to install and no Node runtime is needed.

Every JSON response carries "handover_ref": "NOC-1793", including errors.

Usage:
    python console/server.py                 # http://127.0.0.1:8000
    python console/server.py --port 8080
    python console/server.py --data output/processed.json
"""
from __future__ import annotations

import argparse
import json
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

CONSOLE_DIR = Path(__file__).resolve().parent
ROOT = CONSOLE_DIR.parent
STATIC_DIR = CONSOLE_DIR / "static"
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))

from pipeline import config  # noqa: E402  (after the path fix)

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
}


# ---------------------------------------------------------------- payloads
def summary(doc):
    return {
        "handover_ref": doc["handover_ref"],
        "generated_at": doc["generated_at"],
        "feed": doc["feed"],
        "pipeline": doc["pipeline"],
        "totals": doc["totals"],
    }


def incidents(doc):
    return {
        "handover_ref": doc["handover_ref"],
        "feed": doc["feed"],
        "counts": {
            "total": len(doc["incidents"]),
            "unplanned": sum(1 for i in doc["incidents"] if not i["planned"]),
            "planned": sum(1 for i in doc["incidents"] if i["planned"]),
        },
        "incidents": doc["incidents"],
    }


def timeline(doc):
    """One status string, one traffic/PRB/RRC series and a few numbers per cell.

    The Cell timeline view draws 480 rows x 576 intervals and its inspector
    reads the numbers under the pointer, so this payload is the only heavy
    one (about 5 MB, still one request to a local server).
    """
    gb = config.BYTES_PER_GB
    return {
        "handover_ref": doc["handover_ref"],
        "feed": doc["feed"],
        "maintenance": doc.get("maintenance", []),
        "cells": [{
            "cell_id": c["cell_id"],
            "site_id": c["site_id"],
            "vendor": c["vendor"],
            "band_mhz": c["band_mhz"],
            "cluster": c["cluster"],
            "status": c["status"],
            "decommissioned_at": c["decommissioned_at"],
            "status_code": c["status_code"],
            "vol_gb": [round(v / gb, 4) for v in c["vol"]],
            "prb": c["prb"],
            "rrc": c.get("rrc"),
            "avail": c.get("avail"),
            "total_gb": c["total_gb"],
            "down_intervals": c["down_intervals"],
            "missing_intervals": c["missing_intervals"],
        } for c in doc["cells"]],
    }


def sleeping(doc):
    return {
        "handover_ref": doc["handover_ref"],
        "feed": doc["feed"],
        "count": len({s["cell_id"] for s in doc["sleeping"]}),
        "runs": doc["sleeping"],
    }


API = {
    "/api/summary": summary,
    "/api/incidents": incidents,
    "/api/timeline": timeline,
    "/api/sleeping": sleeping,
}


class ConsoleHandler(BaseHTTPRequestHandler):
    doc = None            # set in main()
    ref = config.HANDOVER_REF

    # ------------------------------------------------------------ responses
    def _send(self, body: bytes, content_type: str, status=HTTPStatus.OK):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, payload: dict, status=HTTPStatus.OK):
        # every JSON document, including errors, names the handover
        payload.setdefault("handover_ref", self.ref)
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self._send(body, "application/json; charset=utf-8", status)

    def _static(self, name: str):
        path = (STATIC_DIR / name).resolve()
        if STATIC_DIR not in path.parents or not path.is_file():
            return self._json({"error": "not found", "path": self.path},
                              HTTPStatus.NOT_FOUND)
        self._send(path.read_bytes(),
                   CONTENT_TYPES.get(path.suffix, "application/octet-stream"))

    # ------------------------------------------------------------ routing
    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            return self._static("index.html")
        if not path.startswith("/api/"):
            # anything else is a built asset (app.js, style.css)
            return self._static(path.lstrip("/"))
        builder = API.get(path)
        if builder is not None:
            return self._json(builder(self.doc))
        self._json({"error": "unknown route", "path": path,
                    "routes": sorted(API) + ["/"]}, HTTPStatus.NOT_FOUND)

    do_HEAD = do_GET

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))


def main() -> None:
    ap = argparse.ArgumentParser(description="Night Shift Handover console")
    ap.add_argument("--data", default=str(config.PROCESSED_JSON),
                    help="processed document to serve")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args()

    with open(args.data, encoding="utf-8") as f:
        doc = json.load(f)
    ConsoleHandler.doc = doc
    ConsoleHandler.ref = doc.get("handover_ref", config.HANDOVER_REF)

    server = ThreadingHTTPServer((args.host, args.port), ConsoleHandler)
    print(f"console: http://{args.host}:{args.port}  "
          f"(handover {ConsoleHandler.ref}, data {args.data})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
