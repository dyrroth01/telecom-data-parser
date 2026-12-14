"""
Quick sanity checks on output/processed.json (not a unit test suite).

Run:  python tools/check_output.py
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    path = ROOT / "output" / "processed.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    print(f"file size: {path.stat().st_size/1e6:.1f} MB")
    print(f"handover_ref: {doc['handover_ref']}")
    print(f"totals: {json.dumps(doc['totals'], indent=None)}")
    print(f"pipeline: {json.dumps(doc['pipeline'])}")

    cells = doc["cells"]
    print(f"cells: {len(cells)}, statuses per cell: "
          f"{Counter(len(c['status_code']) for c in cells)}")
    codes = Counter()
    for c in cells:
        codes.update(c["status_code"])
    print(f"status code totals: {dict(codes)}")
    bad = [c["cell_id"] for c in cells
           if c["vendor"] == "CHARLIE" and any(p is not None and p > 100 for p in c["prb"])]
    print(f"CHARLIE cells with prb > 100 after scaling: {len(bad)}")
    zeros = sum(1 for c in cells for p in c["prb"] if p is None)
    print(f"null prb entries: {zeros}")

    inc = doc["incidents"]
    print(f"\nincidents: {len(inc)} (planned {sum(1 for i in inc if i['planned'])})")
    print(f"{'site':8s} {'start':20s} {'end':20s} {'min':>4s} {'cells':5s} "
          f"{'class':10s} tickets")
    for i in inc:
        print(f"{i['site_id']:8s} {i['start']:20s} {i['end']:20s} "
              f"{i['duration_minutes']:4d} {i['cell_count']:5d} "
              f"{i['classification']:10s} {[m['ticket'] for m in i['maintenance']]}")


if __name__ == "__main__":
    main()
