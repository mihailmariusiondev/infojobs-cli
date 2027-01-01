"""Exercise the task reads using only identifiers returned by earlier reads."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory


def task_reads(run, check_questions, directory):
    def argument(command, data, args, reason):
        return run(command, *args) if data else run(command, reason=reason)

    search = run("search", "angular")
    offers = (search or {}).get("offers", [])
    first = next(iter(offers), None)
    reason = "search returned no offers" if search is not None else "search failed"
    argument("offer", first, [first["link"]] if first else [], reason)
    argument("offer-data", first, [first["code"]] if first else [], reason)
    check_questions(offers, reason)
    run("recommended")
    run("search-by-job-preferences")
    applications = run("applications", "--parsed")
    first = next(iter((applications or {}).get("items", [])), None)
    argument("status", first, [first["id"], "--parsed"] if first else [],
             "no applications" if applications is not None else "applications failed")
    run("application-summary")
    alerts = run("alerts", "--parsed")
    first = next(iter((alerts or {}).get("items", [])), None)
    argument("alert-offers", first, [first["id"]] if first else [],
             "no saved alerts" if alerts is not None else "alerts failed")
    run("recent-searches")
    run("new-offers")
    cvs = run("cv-list")
    argument("cv", cvs, ["--code", cvs[0]["cvCode"]] if cvs else [],
             "no CVs" if cvs is not None else "cv-list failed")
    attachment = run("cv-attachment")
    argument("download-cv", attachment, ["--out", str(directory / "cv.pdf")],
             "no CV attachment" if attachment is not None else "cv-attachment failed")
    run("cv-viewers")
    letters = run("cover-letters")
    argument("cover-letter", letters, [str(letters[0]["id"])] if letters else [],
             "no cover letters" if letters is not None else "cover-letters failed")
    run("companies", "ACME")
    run("account-settings")
    run("doctor")
    run("drift")


def fixture_reply(root, argv, endpoints):
    command = argv[0]
    if command in {"doctor", "drift"}:
        return None
    if "--parsed" in argv:
        path = root / "fixtures" / "commands" / f"{command}-parsed.json"
    else:
        route = next(row for row in endpoints if row.get("command") == command)
        path = root / route["output_fixture"] if route.get("output_fixture") else None
    if path and path.is_file():
        return json.loads(path.read_text())
    if command == "alerts":
        return None  # Its checked HTML fixture is parsed by the real parser.
    return {"ok": False, "error": {"code": "no recorded response"}}


def results(root, endpoints, live, invoke, parse_alerts, validated):
    rows = []
    stopped = False

    def read(command, *args):
        fixture = fixture_reply(root, (command, *args), endpoints) if not live else None
        if fixture:
            if not fixture["ok"]:
                return {**fixture, "exit_code": None}
            return validated(command, "--parsed" in args, fixture["data"])
        if not live and command == "alerts":
            html = json.loads((root / "fixtures/commands/saved-searches.json").read_text())["data"]
            return validated(command, True, parse_alerts(html))
        return invoke(command, *args)

    def record(command, result):
        nonlocal stopped
        if result["ok"]:
            rows.append({"command": command, "status": "ok", "reason": "" if live else "offline"})
            return result["data"]
        stopped = result["exit_code"] == 5
        error = result["error"]["code"]
        empty = error in {"no_cv_attachment", "no_job_preferences"}  # a normal account without that data
        row = {"command": command, "status": "n.a." if empty or result["exit_code"] is None else "fail", "reason": error}
        if error == "drift":
            row.update(command=result["data"]["command"], field=result["data"]["field"])
        rows.append(row)
        return {} if empty else None

    def run(command, *args, reason=None):
        if stopped or reason:
            reason = "stopped after a service block" if stopped else reason
            rows.append({"command": command, "status": "fail" if stopped or str(reason).endswith("failed") else "n.a.", "reason": reason})
            return None
        return record(command, read(command, *args))

    def check_questions(offers, reason):
        if stopped or not offers:
            run("questions", reason=reason)
            return
        saw_empty = False
        for code in dict.fromkeys(offer["code"] for offer in offers):
            result = read("questions", code, "--parsed")
            if result["ok"] and not result["data"]["questions"]:
                saw_empty = True
                continue
            if result["exit_code"] == 2 and result["error"]["code"] in {
                "offer_already_applied", "offer_closed", "offer_not_open_to_application",
            }:
                continue
            record("questions", result)
            return
        reason = ("no screening questions on discovered offers" if saw_empty
                  else "no discovered offer has an accessible application form")
        run("questions", reason=reason)

    with TemporaryDirectory(prefix="infojobs-selftest-") as directory:
        task_reads(run, check_questions, Path(directory))
    return {"live": live, "rows": rows}
