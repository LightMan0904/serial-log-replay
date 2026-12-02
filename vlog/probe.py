"""CLI probe for v0.2: full-line index + dynamic event counts."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter

from .eventdefs import load_profile, profile_for_path
from .parser import fmt_dev, fmt_pc
from .scan_v2 import scan_dynamic
from .source import LogSource, detect_record_state


def _jsonable(obj):
    if hasattr(obj, "__dataclass_fields__"):
        return {k: _jsonable(v) for k, v in obj.__dict__.items()}
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(x) for x in obj]
    if isinstance(obj, Counter):
        return dict(obj)
    return obj


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="VehicleLogLens v0.2 CLI probe")
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--profile", default="", help="event profile: profile_a / profile_b")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-wait", action="store_true")
    args = ap.parse_args(argv)
    for path in args.paths:
        if not os.path.exists(path):
            print(f"missing: {path}", file=sys.stderr)
            continue
        src = LogSource(path)
        state, reason = detect_record_state(src.probe, 0 if args.no_wait else 1.2)
        profile = args.profile or profile_for_path(path)
        defs, custom = load_profile(profile)
        t0 = time.time()
        result = scan_dynamic(src, defs)
        elapsed = time.time() - t0
        snap = result.snapshot
        print(
            f"file      : {os.path.basename(path)}  "
            f"({os.path.getsize(path)/1024/1024:.2f} MB, {state}: {reason})"
        )
        print(
            f"index     : {result.index.count:,} lines, {elapsed:.2f}s, "
            f"profile={profile}{' (custom)' if custom else ''}"
        )
        print(
            f"offset    : median {snap.get('offset_median_s',0):+d}s "
            f"(PC - device)"
        )
        for ev in snap.get("events", []):
            print(f"  {ev['title']:<24s} {ev['count']}")
        if args.json:
            print(json.dumps(_jsonable(snap), ensure_ascii=False, indent=1))
        print("-" * 80)
        src.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
