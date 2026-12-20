"""Validate InfoJobs reads with the subset of JSON Schema emitted by scripts/read-schemas.py."""

import json
from pathlib import Path

SCHEMAS = json.loads(Path(__file__).with_name("read-schemas.json").read_text())
TYPES = {dict: "object", list: "array", str: "string", int: "integer", float: "number", bool: "boolean", type(None): "null"}


def differences(schema, data, path="$", optional=False):
    if optional and data is None:
        yield path, optional, "null optional field"
        return
    if optional and isinstance(data, (str, list, dict)) and not data:
        yield path, optional, "empty optional field"
        return
    expected = schema.get("type")
    actual = TYPES[type(data)]
    if expected and actual not in expected and not (actual == "integer" and "number" in expected):
        yield path, optional, "unexpected type"
        return
    if isinstance(data, dict):
        required = schema.get("required", [])
        for key, child in schema.get("properties", {}).items():
            field = f"{path}.{key}"
            if key in data:
                yield from differences(child, data[key], field, optional or key not in required)
            elif key in required:
                yield field, optional, "missing required field"
            else:
                yield field, True, "missing optional field"
    elif isinstance(data, list) and "items" in schema:
        for index, item in enumerate(data):
            yield from differences(schema["items"], item, f"{path}[{index}]", optional)
