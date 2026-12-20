#!/usr/bin/env python3
"""Print the user task or recorded removal decision for every command."""
import argparse
import ast
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
START, END = "<!-- cli-help:start -->", "<!-- cli-help:end -->"
TASK_DESCRIPTIONS = {
    "alert-create": "Preview creating an alert from the last legacy search.",
    "alert-delete": "Preview deleting an alert by id.",
    "alert-rename": "Preview renaming an alert by id.",
    "application-hide": "Preview hiding an application from the candidate list.",
    "doctor": "Check local setup; --live also checks the signed-in session with one read.",
    "auth": "Import, check or drop the cookie file of the HTTP transport.",
    "selftest": "Exercise the task reads offline or through the signed-in browser.",
    "drift": "Check recorded fixtures or compare public assets with their pinned copies.",
}
DELETED = {
    "segmentation": (
        "a", "Recorded GET /webapp/segmentation returned page ad and analytics context "
        "(ads_name_page and es_sch_adobe_is_enabled); it offered no account control.",
    ),
    "home-recommendations": ("b", "Same request and JSON response as recommended."),
    "saved-searches": ("b", "Same request and HTML response as alerts without --parsed."),
    "search-offers-for-alert": ("b", "Same request, native query options and JSON response as alert-offers."),
    "last-searches": ("b", "Same request and JSON response as recent-searches."),
    "searches-new-offers": ("b", "Same request and JSON response as new-offers."),
    "search-companies": ("b", "The sole query key q maps to companies NAME; same request and JSON response."),
}


def update_readme(write):
    path = ROOT / "README.md"
    original = path.read_text()
    before, _, remaining = original.partition(START)
    _, marker, after = remaining.partition(END)
    if not marker:
        raise SystemExit("README help markers are missing")
    env = {**os.environ, "COLUMNS": "120", "NO_COLOR": "1"}
    help_blocks = []
    for argv in (["--help"], ["api", "--help"]):
        help_text = subprocess.check_output([sys.executable, ROOT / "infojobs", *argv], env=env, text=True)
        help_text = "\n".join(line.rstrip() for line in help_text.splitlines()).rstrip()
        help_blocks.append(f"<details>\n<summary>infojobs {' '.join(argv)}</summary>\n\n```text\n{help_text}\n```\n\n</details>")
    expected = before + START + "\n\n" + "\n\n".join(help_blocks) + "\n\n" + END + after
    if write:
        path.write_text(expected)
    elif original != expected:
        raise SystemExit("README help has drifted. Run scripts/command-inventory.py --write.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Check README help against the CLI")
    mode.add_argument("--write", action="store_true", help="Regenerate README help from the CLI")
    args = parser.parse_args()
    if args.check or args.write:
        update_readme(args.write)
        return
    source = ast.parse((ROOT / "infojobs").read_text())
    task_groups = next(ast.literal_eval(node.value) for node in source.body
                       if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
                       and node.targets[0].id == "TASKS")
    tasks = {name for names in task_groups.values() for name in names}
    routes = json.loads((ROOT / "endpoints.json").read_text())["endpoints"]
    route_tasks = {row["command"]: row["feature"] for row in routes if row.get("command")}
    descriptions = route_tasks | TASK_DESCRIPTIONS
    advanced = route_tasks.keys() - tasks
    for name in sorted(tasks):
        print(f"KEEP task {name} | {descriptions[name]}")
    for name in sorted(advanced):
        print(f"KEEP api {name} | {descriptions[name]}")
    print("KEEP layer api | Find advanced commands and run the retained endpoint operations.")
    assert not set(DELETED) & (tasks | advanced)
    for name, (category, evidence) in sorted(DELETED.items()):
        print(f"DELETE {category} {name} | {evidence}")
    counts = Counter(category for category, _ in DELETED.values())
    print(f"Summary: KEEP {len(tasks)} task, {len(advanced)} api, 1 layer; "
          f"DELETE a={counts['a']}, b={counts['b']}, c={counts['c']}")


if __name__ == "__main__":
    main()
