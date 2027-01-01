#!/usr/bin/env python3
"""Generate structural JSON Schemas from recorded and optional private live responses."""

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import pages  # noqa: E402

TYPES = {dict: "object", list: "array", str: "string", int: "integer", float: "number", bool: "boolean", type(None): "null"}
ALIASES = {"filtered": "search", "hidden": "applications", "applications-hidden-parsed": "applications-parsed"}
DYNAMIC_FIELDS = {"companyLogos", "trackingProperties", "segmentation", "me"}
REQUIRED = {
    "search": {"": {"offers"}, "offers[]": {"code", "title", "link"}},
    "offer-data": {"": {"code", "title", "canApply", "external"}},
    "recommended": {"": {"offers"}, "offers[]": {"code", "title", "link"}},
    "search-by-job-preferences": {"": {"offers"}, "offers[]": {"code", "title", "link"}},
    "cv-list": {"[]": {"cvCode", "title"}},
    "cv": {"": {"cvCode"}},
    "companies": {"": {"companies"}},
    "applications-parsed": {"": {"items", "next_page", "empty_message"}, "items[]": {"id", "title", "company", "statuses"}},
    "status-parsed": {"": {"events", "answers", "cv", "cover_letter"}},
    "questions-parsed": {"": {"offer_id", "questions", "consent_required"}, "questions[]": {"field", "prompt", "type"}},
    "alerts-parsed": {"": {"items", "count"}, "items[]": {"id", "name", "search_url"}},
    "cv-attachment": {"": {"id", "fileName"}},
    "download-cv": {"": {"file", "bytes"}},
    "cover-letter": {"": {"id", "name", "text"}},
    "cover-letters": {"[]": {"id", "name"}},
}


def infer(samples, required, path=""):
    schema = {"type": sorted({TYPES[type(value)] for value in samples})}
    objects = [value for value in samples if isinstance(value, dict)]
    if objects:
        values = defaultdict(list)
        for obj in objects:
            for key, value in obj.items():
                if key not in DYNAMIC_FIELDS and re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]{0,50}", key):
                    values[key].append(value)
        properties = {key: infer(value, required, ".".join(filter(None, (path, key))))
                      for key, value in values.items()}
        if properties:
            schema["properties"] = properties
        keys = sorted(key for key in required.get(path, set()) & properties.keys()
                      if all(obj.get(key) is not None for obj in objects))
        if keys:
            schema["required"] = keys
    items = [item for value in samples if isinstance(value, list) for item in value]
    if items:
        schema["items"] = infer(items, required, path + "[]")
    return schema


def recorded():
    endpoints = json.loads((ROOT / "endpoints.json").read_text())["endpoints"]
    commands = {Path(row["output_fixture"]).stem: row["command"] for row in endpoints if row.get("output_fixture")}
    for path in sorted((ROOT / "fixtures/commands").glob("*.json")):
        reply = json.loads(path.read_text())
        if reply.get("ok") and reply.get("outcome") == "ok":
            name = commands.get(path.stem, ALIASES.get(path.stem, path.stem))
            yield name, reply["data"]
            if name == "alerts":
                yield "alerts-parsed", pages.alerts(reply["data"])
            if name == "status":
                yield "status-parsed", pages.application_detail(reply["data"])
    for path in sorted((ROOT / "fixtures/offer-details/training").glob("*.json")):
        yield "offer-data", json.loads(path.read_text())
    for row in endpoints:
        if not row.get("fixture"):
            continue
        raw = json.loads((ROOT / row["fixture"]).read_text())
        if raw.get("kind") == "json_body" and "body" in raw and row.get("command"):
            yield row["command"], raw["body"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-dir", type=Path, help="Private directory of NAME.json CLI envelopes")
    args = parser.parse_args()
    samples = defaultdict(list)
    for name, data in recorded():
        samples[name].append(data)
    if args.live_dir:
        for path in sorted(args.live_dir.glob("*.json")):
            reply = json.loads(path.read_text())
            if reply.get("ok") and reply.get("outcome") == "ok" and path.stem not in {"doctor", "drift", "selftest"}:
                samples[path.stem].append(reply["data"])
    schemas = {name: infer(rows, REQUIRED.get(name, {})) for name, rows in samples.items()}
    for key in ("cv", "cover_letter", "notice", "company"):
        schemas["status-parsed"]["properties"][key]["type"] = ["null", "string"]
    routes = json.loads((ROOT / "endpoints.json").read_text())["endpoints"]
    for row in routes:
        name = row.get("command")
        if row.get("representation") in {"document", "redirect", "legacy_search"} and name in schemas:
            schemas[name]["type"] = ["object", "string"]
    print(json.dumps(schemas, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
