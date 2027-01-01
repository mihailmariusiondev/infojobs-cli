"""Offline suite: pytest-socket blocks the network (pyproject addopts); the socket layer (http_send) is replaced by a recorder."""
import importlib.machinery
import importlib.util
import json
import os
import re
import signal
import socket
import sys
import types
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import cli_session.jar
import cli_session.pacing
import cli_session.session
import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures"
SENT = "ZZID"


@pytest.fixture(name="cli")
def cli_fixture(tmp_path, monkeypatch):
    """A fresh CLI with fresh pages/transport modules, runtime files in tmp, a cookie file, and a recording fake socket layer."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run")); (tmp_path / "run").mkdir()
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))  # never the real user config
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))  # nor the real cookie file
    for name in ("INFOJOBS_PROFILE", "INFOJOBS_EMAIL", "INFOJOBS_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.syspath_prepend(str(ROOT))
    for name in ("transport", "pages"):
        sys.modules.pop(name, None)
    spec = importlib.util.spec_from_loader("infojobs_under_test", importlib.machinery.SourceFileLoader("infojobs_under_test", str(ROOT / "infojobs")))
    assert spec and spec.loader
    m: Any = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    t = m.transport
    t.save_jar([{"name": "IJS", "value": "fake-ij", "domain": ".www.infojobs.net", "path": "/", "secure": True, "expires": -1}])
    m.calls, m.reply = [], lambda url, post: {"status": 200, "kind": "basic", "body": "{}", "retryAfter": None, "challenge": False}

    def send(jar, method, url, headers, body=None, **_):
        """The socket layer: `m.reply(url, has_body)` answers with the dict shape the tests were written in."""
        m.calls.append((url, body is not None))
        result = m.reply(url, body is not None)
        if result.get("error") == "fetch_failed" and not result.get("networkStatus"):
            raise OSError("network down")
        status = result.get("networkStatus") or result["status"]
        headers = {k: v for k, v in (("retry-after", result.get("retryAfter")), ("location", result.get("location")),
                                     ("cf-mitigated", "challenge" if result.get("challenge") else None)) if v}
        text = result.get("body") or ""
        charset = re.search(r"<meta[^>]*charset=[\"']?([\w-]+)", text[:8192]) if isinstance(text, str) else None
        return status, headers, text.encode(charset.group(1) if charset else "utf-8") if isinstance(text, str) else text

    monkeypatch.setattr(cli_session.session, "send", send)
    monkeypatch.setattr(cli_session.jar, "chrome_cookies", lambda *a, **k: [])  # never the host's real Chrome profile
    monkeypatch.setattr(cli_session.pacing, "time", types.SimpleNamespace(sleep=lambda s: None, time=__import__("time").time))
    m.resumed, m.resume_session = [], t.resume_session  # a lapsed session would follow the OAuth redirects: record instead
    monkeypatch.setattr(t, "resume_session", m.resumed.append)
    monkeypatch.setattr(t, "time", types.SimpleNamespace(sleep=lambda s: None, time=__import__("time").time))
    return m


SENT_CV = "00000000-0000-0000-0000-000000000000"


def run(m, capsys, monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["infojobs", *argv])
    try:
        code = m.main()
    except SystemExit as exc:  # argparse usage errors leave through the parser
        code = exc.code
    return code, json.loads(capsys.readouterr().out)


def routes():
    return json.loads((ROOT / "endpoints.json").read_text())["endpoints"]


def test_generic_write_previews_are_offline(cli, capsys, monkeypatch, tmp_path):
    fields = tmp_path / "fields.json"; fields.write_text("{}")
    previews = [r for r in routes() if r.get("representation") == "request_preview"]
    assert len(previews) > 15
    for r in previews:
        argv = [r["command"], *[SENT for _ in re.findall(r"\{([A-Za-z]+)\}", r["path"])]]
        argv += [x for q in r.get("required_query", []) for x in ("--query", f"{q}={SENT}")]
        if r["method"] in {"POST", "PUT"} and r["fields"]:
            argv += ["--fields-file", str(fields)]
        code, env = run(cli, capsys, monkeypatch, *argv)
        assert code == 0 and env["ok"] and env["data"]["dry_run"] is True, (r["command"], env)
    assert cli.calls == []


def root_parser(cli, monkeypatch):
    import argparse
    seen = []
    with monkeypatch.context() as patch:
        patch.setattr(argparse.ArgumentParser, "parse_args", lambda self, *a, **k: seen.append(self) or (_ for _ in ()).throw(SystemExit(0)))
        patch.setattr(sys, "argv", ["infojobs", "doctor"])
        with pytest.raises(SystemExit):
            cli.main()
    return seen[0]


def executing_writes(cli, monkeypatch, tmp_path):
    """Every command with an execute flag (--send/--commit), from the real parser, with placeholder required arguments."""
    import argparse
    (tmp_path / "text").write_text("synthetic CV text"); (tmp_path / "fields.json").write_text('{"name": "Bea"}')
    placeholder = {"id": "0123456789abcdef0123456789abcd", "text_file": str(tmp_path / "text"), "fields_file": str(tmp_path / "fields.json")}
    subs = next(a for a in root_parser(cli, monkeypatch)._actions if isinstance(a, argparse._SubParsersAction))
    found = []
    for name, sub in subs.choices.items():
        if not {"--send", "--commit"} & set(sub._option_string_actions):
            continue
        argv = [name]
        for action in sub._actions:
            value = action.choices[0] if action.choices else placeholder.get(action.dest, SENT)
            if not action.option_strings:
                argv.append(value)
            elif action.required:
                argv += [action.option_strings[0], value]
        found.append(argv)
    return found


# Synthetic CV edit pages, so the CV and profile previews reach their execute-flag gate instead of failing before it.
EDIT_FORMS = {
    "text-cv-data": '<form method="post" action="/candidate/cv/cv-edit/text-cv-run.xhtml"><textarea name="textCvData">old</textarea>'
                    '<input name="codeCV" value="c"><input name="xsrfa" value="x"></form>',
    "personal-data": '<form method="post" enctype="multipart/form-data" action="/candidate/cv/cv-edit/personal-data-run.xhtml">'
                     '<select name="provincias"><option value="1" selected>P</option></select><input name="poblacion" value="t">'
                     '<input name="name" value="Ana"><input name="codeCV" value="c"><input name="xsrfa" value="x"><input name="photoFile" value="0"></form>',
}

OFFER = "0123456789abcdef0123456789abcd"
# Synthetic open offer and its application form (no screening questions, no consent gate), so apply reaches its --send gate.
OFFER_STATE = json.dumps({"code": OFFER, "canApply": True, "external": False, "candidate": {"applied": False}})
APPLY_FORM_HTML = ('<form method="post" action="/candidate/application/apply.xhtml"><input name="id_oferta" value="%s">'
                   '<input name="personalCvId" value=""><input name="personalCvCount" value="0">'
                   '<input type="radio" name="opcionCarta" value="nocarta" checked><input name="xsrfa" value="x"></form>' % OFFER)


FORM_COMMANDS = {
    "apply": (APPLY_FORM_HTML, "id_oferta", OFFER),
    "cv-update": (EDIT_FORMS["text-cv-data"], "textCvData", "synthetic CV text"),
    "profile-update": (EDIT_FORMS["personal-data"], "name", "Bea"),
}


def block_connections(cli, monkeypatch):
    attempts = []

    def refuse(*args, **kwargs):
        attempts.append("connection")
        raise AssertionError("offline command attempted a socket or CDP connection")

    for name in ("create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, name, refuse)
    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, refuse)
    monkeypatch.setattr(cli_session.session, "send", refuse)
    return attempts


@pytest.mark.parametrize("form_file", [False, True], ids=["last-form", "form-file"])
@pytest.mark.parametrize("dry_run", [False, True], ids=["default", "dry-run"])
@pytest.mark.parametrize("command", FORM_COMMANDS)
def test_form_previews_make_zero_connections(cli, capsys, monkeypatch, tmp_path, command, dry_run, form_file):
    html, key, value = FORM_COMMANDS[command]
    argv = next(argv for argv in executing_writes(cli, monkeypatch, tmp_path) if argv[0] == command)
    if form_file:
        path = tmp_path / "saved.json"
        argv += ["--form-file", str(path)]
    else:
        path = tmp_path / "state" / "infojobs-cli" / "forms" / (command + ".json")
        path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"html": html}))
    if dry_run:
        argv.append("--dry-run")
    attempts = block_connections(cli, monkeypatch)
    code, env = run(cli, capsys, monkeypatch, "--json", *argv)
    assert (code, env["schema_version"], env["outcome"]) == (0, 2, "preview")
    assert dict(env["data"]["fields"])[key] == value
    assert dict(env["data"]["fields"])["xsrfa"] == "<redacted>"
    assert env["data"]["form_file"] == str(path)
    assert attempts == [] and cli.calls == []


@pytest.mark.parametrize("command", FORM_COMMANDS)
def test_missing_form_never_reads_the_site(cli, capsys, monkeypatch, tmp_path, command):
    argv = next(argv for argv in executing_writes(cli, monkeypatch, tmp_path) if argv[0] == command)
    attempts = block_connections(cli, monkeypatch)
    code, env = run(cli, capsys, monkeypatch, *argv)
    assert (code, env["error"]["code"]) == (2, "saved_form_missing")
    assert "--live-form" in env["error"]["next_step"] and attempts == []


def mock_forms(cli, command):
    html, _, changed = FORM_COMMANDS[command]

    def reply(url, post):
        written = any(is_post for _, is_post in cli.calls)
        if url.endswith("/3/personal-cv"):
            body = '{"id":"synthetic-attachment","fileName":"sample.pdf"}'
        elif "/offer-searcher/offer/" in url:
            body = OFFER_STATE.replace('"applied": false', '"applied": true') if written else OFFER_STATE
        elif post:
            body = "{}"
        else:
            body = html
            if written and command == "cv-update":
                body = html.replace(">old<", ">" + changed + "<")
            if written and command == "profile-update":
                body = html.replace('value="Ana"', f'value="{changed}"')
        return {"status": 200, "kind": "basic", "body": body, "retryAfter": None, "challenge": False}

    cli.reply = reply


@pytest.mark.parametrize("command", FORM_COMMANDS)
def test_live_form_saves_a_private_snapshot_without_writing(cli, capsys, monkeypatch, tmp_path, command):
    argv = next(argv for argv in executing_writes(cli, monkeypatch, tmp_path) if argv[0] == command)
    if command == "apply":
        argv[argv.index("profile")] = "attachment"
    else:
        argv += ["--code", "c"]
    mock_forms(cli, command)
    code, env = run(cli, capsys, monkeypatch, *argv, "--live-form", "--dry-run")
    assert (code, env["outcome"]) == (0, "preview")
    assert cli.calls and not any(post for _, post in cli.calls)
    path = Path(env["data"]["form_file"])
    assert path.stat().st_mode & 0o777 == 0o600
    assert 'value="x"' not in json.loads(path.read_text())["html"]
    if command == "apply":
        assert dict(env["data"]["fields"])["personalCvId"] == "synthetic-attachment"
    attempts = block_connections(cli, monkeypatch)
    assert run(cli, capsys, monkeypatch, *argv) == (0, env)
    assert attempts == []
    wrong_argv = [OFFER.replace("0", "1", 1) if word == OFFER else word for word in argv]
    if command != "apply":
        wrong_argv[-1] = "other"
    code, env = run(cli, capsys, monkeypatch, *wrong_argv)
    assert (code, env["error"]["code"]) == (
        (2, "saved_form_offer_mismatch") if command == "apply" else (2, "saved_form_cv_mismatch")
    )
    assert attempts == []


@pytest.mark.parametrize("command", FORM_COMMANDS)
def test_execute_flags_alone_allow_one_write(cli, capsys, monkeypatch, tmp_path, command):
    assert {argv[0] for argv in executing_writes(cli, monkeypatch, tmp_path)} == FORM_COMMANDS.keys()
    argv = next(argv for argv in executing_writes(cli, monkeypatch, tmp_path) if argv[0] == command)
    if command == "apply":
        answers = tmp_path / "answers.json"
        answers.write_text("{}")
        argv += ["--answers-file", str(answers)]
        flag, path = "--send", cli.APPLY_POST
    else:
        argv += ["--code", "c"]
        flag, path = "--commit", cli.CV_UPDATE if command == "cv-update" else cli.PROFILE_UPDATE
    mock_forms(cli, command)
    for extra in (["--live-form"], ["--form-file", "offline.json"], ["--dry-run"]):
        code, env = run(cli, capsys, monkeypatch, *argv, flag, *extra)
        assert (code, env["outcome"]) == (2, "usage") and cli.calls == []
    code, env = run(cli, capsys, monkeypatch, *argv, flag)
    assert (code, env["outcome"], env["data"]["verified"]) == (0, "ok", True)
    assert [url for url, post in cli.calls if post] == [cli.ORIGIN + path]


def test_cv_update_commit_verifies_although_the_site_trims_the_text_end(cli, capsys, monkeypatch, tmp_path):
    argv = next(a for a in executing_writes(cli, monkeypatch, tmp_path) if a[0] == "cv-update")
    (tmp_path / "text").write_text("synthetic CV text\n")  # the site stores it without the final newline
    mock_forms(cli, "cv-update")
    code, env = run(cli, capsys, monkeypatch, *argv, "--code", "c", "--commit")
    assert (code, env["outcome"], env["data"]["verified"]) == (0, "ok", True)


@pytest.mark.parametrize("answer,reason", [({"status": 403}, "blocked"), ({"status": 429}, "rate_limited"), ({"challenge": True}, "challenge"),
                                           ({"body": "<html><title>No podemos identificar tu navegador</title></html>"}, "bot_wall"), ({"status": 456}, "bot_wall"), ({"status": 503}, None)])
@pytest.mark.parametrize("command", FORM_COMMANDS)
def test_a_write_the_site_refuses_may_have_landed_exit_6_and_is_sent_once(cli, capsys, monkeypatch, tmp_path, command, answer, reason):
    argv = [*next(a for a in executing_writes(cli, monkeypatch, tmp_path) if a[0] == command), "--confirm"]
    if command == "apply":
        (tmp_path / "answers.json").write_text("{}")
        argv += ["--answers-file", str(tmp_path / "answers.json")]
    else:
        argv += ["--code", "c"]
    html = FORM_COMMANDS[command][0]
    cli.reply = lambda url, post: {"status": 200, "kind": "basic", **(answer if post else {"body": '{"id": "x"}' if url.endswith("/3/personal-cv") else OFFER_STATE if "/offer/" in url else html})}
    code, env = run(cli, capsys, monkeypatch, *argv)
    error = env["error"]
    assert (code, env["exit_code"], env["outcome"], error["code"], error["write_happened"], error["retryable"]) == (6, 6, "unconfirmed", "upstream", "unknown", False)
    assert ("infojobs offer-data" if command == "apply" else "infojobs cv --code") in error["next_step"] and "cool-down" in error["next_step"]
    assert sum(post for _, post in cli.calls) == 1 and (reason is None or error["message"] == reason)


def test_a_refused_application_is_unknown_also_after_its_consent_landed(cli):
    cli.transport.WRITES.update({cli.CONSENT_ACCEPT: "landed", cli.APPLY_POST: "sent"})
    env = cli.envelope(5, failure={"code": "blocked"}, command="apply")
    assert env["exit_code"] == 6 and env["error"]["write_happened"] == "unknown" and env["error"]["write_stages"][cli.CONSENT_ACCEPT] == "landed"


def test_a_write_that_never_left_keeps_its_own_exit_code(cli, capsys, monkeypatch, tmp_path):
    (tmp_path / "f.json").write_text("{}")
    argv = ["delete-cv-experience", "cur-1", "exp-1", "--confirm"]
    cli.transport.pacer().halt("challenge")  # a cool-down that was already running
    code, env = run(cli, capsys, monkeypatch, *argv)
    assert (code, env["error"]["code"], env["error"]["write_happened"], cli.calls) == (5, "retry_after", False, [])
    cli.transport.pacer().path.unlink()
    cli.transport.jar_file().unlink()  # no session and no password
    code, env = run(cli, capsys, monkeypatch, *argv)
    assert (code, env["error"]["code"], env["error"]["write_happened"], cli.calls) == (3, "login_required", False, [])
    monkeypatch.setattr("cli_session.installed.INSTALLS", tmp_path)  # a copy that is not installed is refused before it connects
    cli.transport.save_jar([{"name": "IJS", "value": "fake-ij", "domain": ".www.infojobs.net", "path": "/", "secure": True, "expires": -1}])
    code, env = run(cli, capsys, monkeypatch, *argv)
    assert (code, env["error"]["write_happened"], cli.calls) == (1, False, [])


@pytest.mark.parametrize("stop", ["interrupt", "sigterm", "bug"])
def test_a_write_cut_short_by_anything_still_ends_in_the_exit_6_envelope(cli, capsys, monkeypatch, stop):
    def cut(url, post):
        if stop == "sigterm":
            os.kill(os.getpid(), signal.SIGTERM)
        raise KeyboardInterrupt if stop != "bug" else AttributeError("unexpected")
    old = signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(RuntimeError("nobody turned SIGTERM into an envelope")))
    try:
        cli.reply = cut
        code, env = run(cli, capsys, monkeypatch, "delete-cv-experience", "cur-1", "exp-1", "--confirm")
        assert (code, env["outcome"], env["error"]["write_happened"], len(cli.calls)) == (6, "unconfirmed", "unknown", 1) and "infojobs cv-experiences" in env["error"]["next_step"]
        cli.transport.WRITES.clear()  # each real run is a new process
        code, env = run(cli, capsys, monkeypatch, "cv-list")
        assert (code, env["error"]["write_happened"]) == (1, False) and (stop == "bug" or env["error"]["code"] == "interrupted")
    finally:
        signal.signal(signal.SIGTERM, old)


def test_the_endpoint_offer_lists_say_whether_they_are_cut_too(cli, capsys, monkeypatch):
    for following, argv, cursor in ((3, ["search-by-id", "9", "--cursor", "2"], "3"), (3, ["alert-offers", "9", "--cursor", "2"], "3"), ("token", ["search-by-job-preferences"], None)):
        cli.reply = lambda *_, following=following: {"status": 200, "kind": "basic", "body": json.dumps({"offers": [], "navigation": {"next": following}})}
        data = run(cli, capsys, monkeypatch, *argv)[1]["data"]
        assert (data["truncated"], data["next_cursor"]) == (True, cursor) and ("--cursor" not in argv or "page=2" in cli.calls[-1][0]), argv
        cli.reply = lambda *_: {"status": 200, "kind": "basic", "body": '{"offers": [], "navigation": {}}'}
        data = run(cli, capsys, monkeypatch, *argv)[1]["data"]
        assert (data["truncated"], data["next_cursor"]) == (False, None), argv


def test_lists_always_say_whether_they_are_cut_and_where_they_go_on(cli, capsys, monkeypatch):
    for following, argv, sent in ((3, ["search", "angular", "--cursor", "2"], "page=2"), (None, ["search", "angular"], "page=1")):
        cli.reply = lambda *_, following=following: {"status": 200, "kind": "basic", "body": json.dumps({"offers": [], "navigation": {"next": following} if following else {}})}
        data = run(cli, capsys, monkeypatch, *argv)[1]["data"]
        assert sent in cli.calls[-1][0] and data["truncated"] is bool(following) and data["next_cursor"] == (following and str(following))
    cli.reply = lambda *_: {"status": 200, "kind": "basic", "body": '[{"cvCode": "c", "title": "t"}]'}
    env = run(cli, capsys, monkeypatch, "cv-list")[1]
    assert isinstance(env["data"], list) and env["truncated"] is False and env["next_cursor"] is None  # a list stays a list


def test_success_envelope_from_offline_doctor(cli, capsys, monkeypatch):
    code, env = run(cli, capsys, monkeypatch, "doctor")
    assert code == 0 and env["ok"] and env["outcome"] == "ok" and env["schema_version"] == 2 and env["error"] is None
    assert set(env["data"]["exit_codes"]) == {"0", "1", "2", "3", "4", "5", "6"} and cli.calls == []
    assert env["data"]["next_command"] == "infojobs doctor --live"


def test_usage_error_envelope(cli, capsys, monkeypatch):
    code, env = run(cli, capsys, monkeypatch, "--json", "no-such-command")
    assert code == 2 and env["outcome"] == "usage"
    assert set(env["error"]) >= {"code", "message", "retryable", "write_happened", "next_step"}


@pytest.mark.parametrize("argv, word, fix", [
    (["doctr"], "doctr", "Did you mean `infojobs doctor`?"),
    (["doctor", "--liev"], "--liev", "Did you mean `infojobs doctor --live`?"),
    (["doctor", "--zzz"], "--zzz", "Run `infojobs doctor --help`."),
])
def test_usage_errors_name_the_fix(cli, capsys, monkeypatch, argv, word, fix):
    code, env = run(cli, capsys, monkeypatch, *argv)
    assert code == 2 and word in env["error"]["message"] and env["error"]["next_step"] == fix and cli.calls == []


@pytest.mark.parametrize("argv", [["apply", "123", "--cv", "profile", "--sen"], ["cv-update", "--text-file", "x", "--com"],
                                  ["profile-update", "--fields-file", "x", "--conf"]])
def test_abbreviated_flags_rejected(cli, capsys, monkeypatch, argv):
    code, env = run(cli, capsys, monkeypatch, *argv)
    assert code == 2 and env["error"]["code"] == "usage" and cli.calls == []


def test_waiting_room_redirect_is_blocked_and_durable(cli, capsys, monkeypatch, tmp_path):
    cli.reply = lambda url, post: {"status": 0, "kind": "opaqueredirect", "networkStatus": 302, "location": "https://infojobs.queue-fair.net/wait", "body": ""}
    code, env = run(cli, capsys, monkeypatch, "doctor", "--live")
    assert (code, env["outcome"], env["error"]["code"]) == (5, "blocked", "queue_fair")
    assert (tmp_path / "state/infojobs-cli/rate").exists()


def test_live_doctor_reports_a_logged_out_session_as_login_required(cli, capsys, monkeypatch):
    def logged_out(_args):
        raise cli.Failure("login_required", 3)
    monkeypatch.setattr(cli, "cv_list", logged_out)
    code, env = run(cli, capsys, monkeypatch, "doctor", "--live")
    assert (code, env["error"]["code"], env["data"]["live"]["session"]) == (3, "login_required", False)
    assert "Sign in" in env["error"]["next_step"]


def test_drift_live_reports_changed_bundle_bytes(cli, capsys, monkeypatch):
    import io
    bundles = cli.INVENTORY["bundles"]
    text = " ".join(lit for b in bundles for lit in b["literals"]).encode()  # every literal present, bytes differ from the pinned hash

    class Opener:
        def open(self, request, timeout):
            return io.BytesIO(text)
    monkeypatch.setattr(cli, "build_opener", lambda *a: Opener())
    monkeypatch.setattr(cli.transport, "time", types.SimpleNamespace(sleep=lambda s: None, time=__import__("time").time))
    monkeypatch.setattr(cli, "time", types.SimpleNamespace(sleep=lambda s: None, time=__import__("time").time))
    code, env = run(cli, capsys, monkeypatch, "drift", "--live")
    assert (code, env["error"]["code"]) == (1, "drift_detected")
    assert all(b["same_bytes"] is False and b["missing_literals"] == [] for b in env["data"]["bundles"])


def test_blocked_halts_and_stores_cooldown(cli, capsys, monkeypatch, tmp_path):
    cli.reply = lambda url, post: {"status": 429, "kind": "basic", "body": "", "retryAfter": "120", "challenge": False}
    code, env = run(cli, capsys, monkeypatch, "cv-list")
    # The cool-down survives a reboot: it lives in XDG_STATE_HOME, never in the wiped XDG_RUNTIME_DIR.
    assert code == 5 and env["outcome"] == "blocked" and (tmp_path / "state/infojobs-cli/rate").exists()
    assert list((tmp_path / "run").iterdir()) == []
    sent = len(cli.calls)
    code, env = run(cli, capsys, monkeypatch, "cv-list")
    assert code == 5 and len(cli.calls) == sent  # the cool-down stops the next command before it sends


def test_upstream_error(cli, capsys, monkeypatch):
    cli.reply = lambda url, post: {"status": 500, "kind": "basic", "body": "boom", "retryAfter": None, "challenge": False}
    code, env = run(cli, capsys, monkeypatch, "cv-list")
    assert code == 4 and env["outcome"] == "upstream" and env["error"]["write_happened"] is False


def body(name):
    data = json.loads((FIXTURES / name).read_text(encoding="utf-8"))["body"]
    return data if isinstance(data, str) else json.dumps(data)


def test_search_on_fixture(cli, capsys, monkeypatch):
    cli.reply = lambda url, post: {"status": 200, "kind": "basic", "body": body("search.json"), "retryAfter": None, "challenge": False}
    code, env = run(cli, capsys, monkeypatch, "search", "angular")
    assert code == 0 and isinstance(env["data"], dict) and "offers" in env["data"]


def test_applications_parser_on_fixture(cli, capsys, monkeypatch):
    html = (Path(__file__).resolve().parent / "fixtures" / "applications.html").read_text(encoding="utf-8")  # synthetic: the captured page is redacted past parsing
    cli.reply = lambda url, post: {"status": 200, "kind": "basic", "body": html, "retryAfter": None, "challenge": False}
    code, env = run(cli, capsys, monkeypatch, "applications", "--parsed")
    assert code == 0 and env["data"]["next_page"] == 2 and env["data"]["truncated"] is True and env["data"]["next_cursor"] == "2"
    assert env["data"]["items"] == [{"id": "synthetic-1", "title": "Desarrollador de ejemplo", "company": "Empresa Ejemplo", "updated": "Hace 2d", "statuses": ["Inscrito", "CV leído"]}]


def test_alerts_parser_on_fixture(cli, capsys, monkeypatch):
    cli.reply = lambda url, post: {"status": 200, "kind": "basic", "body": body("saved-searches.json"), "retryAfter": None, "challenge": False}
    code, env = run(cli, capsys, monkeypatch, "alerts", "--parsed")
    assert code == 0 and env["data"]["count"] == len(env["data"]["items"]) > 0
    assert env["data"]["items"][0] == {"id": "1001", "name": "Museos y archivos", "created": "10/02/2025", "search_url": "/jobsearch/search-results/list.xhtml"}


def test_status_parser_on_fixture(cli, capsys, monkeypatch):
    cli.reply = lambda url, post: {"status": 200, "kind": "basic", "body": body("status.json"), "retryAfter": None, "challenge": False}
    code, env = run(cli, capsys, monkeypatch, "status", SENT, "--parsed")
    assert code == 0 and isinstance(env["data"], dict), env


def test_candidate_fixtures_share_the_same_fictional_profile(cli):
    def recorded(command):
        return json.loads((FIXTURES / "commands" / f"{command}.json").read_text())["data"]

    cv = recorded("cv")
    person = cv["personalData"]
    assert (person["firstName"], person["lastName"], person["email"]) == (
        "Alex", "Example", "alex@example.invalid",
    )
    assert recorded("cv-list")[0]["cvCode"] == cv["cvCode"]
    profile = cli.pages.personal_form(cli.pages.form(recorded("personal-data-form"), cli.PROFILE_UPDATE))
    assert (profile["name"], profile["surname1"], profile["codeCV"]) == ("Alex", "Example", cv["cvCode"])
    assert recorded("download-cv")["bytes"] == (FIXTURES / "cv-file.redacted.pdf").stat().st_size

    apps = cli.pages.applications(recorded("applications"))
    detail = cli.pages.application_detail(recorded("status"))
    assert apps == recorded("applications-parsed")
    assert apps["items"][0]["id"] == "synthetic-1"
    assert detail == recorded("status-parsed")
    assert (detail["title"], detail["company"]) == (apps["items"][0]["title"], apps["items"][0]["company"])
    assert cli.pages.applications(recorded("hidden")) == recorded("applications-hidden-parsed")


def test_synthetic_application_form_previews_without_network(cli, capsys, monkeypatch, tmp_path):
    parsed = json.loads((FIXTURES / "commands/questions-parsed.json").read_text())["data"]
    form_file = tmp_path / "application.json"
    form_file.write_text(json.dumps({"html": body("questions.json")}))
    answers = {
        row["field"]: row["options"][0]["value"] if row["type"] == "choice" else "Visita de ejemplo."
        for row in parsed["questions"]
    }
    answers_file = tmp_path / "answers.json"
    answers_file.write_text(json.dumps(answers))
    code, result = run(cli, capsys, monkeypatch, "apply", parsed["offer_id"], "--cv", "profile",
                       "--answers-file", str(answers_file), "--form-file", str(form_file))
    assert (code, result["outcome"], cli.calls) == (0, "preview", [])
    assert answers.items() <= dict(result["data"]["fields"]).items()


def test_application_sends_the_chosen_cv_or_the_preselected_one(cli, capsys, monkeypatch, tmp_path):
    choice = '<select name="sCodigoCv"><option value="cv-main">Main</option><option value="cv-second">Second</option></select>' \
             '<select name="preg_9"><option value="a">A</option></select></form>'
    form_file = tmp_path / "application.json"
    form_file.write_text(json.dumps({"html": APPLY_FORM_HTML.replace("</form>", choice)}))
    argv = ["apply", OFFER, "--cv", "profile", "--form-file", str(form_file)]
    for extra, sent in ([], "cv-main"), (["--cv-code", "cv-second"], "cv-second"):
        code, result = run(cli, capsys, monkeypatch, *argv, *extra)
        assert code == 0 and [v for k, v in result["data"]["fields"] if k == "sCodigoCv"] == [sent] == [result["data"]["cv"]["code"]]
        assert "preg_9" not in dict(result["data"]["fields"])  # any other list is never answered silently
    code, result = run(cli, capsys, monkeypatch, *argv, "--cv-code", "cv-other")
    assert (code, result["error"]["code"]) == (2, "cv_code_not_in_application_form")
    form_file.write_text(json.dumps({"html": APPLY_FORM_HTML}))  # one CV: no list in the form
    assert run(cli, capsys, monkeypatch, *argv, "--cv-code", "cv-second")[0] == 2
    code, result = run(cli, capsys, monkeypatch, *argv)
    assert code == 0 and result["data"]["cv"]["code"] is None


def test_drift_offline_checks_fixtures(cli, capsys, monkeypatch):
    code, env = run(cli, capsys, monkeypatch, "drift")
    assert code == 0 and env["ok"] and cli.calls == []


def test_every_command_has_help(cli, capsys, monkeypatch):
    monkeypatch.setenv("COLUMNS", "120")
    import argparse
    subs = next(a for a in root_parser(cli, monkeypatch)._actions if isinstance(a, argparse._SubParsersAction))
    assert len(subs.choices) > 100
    for name, parser in subs.choices.items():
        assert parser.description and parser.description in " ".join(parser.format_help().split()), name
    for name in ("alert-create", "create-alert"):
        assert "--confirm" not in subs.choices[name]._option_string_actions


def help_text(cli, capsys, monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["infojobs", *argv])
    try:
        code = cli.main()
    except SystemExit as exc:
        code = exc.code
    return code, capsys.readouterr().out


def test_top_help_lists_only_task_commands_and_api_lists_the_rest(cli, capsys, monkeypatch):
    code, top = help_text(cli, capsys, monkeypatch, "--help")
    tasks = [n for group in cli.TASKS.values() for n in group]
    listed = re.findall(r"^  ([a-z][a-z-]*)\b", top, re.M)
    assert code == 0 and listed == tasks and 20 <= len(tasks) <= 40
    assert "infojobs api --help" in top and "cv-suggestions" not in top
    code, api = help_text(cli, capsys, monkeypatch, "api", "--help")
    endpoints = re.findall(r"^  ([a-z][a-z-]*) ", api, re.M)
    assert code == 0 and "cv-suggestions" in endpoints and not set(endpoints) & set(tasks)
    assert set(endpoints) | set(tasks) == {r["command"] for r in routes() if "representation" in r} | set(tasks)


@pytest.mark.parametrize("argv,url", [
    (["recommended"], "/webapp/candidate/offers/2/home-recommendations"),
    (["alerts"], "/candidate/saved-searches/list.xhtml"),
    (["alert-offers", "123"], "/webapp/offers/alerts/123/search"),
    (["recent-searches"], "/webapp/offers/search/last-searches"),
    (["new-offers"], "/1/offer-search/candidate/searches/summary-new-offers"),
    (["companies", "acme"], "/webapp/companies/search?q=acme"),
    (["offer-data", "i0123456789abcdef0123456789abcd"], "/webapp/3/offer-searcher/offer/0123456789abcdef0123456789abcd"),
    (["api", "alerts"], "/candidate/saved-searches/list.xhtml"),
])
def test_task_reads_call_their_route(cli, capsys, monkeypatch, argv, url):
    response = {"recommended": {"offers": []}, "recent-searches": [], "companies": {"companies": []},
                "offer-data": json.loads(OFFER_STATE) | {"title": "Sample"}}
    if argv[0] in response:
        cli.reply = lambda url, post: {"status": 200, "kind": "basic", "body": json.dumps(response[argv[0]]),
                                       "retryAfter": None, "challenge": False}
    code, env = run(cli, capsys, monkeypatch, *argv)
    assert code == 0 and len(cli.calls) == 1 and cli.calls[0][0].endswith(url) and not cli.calls[0][1], (argv, cli.calls, env)


@pytest.mark.parametrize("argv,expected", [
    (["alert-delete", "77"], {"method": "GET", "url": "https://www.infojobs.net/candidate/saved-searches/delete-alert.xhtml?idAlert=77"}),
    (["application-hide", "abc"], {"method": "GET", "url": "https://www.infojobs.net/candidate/applications/hide-inscripcion.xhtml?id_public=abc"}),
    (["alert-rename", "77", "Angular remoto"], {"method": "POST", "body": "idAlerta=77&textAlerta=Angular+remoto"}),
    (["alert-create"], {"method": "POST", "url": "https://www.infojobs.net/jobsearch/search-results/create-alert.xhtml", "body": "zeroResults=false"}),
    (["delete-cover-letter", "9"], {"method": "DELETE"}),
])
def test_task_writes_are_offline_previews(cli, capsys, monkeypatch, argv, expected):
    code, env = run(cli, capsys, monkeypatch, *argv)
    assert code == 0 and env["outcome"] == "preview" and env["data"]["dry_run"] is True
    assert expected.items() <= env["data"].items() and cli.calls == []


@pytest.mark.filterwarnings("ignore::UserWarning")
def test_network_is_blocked():
    import socket
    with pytest.raises(Exception, match="(?i)socket"):
        socket.create_connection(("192.0.2.1", 443), timeout=1)


def test_settings_env_then_config_file_then_default(tmp_path, monkeypatch):
    (tmp_path / "infojobs-cli").mkdir()
    (tmp_path / "infojobs-cli/config").write_text('# comment\nINFOJOBS_SAMPLE="from-file"\nINFOJOBS_OTHER=from-file\n')
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("INFOJOBS_OTHER", raising=False)
    monkeypatch.setenv("INFOJOBS_SAMPLE", "from-env")
    monkeypatch.syspath_prepend(str(ROOT))

    def load():
        sys.modules.pop("transport", None)
        import transport
        return transport
    t = load()
    assert (t.setting("INFOJOBS_OTHER"), t.setting("INFOJOBS_SAMPLE")) == ("from-file", "from-env")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "none"))
    assert load().setting("INFOJOBS_OTHER", "default") == "default"
    sys.modules.pop("transport", None)


def test_eval_tasks_expect_real_commands(cli, monkeypatch):
    """Every expected answer in tests/fixtures/command-tasks.jsonl names a real command and carries no execute flag."""
    import argparse
    import shlex
    subs = next(a for a in root_parser(cli, monkeypatch)._actions if isinstance(a, argparse._SubParsersAction))
    tasks = [json.loads(line) for line in (ROOT / "tests/fixtures/command-tasks.jsonl").read_text().splitlines() if line.strip()]
    assert 20 <= sum(t["expect"] != "uncovered" and not t.get("held_out") for t in tasks) <= 50 and len({t["id"] for t in tasks}) == len(tasks)
    for task in tasks:
        if task["expect"] == "uncovered":  # a real task no command does yet; the eval lists it instead of scoring it
            continue
        for pattern in task["expect"]:
            words = shlex.split(pattern)
            assert words[0] in subs.choices and not {"--send", "--commit"} & set(words), (task["id"], pattern)


def test_gateway_renews_before_expiry_and_only_retries_one_401(cli, monkeypatch):
    import base64

    t = cli.transport
    payload = base64.urlsafe_b64encode(b'{"iat": 100, "exp": 400}').decode().rstrip("=")
    token = "e30." + payload + ".signature"
    monkeypatch.setattr(t, "time", types.SimpleNamespace(time=lambda: 198))
    monkeypatch.setattr(t, "_access_token", ("near-expiry", 203))
    calls = []

    def request_once(path, *, origin=t.ORIGIN, bearer=None, **kwargs):
        calls.append((path, origin, bearer))
        if path == t.AUTH_REFRESH:
            return json.dumps({"token": token})
        return "[]"

    monkeypatch.setattr(t, "request_once", request_once)
    assert t.token_timestamps(token) == (100, 400)
    assert t.request("/private", origin=t.GATEWAY) == "[]"
    assert t.request("/private", origin=t.GATEWAY) == "[]"
    assert calls == [(t.AUTH_REFRESH, t.ORIGIN, None), ("/private", t.GATEWAY, token),
                     ("/private", t.GATEWAY, token)]

    def denied(path, **kwargs):
        if path == t.AUTH_REFRESH:
            return request_once(path, **kwargs)
        calls.append(path)
        raise t.Failure("auth_or_challenge", 3, http=401)

    calls.clear()
    monkeypatch.setattr(t, "request_once", denied)
    with pytest.raises(t.Failure, match="auth_or_challenge"):
        t.request("/private", origin=t.GATEWAY)
    assert calls == ["/private", (t.AUTH_REFRESH, t.ORIGIN, None), "/private"]


@pytest.mark.parametrize("reply,exit_code,error,step", [
    ({"status": 401}, 3, "auth_or_challenge", "Sign in"),
    ({"status": 403}, 5, "blocked", "cool-down"),  # a bare 403 is not a verified challenge
    ({"status": 200, "body": "<title>Just a moment...</title>"}, 5, "challenge", "cool-down"),
    ({"status": 200, "body": "<title>Access Denied</title>"}, 5, "blocked", "cool-down"),
    ({"status": 429, "retryAfter": "120"}, 5, "rate_limited", "infojobs doctor"),
    ({"status": 200, "challenge": True}, 5, "challenge", "cool-down"),
    ({"error": "fetch_failed"}, 3, "fetch_failed", "connection"),
    ({"status": 0, "kind": "opaqueredirect", "networkStatus": 302, "location": "/login.xhtml"},
     3, "login_required", "Sign in"),
    ({"status": 0, "kind": "opaqueredirect", "networkStatus": 302,
      "location": "https://infojobs.queue-fair.net/lavelada"}, 5, "queue_fair", "cool-down"),
    ({"status": 200, "body": "<html>unexpected</html>"}, 4, "drift", "named field"),
])
def test_read_error_next_steps(cli, capsys, monkeypatch, reply, exit_code, error, step):
    cli.reply = lambda *_: {"status": 200, "kind": "basic", "body": "", "challenge": False, **reply}
    code, env = run(cli, capsys, monkeypatch, "cv-list")
    assert (code, env["error"]["code"], env["error"]["write_happened"]) == (exit_code, error, False)
    assert step in env["error"]["next_step"]
    if code == 5:
        sent = len(cli.calls)
        pause = run(cli, capsys, monkeypatch, "doctor")[1]["data"]["state"]["cooldown_seconds_left"]
        assert pause > 0
        assert run(cli, capsys, monkeypatch, "cv-list")[0] == 5
        assert len(cli.calls) == sent


AUTHORIZE = "https://accounts.infojobs.net/oauth/user/authorize?client_id=empleo_ij&response_type=code"
BOUNCE = {"status": 0, "kind": "opaqueredirect", "networkStatus": 302, "location": AUTHORIZE}


@pytest.mark.parametrize("command,lapsed", [
    ("applications", BOUNCE),  # 302 to the OAuth authorize URL
    ("application-summary", {"status": 401}),  # the /webapp JSON API answers 401
])
def test_lapsed_site_cookies_resume_the_session_once(cli, capsys, monkeypatch, command, lapsed):
    cli.reply = lambda *_: {"status": 200, "kind": "basic", "body": "<html></html>" if command == "applications" else "{}",
                            "challenge": False, **(lapsed if not cli.resumed else {})}
    code, env = run(cli, capsys, monkeypatch, command)
    assert (code, env["ok"], cli.resumed) == (0, True, [AUTHORIZE])
    assert len(cli.calls) == 2  # bounced read, retry


@pytest.mark.parametrize("command,lapsed,error", [("applications", BOUNCE, "login_required"),
                                                  ("application-summary", {"status": 401}, "auth_or_challenge")])
def test_still_bounced_after_resume_asks_for_sign_in(cli, capsys, monkeypatch, command, lapsed, error):
    cli.reply = lambda *_: {"status": 200, "kind": "basic", "body": "", "challenge": False, **lapsed}
    code, env = run(cli, capsys, monkeypatch, command)
    assert (code, env["error"]["code"], len(cli.resumed)) == (3, error, 1)
    assert "Sign in" in env["error"]["next_step"]


def test_schema_replay_and_required_field_mutations(cli):
    import copy
    import runpy

    recorded = runpy.run_path(str(ROOT / "scripts/read-schemas.py"))["recorded"]
    schema = cli.read_schema
    checked = mutated = 0
    sampled = set()

    def required_fields(shape, data, path="$"):
        if isinstance(data, dict):
            for key in shape.get("required", []):
                child = shape["properties"][key]
                yield data, key, f"{path}.{key}", child
                yield from required_fields(child, data[key], f"{path}.{key}")
        elif isinstance(data, list) and "items" in shape:
            for index, item in enumerate(data):
                yield from required_fields(shape["items"], item, f"{path}[{index}]")

    for name, payload in recorded():
        shape = schema.SCHEMAS[name]
        assert not [field for field, optional, _ in schema.differences(shape, payload) if not optional], name
        checked += 1
        data = copy.deepcopy(payload)
        command, parsed, _ = name.partition("-parsed")
        for obj, key, field, child in list(required_fields(shape, data)):
            sampled.add((name, json.dumps(payload, sort_keys=True)))
            old = obj.pop(key)
            for reason in ("missing required field", "unexpected type"):
                reply = cli.validate_read(command, bool(parsed), data)
                assert (reply["exit_code"], reply["outcome"], reply["data"]) == (
                    4, "drift", {"command": command, "field": field, "reason": reason},
                ), name
                obj[key] = [] if "array" not in child["type"] else False
                mutated += 1
            obj[key] = old
    print(f"{checked} replayed, {len(sampled)} distinct responses sampled, {mutated} required-field mutations detected")
    assert checked >= 100 and len(sampled) >= 20


@pytest.mark.parametrize("field,value", [
    ("companyInfo.heroImageUrl", "https://x/y.jpg"),
    ("residentIn", {"id": 1, "value": "x"}),
    ("staffInCharge", "Dept"),
    ("department", None),
    ("salary", None),
    ("teleworking", None),
    ("minimumStudies.detail", "Grado"),
    ("companyInfo.review", None),
])
def test_offer_data_r5_variants(cli, capsys, monkeypatch, field, value):
    data = json.loads((FIXTURES / "commands/offer-data.json").read_text())["data"]
    parent, _, key = field.rpartition(".")
    (data[parent] if parent else data)[key] = value
    cli.reply = lambda *_: {"status": 200, "kind": "basic", "body": json.dumps(data), "challenge": False}
    code, reply = run(cli, capsys, monkeypatch, "offer-data", OFFER)
    assert code == 0 and reply["data"] == data
    assert {warning["field"]: warning["reason"] for warning in reply["warnings"]}[f"$.{field}"] == (
        "null optional field" if value is None else "unexpected type"
    )


@pytest.mark.parametrize("path", sorted((FIXTURES / "offer-details/holdout").glob("*.json")), ids=lambda path: path.stem)
def test_offer_data_real_holdout(cli, capsys, monkeypatch, path):
    data = json.loads(path.read_text())
    cli.reply = lambda *_: {"status": 200, "kind": "basic", "body": json.dumps(data), "challenge": False}
    code, reply = run(cli, capsys, monkeypatch, "offer-data", data["code"])
    assert code == 0 and reply["data"] == data


def test_optional_fields_warn_by_default(cli, capsys, monkeypatch):
    data = {"offers": [], "navigation": 123, "search": {}, "newField": {"id": 1}}
    cli.reply = lambda *_: {"status": 200, "kind": "basic", "body": json.dumps(data), "challenge": False}
    for flags in ([], ["--soft-drift"]):
        code, reply = run(cli, capsys, monkeypatch, "search", "angular", *flags)
        assert code == 0 and reply["data"] == {**data, "truncated": False, "next_cursor": None}
        warnings = {warning["field"]: warning["reason"] for warning in reply["warnings"]}
        assert warnings["$.navigation"] == "unexpected type"
        assert warnings["$.search"] == "empty optional field"
        assert warnings["$.aggregation"] == "missing optional field"
        assert "$.newField" not in warnings
    data.pop("offers")
    code, reply = run(cli, capsys, monkeypatch, "search", "angular", "--soft-drift")
    assert (code, reply["outcome"], reply["data"]["field"]) == (4, "drift", "$.offers")


@pytest.mark.parametrize("flags", [[], ["--json"]], ids=["table", "json"])
def test_selftest_drift_names_command_and_field(cli, capsys, monkeypatch, flags):
    original = cli.selftest.fixture_reply

    def fixture_reply(root, argv, endpoints):
        reply = original(root, argv, endpoints)
        if argv[0] == "offer-data":
            reply["data"].pop("title")
        return reply

    monkeypatch.setattr(cli.selftest, "fixture_reply", fixture_reply)
    monkeypatch.setattr(sys, "argv", ["infojobs", "selftest", *flags])
    assert cli.main() == 1
    out, err = capsys.readouterr()
    row = next(row for row in json.loads(out)["data"]["rows"] if row["command"] == "offer-data")
    assert row == {"command": "offer-data", "status": "fail", "reason": "drift", "field": "$.title"}
    if flags:
        assert not err
    else:
        assert re.search(r"offer-data +fail +drift \(\$\.title\)", err)


def test_selftest_offline_dispatches_only_read_tasks(cli, capsys, monkeypatch):
    code, result = run(cli, capsys, monkeypatch, "selftest", "--json")
    rows = {row["command"]: row["status"] for row in result["data"]["rows"]}
    assert code == 0 and len(rows) == 24 and not cli.calls
    assert {name for name, status in rows.items() if status == "n.a."} == {"new-offers"}


@pytest.mark.parametrize("case, expected", [
    ("later", {"status": "ok", "reason": ""}),
    ("closed-first", {"status": "ok", "reason": ""}),
    ("empty", {"status": "n.a.", "reason": "no screening questions on discovered offers"}),
    ("missing-form", {"status": "fail", "reason": "drift", "field": "$.applicationForm"}),
    ("wrong-offer", {"status": "fail", "reason": "drift", "field": "$.applicationForm.id_oferta"}),
    ("missing-controls", {"status": "fail", "reason": "drift", "field": "$.questions"}),
    ("blocked", {"status": "fail", "reason": "rate_limited"}),
])
def test_selftest_questions_replays_recorded_forms(cli, case, expected):
    empty = (ROOT / "tests/fixtures/questions-empty.html").read_text().replace("OFFER_ID", OFFER)
    other = "a" * 30
    recorded = json.loads((FIXTURES / "questions.json").read_text())["body"]
    page = cli.pages.soup(recorded)
    page.select_one('input[name="id_oferta"]')["value"] = other
    if case == "missing-form":
        empty = empty.replace("/candidate/application/apply.xhtml", "/changed")
    if case == "wrong-offer":
        page.select_one('input[name="id_oferta"]')["value"] = OFFER
    if case == "missing-controls":
        for fieldset in page.select("#myForm fieldset"):
            fieldset.decompose()
    forms = {OFFER: empty, other: str(page)}
    attempted = []
    parsed = []

    def reply(url, post):
        assert not post
        status = 200
        parts = urlsplit(url)
        if parts.path == cli.APPLY_FORM:
            ident = parse_qs(parts.query)["id_oferta"][0]
            attempted.append(ident)
            body = forms[ident]
            if case == "blocked":
                status = 429
        else:
            ident = parts.path.rsplit("/", 1)[1]
            assert ident in forms
            state = {**json.loads(OFFER_STATE), "code": ident}
            if case == "closed-first" and ident == OFFER:
                state["canApply"] = False
            body = json.dumps(state)
        return {"status": status, "kind": "basic", "body": body, "challenge": False}

    def invoke(command, *args):
        if command == "search":
            codes = [OFFER] if case == "empty" else [OFFER, other, "b" * 30]
            return cli.envelope(0, {"offers": [{"code": code, "link": "/sample/offer/of-i" + code} for code in codes]})
        if command == "questions":
            result = cli.invoke(types.SimpleNamespace(
                command=command, action=cli.questions, id=args[0], parsed=True,
                search_id="", page=1, sort_by="RELEVANCE",
            ))
            parsed.append(result)
            return result
        data = {"offer-data": json.loads(OFFER_STATE), "applications": {"items": []}, "alerts": {"items": []}}
        return cli.envelope(0, data.get(command))

    cli.reply = reply
    result = cli.selftest.results(ROOT, routes(), True, invoke, cli.pages.alerts, cli.validate_read)
    rows = [row for row in result["rows"] if row["command"] == "questions"]
    assert rows == [{"command": "questions", **expected}]
    if case == "closed-first":
        assert attempted == [other] and parsed[0]["error"]["code"] == "offer_closed"
    elif case in {"empty", "missing-form", "blocked"}:
        assert attempted == [OFFER]
    else:
        assert attempted == [OFFER, other]
    if case in {"later", "empty", "wrong-offer", "missing-controls"}:
        assert parsed[0]["exit_code"] == 0 and parsed[0]["data"]["questions"] == []
    if case in {"later", "closed-first"}:
        assert len(parsed[-1]["data"]["questions"]) == 3
    elif case == "blocked":
        assert parsed[-1]["exit_code"] == 5
        assert all(row["reason"] == "stopped after a service block" for row in result["rows"][4:])
    elif case != "empty":
        assert parsed[-1]["exit_code"] == 4


def test_selftest_live_does_not_fail_an_account_without_cv_file_or_job_preferences(cli):
    empty = {"cv-attachment": "no_cv_attachment", "search-by-job-preferences": "no_job_preferences"}
    invoke = lambda command, *args: cli.envelope(4, failure={"code": empty[command]}) if command in empty else cli.envelope(0, {})
    result = cli.selftest.results(ROOT, routes(), True, invoke, cli.pages.alerts, cli.validate_read)
    rows = {row["command"]: (row["status"], row["reason"]) for row in result["rows"]}
    assert {command: rows[command] for command in (*empty, "download-cv")} == {
        **{command: ("n.a.", code) for command, code in empty.items()}, "download-cv": ("n.a.", "no CV attachment")}


def test_missing_command_is_a_usage_error(cli, capsys, monkeypatch):
    code, env = run(cli, capsys, monkeypatch, "--json")
    assert code == 2 and env["error"]["code"] == "usage"


def test_conflicting_form_modes_are_usage_errors(cli, capsys, monkeypatch):
    code, env = run(cli, capsys, monkeypatch, "profile-update", "--fields-file", "unused.json", "--form-file", "saved.json", "--live-form")
    assert code == 2 and env["error"]["code"] == "usage" and cli.calls == []


@pytest.mark.parametrize("status,happened", [(200, True), (304, "unknown"), (503, "unknown")])
def test_write_receipt_states_never_retry(cli, status, happened):
    t = cli.transport
    cli.reply = lambda *_: {"status": status, "kind": "basic", "body": "{}", "challenge": False}
    with t.browser_session():
        if status == 200:
            t.request(t.CV_UPDATE, fields={"textCvData": "synthetic"})
        else:
            with pytest.raises(t.Failure, match="write_unverified"):
                t.request(t.CV_UPDATE, fields={"textCvData": "synthetic"})
    assert t.write_happened() == happened
    assert len(cli.calls) == 1 and cli.calls[0][1] is True


def test_gateway_preview_never_refreshes_after_401(cli):
    t = cli.transport
    t.PREVIEW = True
    cli.reply = lambda *_: {"status": 401, "kind": "basic", "body": "{}", "challenge": False}
    with t.browser_session(), pytest.raises(t.Failure, match="auth_or_challenge"):
        t.request("/3/personal-cv", origin=t.GATEWAY)
    assert cli.calls == [(t.GATEWAY + "/3/personal-cv", False)]


def test_questions_parse_text_and_choices(cli):
    html = '<form><fieldset><legend>Why?</legend><textarea name="pregunta_abierta_sample"></textarea></fieldset>' \
           '<fieldset><legend>Available?</legend><input name="preg_sample" id="yes" value="1">' \
           '<label for="yes">Sí</label></fieldset><fieldset><legend>Unrelated</legend></fieldset></form>'
    form = cli.pages.soup(html).form
    assert cli.pages.screening(form) == [
        {"field": "pregunta_abierta_sample", "prompt": "Why?", "type": "text"},
        {"field": "preg_sample", "prompt": "Available?", "type": "choice",
         "options": [{"value": "1", "label": "Sí"}], "only_yes_options": True},
    ]


# --- HTTP transport (cookie file): http_send is replaced by a recorder, the jar and header logic are real ---

COOKIES = [{"name": "IJS", "value": "fake-ij", "domain": ".www.infojobs.net", "path": "/", "secure": True, "expires": -1},
           {"name": "other", "value": "x", "domain": ".example.com", "path": "/", "secure": True, "expires": -1}]


def login(cli, capsys, monkeypatch, tmp_path):
    f = tmp_path / "cookies.json"; f.write_text(json.dumps(COOKIES))
    return run(cli, capsys, monkeypatch, "auth", "login", "--cookie-file", str(f))


def http_calls(cli, monkeypatch, replies):
    """Replace the socket layer; `replies` maps a URL prefix to (status, headers, body) or a callable(jar) -> that."""
    seen = []

    def send(jar, method, url, headers, body=None, **_):
        seen.append((method, url, headers, body, {c.name: c.value for c in jar}))
        for prefix, reply in replies.items():
            if url.startswith(prefix):
                status, hdrs, text = reply(jar) if callable(reply) else reply
                return status, hdrs, text.encode() if isinstance(text, str) else text
        raise AssertionError(url)
    monkeypatch.setattr(cli_session.session, "send", send)
    return seen


def test_auth_login_keeps_only_infojobs_cookies_privately(cli, capsys, monkeypatch, tmp_path):
    code, env = login(cli, capsys, monkeypatch, tmp_path)
    assert code == 0 and env["data"]["cookies"] == 1
    jar = cli.transport.jar_file()
    assert oct(jar.stat().st_mode & 0o777) == "0o600" and "fake-ij" in jar.read_text() and "example.com" not in jar.read_text()
    code, env = run(cli, capsys, monkeypatch, "auth", "status")
    assert env["data"]["cookie_names"] == ["IJS"] and env["data"]["transport"] == "http" and "fake-ij" not in json.dumps(env)
    code, env = run(cli, capsys, monkeypatch, "auth", "logout")
    assert not jar.exists()


def test_auth_login_rejects_foreign_or_missing_source(cli, capsys, monkeypatch, tmp_path):
    f = tmp_path / "c.json"; f.write_text(json.dumps(COOKIES[1:]))
    assert run(cli, capsys, monkeypatch, "auth", "login", "--cookie-file", str(f))[0] == 2
    assert run(cli, capsys, monkeypatch, "auth", "login")[0] == 3  # no cookies and no INFOJOBS_EMAIL / INFOJOBS_PASSWORD


@pytest.mark.parametrize("operation", ["login", "wall"])
def test_an_unreadable_cookie_file_is_a_usage_error(cli, capsys, monkeypatch, tmp_path, operation):
    bad = tmp_path / "bad.json"; bad.write_text("not json")
    for path, error in ((tmp_path / "missing.json", "input_file_unreadable"), (bad, "invalid_cookie_file")):
        code, env = run(cli, capsys, monkeypatch, "auth", operation, "--cookie-file", str(path))
        assert (code, env["outcome"], env["error"]["code"]) == (2, "usage", error)


def test_read_over_http(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)
    seen = http_calls(cli, monkeypatch, {"https://www.infojobs.net/webapp/curriculum": (200, {"content-type": "application/json"}, json.dumps(json.loads((FIXTURES / "cv-list.json").read_text())["body"]))})
    code, env = run(cli, capsys, monkeypatch, "cv-list")
    assert code == 0 and env["data"][0]["cvCode"] == "c" * 30 and cli.calls == []
    method, url, headers, body, cookies = seen[0]
    assert method == "GET" and cookies == {"IJS": "fake-ij"} and "Chrome/" in headers["User-Agent"] and "Origin" not in headers


def test_http_gateway_read_carries_bearer_and_origin(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)
    token = ".".join(["e30", "eyJleHAiOjk5OTk5OTk5OTl9", "sig"])  # JWT-shaped, built so no scanner takes it for a key
    seen = http_calls(cli, monkeypatch, {
        "https://www.infojobs.net/security/microservices": (200, {"content-type": "application/json"}, json.dumps({"token": token})),
        "https://candidate-web.gw.infojobs.net/": lambda jar: (200, {"content-type": "application/json"}, "{}") if seen_bearer() else (401, {}, "")})
    seen_bearer = lambda: any("X-Adevinta-Bearer" in c[2] for c in seen if "gw.infojobs.net" in c[1])
    run(cli, capsys, monkeypatch, "cv-attachment")
    gateway = [c for c in seen if "gw.infojobs.net" in c[1]][-1]
    assert gateway[2]["X-Adevinta-Bearer"] == token and gateway[2]["Origin"] == "https://www.infojobs.net" and gateway[2]["X-Schibsted-Tenant"] == "infojobs"


def test_account_without_job_preferences_says_so_instead_of_http_error(cli, capsys, monkeypatch, tmp_path):
    """An account without job preferences got http_error 404 (retryable) from search-by-job-preferences; the site answered job-preferences-not-found."""
    login(cli, capsys, monkeypatch, tmp_path)
    json_type = {"content-type": "application/json"}
    http_calls(cli, monkeypatch, {
        "https://www.infojobs.net/webapp/candidate/offer-search/1/search-by-job-preferences": (404, json_type, '{"code":"job-preferences-not-found"}'),
        "https://www.infojobs.net/webapp/2/candidate/offer-search/job-preferences": (204, {}, "")})
    for command in ("search-by-job-preferences", "job-preferences"):
        code, env = run(cli, capsys, monkeypatch, command)
        assert code == 4 and env["error"]["code"] == "no_job_preferences" and env["error"]["retryable"] is False, command


def test_an_error_says_what_to_do(cli, capsys, monkeypatch, tmp_path):
    """A removed item came back as retryable, a closed offer as "fix the arguments", the numeric cv id as a 404, a missing login without saying it is not set."""
    login(cli, capsys, monkeypatch, tmp_path)
    http_calls(cli, monkeypatch, {"https://www.infojobs.net/webapp/curriculum/" + SENT_CV: (404, {"content-type": "application/json"}, "{}")})
    code, env = run(cli, capsys, monkeypatch, "cv-experiences", SENT_CV)
    assert (code, env["error"]["http"], env["error"]["retryable"]) == (4, 404, False) and "removed" in env["error"]["next_step"]
    code, env = run(cli, capsys, monkeypatch, "cv-experiences", "10000000001")
    assert (code, env["error"]["code"]) == (2, "cv_code_expected") and "cvCode" in env["error"]["next_step"]
    for error in ("offer_closed", "offer_already_applied", "offer_not_open_to_application"):
        assert "arguments are fine" in cli.envelope(2, failure={"code": error})["error"]["next_step"]
    for code in (3, 4):
        error = cli.envelope(code, failure={"code": "no_cv_attachment"})["error"]
        assert error["retryable"] is False and "--cv profile" in error["next_step"]
    missing = lambda: "not set in this process" in cli.envelope(3, failure={"code": "login_required"})["error"]["next_step"]
    assert missing()
    for kind in ("EMAIL", "PASSWORD"):
        monkeypatch.setenv("INFOJOBS_" + kind, "synthetic")
    assert not missing()


def test_the_help_of_a_command_that_sends_never_says_never_sent(cli, capsys, monkeypatch):
    for command in sorted(cli.CONFIRMABLE):
        monkeypatch.setattr(sys, "argv", ["infojobs", command, "--help"])
        with pytest.raises(SystemExit):
            cli.main()
        text = capsys.readouterr().out
        assert "--confirm" in text and "never sent" not in text, command


def test_cv_without_a_code_reads_the_only_cv(cli, capsys, monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "cv_list", lambda args: [{"cvCode": SENT_CV}])
    monkeypatch.setattr(cli, "get_json", lambda path, **_: seen.append(path) or {})
    run(cli, capsys, monkeypatch, "cv")
    assert seen == [cli.CV_DATA + SENT_CV]


def test_account_without_cv_attachment_says_so_instead_of_drift(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)
    token = ".".join(["e30", "eyJleHAiOjk5OTk5OTk5OTl9", "sig"])
    http_calls(cli, monkeypatch, {
        "https://www.infojobs.net/security/microservices": (200, {"content-type": "application/json"}, json.dumps({"token": token})),
        "https://candidate-web.gw.infojobs.net/": (200, {"content-type": "application/json"}, "")})
    code, env = run(cli, capsys, monkeypatch, "cv-attachment")
    assert code == 4 and env["error"]["code"] == "no_cv_attachment"
    code, env = run(cli, capsys, monkeypatch, "download-cv", "--out", str(tmp_path / "cv.pdf"))
    assert code == 4 and env["error"]["code"] == "no_cv_attachment" and not (tmp_path / "cv.pdf").exists()


@pytest.mark.parametrize("flag", ["--live-form", "--send"])
def test_apply_with_an_attachment_the_account_lacks_says_so_instead_of_drift(cli, capsys, monkeypatch, tmp_path, flag):
    monkeypatch.setattr(cli, "request", lambda path, **_: "" if "personal-cv" in path else OFFER_STATE if "offer-searcher" in path else APPLY_FORM_HTML)
    (tmp_path / "a.json").write_text("{}")
    code, env = run(cli, capsys, monkeypatch, "apply", OFFER, "--cv", "attachment", "--answers-file", str(tmp_path / "a.json"), flag)
    assert code == 4 and env["error"]["code"] == "no_cv_attachment" and env["error"]["write_happened"] is False


def test_download_cv_checks_the_output_file_before_any_request(cli, capsys, monkeypatch, tmp_path):
    taken = tmp_path / "cv.pdf"; taken.write_text("mine")
    for out in (taken, tmp_path / "no-folder" / "cv.pdf"):
        code, env = run(cli, capsys, monkeypatch, "download-cv", "--out", str(out))
        assert (code, env["error"]["code"]) == (2, "invalid_output_file") and cli.calls == [] and taken.read_text() == "mine"


def test_http_cookie_rotation_is_saved(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)
    def rotate(jar):
        jar.set_cookie(cli.transport.http.cookiejar.Cookie(0, "IJS", "rotated", None, False, ".www.infojobs.net", True, True, "/", True, True, None, True, None, None, {}))
        return 200, {"content-type": "application/json"}, "[]"
    http_calls(cli, monkeypatch, {"https://www.infojobs.net/webapp/curriculum": rotate})
    assert run(cli, capsys, monkeypatch, "cv-list")[0] == 0
    assert "rotated" in cli.transport.jar_file().read_text()


def test_http_challenge_stops_with_a_cool_down(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)
    seen = http_calls(cli, monkeypatch, {"https://www.infojobs.net/": (403, {"cf-mitigated": "challenge"}, "<title>Just a moment</title>")})
    code, env = run(cli, capsys, monkeypatch, "cv-list")
    assert code == 5 and env["error"]["code"] == "challenge"
    code, env = run(cli, capsys, monkeypatch, "cv-list")
    assert code == 5 and env["error"]["code"] == "retry_after" and len(seen) == 1


def test_http_lapsed_session_resumes_through_the_oauth_redirects(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)
    authorize = "https://accounts.infojobs.net/oauth/user/authorize?client_id=empleo_ij&response_type=code"
    state = {"lapsed": True}
    def curriculum(jar):
        return (302, {"location": authorize}, "") if state["lapsed"] else (200, {"content-type": "application/json"}, "[]")
    def chain(jar):
        state["lapsed"] = False
        return 302, {"location": "https://www.infojobs.net/candidate/dashboard.xhtml"}, ""
    seen = http_calls(cli, monkeypatch, {"https://www.infojobs.net/webapp/curriculum": curriculum, "https://accounts.infojobs.net/oauth": chain,
                                         "https://www.infojobs.net/candidate/dashboard.xhtml": (200, {"content-type": "text/html"}, "<html></html>")})
    monkeypatch.setattr(cli.transport, "resume_session", cli.resume_session)  # the real one (the fixture records instead)
    code, env = run(cli, capsys, monkeypatch, "cv-list")
    assert code == 0 and [c[1].split("?")[0] for c in seen] == [
        "https://www.infojobs.net/webapp/curriculum", "https://accounts.infojobs.net/oauth/user/authorize",
        "https://www.infojobs.net/candidate/dashboard.xhtml", "https://www.infojobs.net/webapp/curriculum"]


def test_http_document_read_decodes_by_meta(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)
    page = '<html><head><meta charset="iso-8859-15"></head><body>\u20ac</body></html>'.encode("iso-8859-15")
    http_calls(cli, monkeypatch, {"https://www.infojobs.net/candidate/dashboard.xhtml": (200, {"content-type": "text/html; charset=windows-1252"}, page)})
    assert cli.transport.document_request("/candidate/dashboard.xhtml")["body"].endswith("\u20ac</body></html>")


def test_http_write_is_posted_with_origin(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)
    seen = http_calls(cli, monkeypatch, {"https://www.infojobs.net/candidate/cv/cv-edit/text-cv-run.xhtml": (200, {"content-type": "text/html"}, "ok")})
    assert cli.transport.fetch_once(cli.transport.CV_UPDATE, fields={"a": "b"}) == "ok"
    method, url, headers, body, _ = seen[0]
    assert method == "POST" and headers["Origin"] == "https://www.infojobs.net" and body == b"a=b" and cli.calls == []
    assert cli.transport.WRITES == {cli.transport.CV_UPDATE: "landed"}


def password_env(monkeypatch, profile=None):
    prefix = "INFOJOBS_" + (profile + "_" if profile else "")
    if profile:
        monkeypatch.setenv("INFOJOBS_PROFILE", profile)
    monkeypatch.setenv(prefix + "EMAIL", "who@example.test"); monkeypatch.setenv(prefix + "PASSWORD", "pw-secret")


def login_replies(post):
    return {"https://www.infojobs.net/candidate/candidate-login": (200, {"content-type": "text/html"}, "<html></html>"),
            "https://www.infojobs.net/webapp/1/iam-candidate/login": post}


def test_every_request_is_in_the_count_of_the_account(cli, capsys, monkeypatch, tmp_path):
    password_env(monkeypatch)
    seen = http_calls(cli, monkeypatch, login_replies((200, {"content-type": "application/json"}, '{"redirectUrl":null}')))
    assert run(cli, capsys, monkeypatch, "auth", "login")[0] == 0
    assert len(json.loads((tmp_path / "counts/infojobs.json").read_text())) == len(seen) == 2


def test_password_login_posts_json_and_keeps_the_cookies_per_profile(cli, capsys, monkeypatch):
    password_env(monkeypatch, "ALT")
    def accept(jar):
        jar.set_cookie(cli.transport.http.cookiejar.Cookie(0, "IJS", "fresh", None, False, ".www.infojobs.net", True, True, "/", True, True, None, True, None, None, {}))
        return 200, {"content-type": "application/json"}, '{"redirectUrl":null}'
    seen = http_calls(cli, monkeypatch, login_replies(accept))
    code, env = run(cli, capsys, monkeypatch, "auth", "login")
    assert code == 0 and env["data"]["source"] == "password" and "pw-secret" not in json.dumps(env)
    method, url, headers, body, _ = seen[-1]
    assert method == "POST" and json.loads(body) == {"username": "who@example.test", "usernameEncrypted": False, "password": "pw-secret",
                                                     "rememberMe": True, "mfa": {"type": "code", "code": None}}
    assert headers["Origin"] == "https://www.infojobs.net" and headers["Content-Type"].startswith("application/json")
    jar = cli.transport.jar_file()
    assert jar.name == "cookies-alt.json" and "fresh" in jar.read_text() and oct(jar.stat().st_mode & 0o777) == "0o600"


def test_read_without_cookies_signs_in_alone_and_retries(cli, capsys, monkeypatch):
    password_env(monkeypatch)
    cli.transport.jar_file().unlink()
    state = {"in": False}
    def accept(jar):
        state["in"] = True
        jar.set_cookie(cli.transport.http.cookiejar.Cookie(0, "IJS", "fresh", None, False, ".www.infojobs.net", True, True, "/", True, True, None, True, None, None, {}))
        return 200, {"content-type": "application/json"}, '{"redirectUrl":null}'
    seen = http_calls(cli, monkeypatch, {**login_replies(accept), "https://www.infojobs.net/webapp/curriculum": (200, {"content-type": "application/json"}, "[]")})
    code, env = run(cli, capsys, monkeypatch, "cv-list")
    assert code == 0 and state["in"] and [c[0] for c in seen if "curriculum" in c[1]] == ["GET"] and seen[-1][4] == {"IJS": "fresh"}


def test_wrong_password_stops_for_an_hour_and_does_not_retry(cli, capsys, monkeypatch):
    password_env(monkeypatch)
    cli.transport.jar_file().unlink()
    seen = http_calls(cli, monkeypatch, login_replies((400, {"content-type": "application/json"}, '{"code":"BadCredentials"}')))
    code, env = run(cli, capsys, monkeypatch, "auth", "login")
    assert code == 5 and env["error"]["code"] == "bad_credentials"
    code, env = run(cli, capsys, monkeypatch, "auth", "login")
    assert code == 5 and env["error"]["code"] == "retry_after" and len(seen) == 2 and not cli.transport.jar_file().exists()


def test_a_sign_in_that_asks_for_a_code_stops_for_an_hour_and_says_so(cli, capsys, monkeypatch):
    password_env(monkeypatch)
    seen = http_calls(cli, monkeypatch, login_replies((400, {"content-type": "application/json"}, '{"code":"MfaRequiredByCode"}')))
    cli.transport.jar_file().unlink()
    for command, http in ((["cv-list"], 400), (["cv-list"], None), (["auth", "login"], None)):  # only the first one posts the password
        code, env = run(cli, capsys, monkeypatch, *command)
        error = env["error"]
        assert (code, env["outcome"], error["code"], error.get("http"), error["retryable"], error["write_happened"]) == (5, "blocked", "mfa_required", http, False, False)
        assert "code it sent by mail" in error["next_step"] and "--cookie-file" in error["next_step"]
    assert [c[0] for c in seen] == ["GET", "POST"] and 3500 < run(cli, capsys, monkeypatch, "doctor")[1]["data"]["state"]["cooldown_seconds_left"] <= 3600


@pytest.mark.parametrize("status", [403, 405, 429])
def test_a_refusal_while_resuming_a_session_is_a_stop_and_keeps_the_renewed_cookies(cli, capsys, monkeypatch, tmp_path, status):
    login(cli, capsys, monkeypatch, tmp_path)
    password_env(monkeypatch)
    monkeypatch.setattr(cli.transport, "resume_session", cli.resume_session)  # the real one (the fixture records instead)
    def hop(jar):
        jar.set_cookie(cli.transport.http.cookiejar.Cookie(0, "IJS", "renewed", None, False, ".www.infojobs.net", True, True, "/", True, True, None, True, None, None, {}))
        return 302, {"location": "https://www.infojobs.net/refused"}, ""
    seen = http_calls(cli, monkeypatch, {
        "https://www.infojobs.net/webapp/curriculum": (302, {"location": "https://accounts.infojobs.net/oauth/user/authorize?x=1"}, ""),
        "https://accounts.infojobs.net/oauth/user/authorize": hop,
        "https://www.infojobs.net/refused": (status, {"content-type": "text/html"}, "<html>")})
    code, env = run(cli, capsys, monkeypatch, "cv-list")
    assert code == 5 and env["error"]["http"] == status and "renewed" in cli.transport.jar_file().read_text()
    assert len(seen) == 3 and all(c[0] == "GET" for c in seen)  # no sign-in with the password after a refusal
    assert run(cli, capsys, monkeypatch, "cv-list")[0] == 5 and len(seen) == 3  # and the cool-down holds the next command


def test_login_blocked_by_the_bot_wall_is_a_stop_not_a_retry(cli, capsys, monkeypatch):
    password_env(monkeypatch)
    http_calls(cli, monkeypatch, login_replies((405, {"content-type": "text/html"}, "<html><title>x</title></html>")))
    code, env = run(cli, capsys, monkeypatch, "auth", "login")
    assert code == 5 and env["error"]["code"] == "blocked"


@pytest.mark.parametrize("status", [403, 405, 429])
def test_a_refused_login_page_stops_before_the_password_is_sent(cli, capsys, monkeypatch, status):
    password_env(monkeypatch)
    replies = login_replies((200, {"content-type": "application/json"}, '{"redirectUrl":null}'))
    seen = http_calls(cli, monkeypatch, {cli.transport.LOGIN_PAGE: (status, {"content-type": "text/html"}, "<html>"), **replies})
    code, env = run(cli, capsys, monkeypatch, "auth", "login")
    assert code == 5 and [c[0] for c in seen] == ["GET"]


def test_a_login_page_sent_to_the_waiting_room_stops_before_the_password_is_sent(cli, capsys, monkeypatch):
    password_env(monkeypatch)
    replies = login_replies((200, {"content-type": "application/json"}, '{"redirectUrl":null}'))
    seen = http_calls(cli, monkeypatch, {cli.transport.LOGIN_PAGE: (302, {"location": "https://infojobs.queue-fair.net/lavelada"}, ""), **replies})
    for error in ("queue_fair", "retry_after"):  # the second command finds the cool-down
        code, env = run(cli, capsys, monkeypatch, "auth", "login")
        assert code == 5 and env["error"]["code"] == error and [c[0] for c in seen] == ["GET"]


WALL_PAGE = "<!DOCTYPE html><html><head><title>InfoJobs</title></head><body>No podemos identificar tu navegador</body></html>"


def test_auth_wall_keeps_only_the_reese84_token_and_every_read_carries_it(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)
    token = tmp_path / "t.json"
    token.write_text(json.dumps({"cookies": [{"name": "reese84", "value": "tok", "domain": ".infojobs.net", "path": "/", "secure": True, "expires": -1},
                                             {"name": "IJS", "value": "other-session", "domain": ".www.infojobs.net", "path": "/"}]}))
    code, env = run(cli, capsys, monkeypatch, "auth", "wall", "--cookie-file", str(token))
    assert code == 0 and env["data"]["cookies"] == 1 and "other-session" not in cli.transport.wall_file().read_text()
    assert run(cli, capsys, monkeypatch, "auth", "status")[1]["data"]["wall_token"] is True
    seen = http_calls(cli, monkeypatch, {"https://www.infojobs.net/webapp/curriculum": (200, {"content-type": "application/json"}, "[]")})
    assert run(cli, capsys, monkeypatch, "cv-list")[0] == 0 and seen[0][4] == {"IJS": "fake-ij", "reese84": "tok"}


def chrome_token(value):
    return [{"name": "reese84", "value": value, "domain": ".infojobs.net", "path": "/", "secure": False, "expires": -1}]


def test_bot_wall_page_is_a_stop_with_the_token_step(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)
    seen = http_calls(cli, monkeypatch, {"https://www.infojobs.net/candidate/dashboard.xhtml": (200, {"content-type": "text/html"}, WALL_PAGE)})
    code, env = run(cli, capsys, monkeypatch, "candidate-dashboard")
    assert code == 5 and env["error"]["code"] == "bot_wall" and "open infojobs.net once in the user's Chrome" in env["error"]["next_step"]
    code, env = run(cli, capsys, monkeypatch, "candidate-dashboard")
    assert env["error"]["code"] == "bot_wall" and len(seen) == 1  # still the wall, not a generic «wait»; Chrome holds no newer token


def test_a_bot_wall_stop_ends_when_the_user_chrome_gets_a_newer_token(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)
    cli.transport.save_jar(chrome_token("old"), cli.transport.wall_file())
    monkeypatch.setattr(cli_session.jar, "chrome_cookies", lambda *a, **k: chrome_token("old"))
    pages = iter([WALL_PAGE, "<html><title>InfoJobs</title><body>ok</body></html>"])
    seen = http_calls(cli, monkeypatch, {"https://www.infojobs.net/candidate/dashboard.xhtml": lambda jar: (200, {"content-type": "text/html"}, next(pages))})
    assert run(cli, capsys, monkeypatch, "candidate-dashboard")[0] == 5 and run(cli, capsys, monkeypatch, "candidate-dashboard")[0] == 5 and len(seen) == 1
    monkeypatch.setattr(cli_session.jar, "chrome_cookies", lambda *a, **k: chrome_token("opened-after"))  # the user opened infojobs.net
    code, env = run(cli, capsys, monkeypatch, "candidate-dashboard")
    assert code == 0 and [c[4]["reese84"] for c in seen] == ["old", "opened-after"]


def test_a_second_profiles_stop_does_not_stop_the_default_account(cli, capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("INFOJOBS_PROFILE", "ALT")
    cli.transport.pacer().halt("bad_credentials")
    assert cli.transport.pacer().path.name == "rate-alt" and cli.transport.pacer().state()["until"] > 0
    monkeypatch.delenv("INFOJOBS_PROFILE")
    assert cli.transport.pacer().path.name == "rate" and cli.transport.pacer().state()["until"] == 0


def test_a_missing_wall_token_is_copied_from_the_user_chrome_before_the_first_read(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)
    monkeypatch.setattr(cli_session.jar, "chrome_cookies", lambda *a, **k: chrome_token("from-chrome"))
    seen = http_calls(cli, monkeypatch, {"https://www.infojobs.net/webapp/curriculum": (200, {"content-type": "application/json"}, "[]")})
    assert run(cli, capsys, monkeypatch, "cv-list")[0] == 0 and seen[0][4]["reese84"] == "from-chrome"
    assert "from-chrome" in cli.transport.wall_file().read_text()


def test_a_refused_wall_token_is_replaced_from_the_user_chrome_and_the_read_repeats_once(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)
    cli.transport.save_jar(chrome_token("stale"), cli.transport.wall_file())
    monkeypatch.setattr(cli_session.jar, "chrome_cookies", lambda *a, **k: chrome_token("newer"))
    pages = iter([WALL_PAGE, "<html><title>InfoJobs</title><body>ok</body></html>"])
    seen = http_calls(cli, monkeypatch, {"https://www.infojobs.net/candidate/dashboard.xhtml": lambda jar: (200, {"content-type": "text/html"}, next(pages))})
    code, env = run(cli, capsys, monkeypatch, "candidate-dashboard")
    assert code == 0 and [c[4]["reese84"] for c in seen] == ["stale", "newer"]


def test_a_456_from_the_bot_wall_is_a_refused_token_and_the_read_repeats_with_the_chrome_one(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)
    cli.transport.save_jar(chrome_token("garbled"), cli.transport.wall_file())
    monkeypatch.setattr(cli_session.jar, "chrome_cookies", lambda *a, **k: chrome_token("newer"))
    answers = iter([(456, {}, ""), (200, {"content-type": "text/html"}, "<html><title>InfoJobs</title><body>ok</body></html>")])
    seen = http_calls(cli, monkeypatch, {"https://www.infojobs.net/candidate/dashboard.xhtml": lambda jar: next(answers)})
    code, env = run(cli, capsys, monkeypatch, "candidate-dashboard")
    assert code == 0 and [c[4]["reese84"] for c in seen] == ["garbled", "newer"]


def test_the_same_chrome_token_after_a_wall_is_a_stop_with_no_repeat(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)
    cli.transport.save_jar(chrome_token("same"), cli.transport.wall_file())
    monkeypatch.setattr(cli_session.jar, "chrome_cookies", lambda *a, **k: chrome_token("same"))
    seen = http_calls(cli, monkeypatch, {"https://www.infojobs.net/candidate/dashboard.xhtml": (200, {"content-type": "text/html"}, WALL_PAGE)})
    code, env = run(cli, capsys, monkeypatch, "candidate-dashboard")
    assert code == 5 and env["error"]["code"] == "bot_wall" and len(seen) == 1


def test_auth_wall_without_a_file_copies_the_token_from_the_user_chrome(cli, capsys, monkeypatch):
    monkeypatch.setattr(cli_session.jar, "chrome_cookies", lambda *a, **k: chrome_token("secret-reese"))
    code, env = run(cli, capsys, monkeypatch, "auth", "wall")
    assert code == 0 and env["data"]["refreshed"] is True and "secret-reese" not in json.dumps(env)


def test_wall_token_wins_over_a_stale_copy_in_the_jar(cli, tmp_path, monkeypatch):
    transport = cli.transport
    monkeypatch.setattr(transport, "jar_file", lambda: tmp_path / "cookies.json")
    monkeypatch.setattr(transport, "wall_file", lambda: tmp_path / "wall.json")
    monkeypatch.setattr(transport, "wall_live", lambda wall: True)
    old = {"name": "reese84", "value": "stale", "domain": ".infojobs.net", "path": "/"}
    new = dict(old, value="fresh")
    (tmp_path / "cookies.json").write_text(json.dumps([old]))
    (tmp_path / "wall.json").write_text(json.dumps([new]))
    assert [c.value for c in transport.load_jar() if c.name == "reese84"] == ["fresh"]


def gateway_world(cli, monkeypatch, seen):
    """A fake gateway: the bearer token, a CSRF token from /api/session/validate, and 412 for any write that does not carry it."""
    import base64
    claims = base64.urlsafe_b64encode(json.dumps({"exp": 4102444800}).encode()).decode().rstrip("=")

    def send(jar, method, url, headers, body=None, **_):
        seen.append((method, url.split(".net")[-1], headers.get("X-Adevinta-Csrf-Token"), body))
        if url.endswith("/ms-authentication/user"):
            return 200, {}, json.dumps({"token": f"a.{claims}.c"}).encode()
        if url.endswith("/api/session/validate"):
            return 401, {"x-adevinta-csrf-token": "csrf-1"}, b""
        if method == "GET" and "/webapp/curriculum" in url:
            return 200, {}, json.dumps({"experiences": {"entries": [{"company": "Synthetic Co"}]}}).encode()
        if headers.get("X-Adevinta-Csrf-Token") != "csrf-1" and "web.gw" in url:
            return 412, {}, b""
        return 200, {}, json.dumps({"id": "cccccccccccccccccccccccccccccc", "name": "n", "text": "t"}).encode()

    monkeypatch.setattr(__import__("cli_session").session, "send", send)


def test_confirm_sends_a_cover_letter_with_the_csrf_token_once_and_previews_without_it(cli, capsys, monkeypatch, tmp_path):
    seen = []
    gateway_world(cli, monkeypatch, seen)
    (tmp_path / "f.json").write_text('{"name": "n", "text": "t"}')
    argv = ["add-cover-letter", "--fields-file", str(tmp_path / "f.json")]
    code, env = run(cli, capsys, monkeypatch, *argv)
    assert code == 0 and env["data"]["dry_run"] is True and seen == []
    code, env = run(cli, capsys, monkeypatch, *argv, "--confirm")
    assert code == 0 and env["data"]["sent"] is True and env["data"]["response"]["name"] == "n"
    assert [(m, u, c) for m, u, c, _ in seen if m == "POST" and "cover-letter" in u] == [("POST", "/2/cover-letter", "csrf-1")]  # one POST, with the token
    assert json.loads(next(b for m, u, c, b in seen if m == "POST" and "cover-letter" in u)) == {"name": "n", "text": "t"}


def test_confirm_sends_accented_text_as_ascii_escapes(cli, capsys, monkeypatch, tmp_path):
    seen = []
    gateway_world(cli, monkeypatch, seen)
    (tmp_path / "f.json").write_text('{"name": "Diseño", "text": "Gestión técnica"}', encoding="utf-8")
    code, env = run(cli, capsys, monkeypatch, "add-cover-letter", "--fields-file", str(tmp_path / "f.json"), "--confirm")
    body = next(b for m, u, c, b in seen if m == "POST" and "cover-letter" in u)
    assert code == 0 and body.isascii() and json.loads(body) == {"name": "Diseño", "text": "Gestión técnica"}


def test_confirm_refuses_commands_it_never_sends_and_a_412_is_reported_not_repeated(cli, capsys, monkeypatch, tmp_path):
    seen = []
    gateway_world(cli, monkeypatch, seen)
    for never in ("change-password", "change-email", "update-account-closure-options", "sign-out", "hide-application"):
        code, env = run(cli, capsys, monkeypatch, never, "--confirm")
        assert code == 2 and env["outcome"] == "usage", never
    assert seen == []
    monkeypatch.setattr(cli.transport, "gateway_csrf", lambda origin, bearer: "stale")  # a token the gateway refuses
    (tmp_path / "f.json").write_text('{"name": "n", "text": "t"}')
    code, env = run(cli, capsys, monkeypatch, "add-cover-letter", "--fields-file", str(tmp_path / "f.json"), "--confirm")
    assert code == 4 and env["error"]["http"] == 412 and env["error"]["write_happened"] is False
    assert len([1 for m, u, c, b in seen if m == "POST"]) == 1


def test_confirm_flag_is_an_alias_of_send_and_commit(cli, capsys, monkeypatch, tmp_path):
    for argv in (["apply", "0123456789abcdef0123456789abcd", "--cv", "profile", "--confirm", "--dry-run"], ["cv-update", "--text-file", "x", "--confirm", "--dry-run"]):
        code, env = run(cli, capsys, monkeypatch, *argv)
        assert code == 2, argv  # --confirm and --dry-run are one exclusive group, like --send and --dry-run


def test_a_full_count_is_busy_but_never_holds_the_proof_of_a_change(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)
    seen = http_calls(cli, monkeypatch, {"https://www.infojobs.net/": (200, {"content-type": "text/html"}, "ok")})
    (tmp_path / "caps.json").write_text('{"infojobs": {"hour": 1}}')
    cli.transport.fetch_once(cli.transport.CV_UPDATE, fields={"a": "b"})  # fills the hour
    assert cli.transport.document_request("/candidate/dashboard.xhtml")["body"] == "ok"  # the read that proves the change
    cli.transport.WRITES.clear()  # a later command: a new process
    cli.transport.PROVING = False
    code, env = run(cli, capsys, monkeypatch, "cv-list")
    assert (code, env["error"]["code"], env["error"]["reason"], len(seen)) == (5, "busy", "busy", 2)
