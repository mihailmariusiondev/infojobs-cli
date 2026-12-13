"""Chaos matrix on the HTTP transport (the Chrome transport's rows live in test_cli.py): session expired, network down,
cool-down on disk, response drift and Chrome gone for a write each end in the documented exit code, never in a false ok."""
import json
import urllib.error

import pytest

from test_cli import FIXTURES, cli, http_calls, login, run  # noqa: F401  (cli is a fixture)

CV_LIST = "https://www.infojobs.net/webapp/curriculum"
JSON_TYPE = {"content-type": "application/json"}


def test_http_session_expired_is_exit_3_with_a_sign_in_step(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)
    http_calls(cli, monkeypatch, {CV_LIST: (302, {"location": "https://www.infojobs.net/candidate/candidate-login/candidate-login.xhtml"}, "")})
    code, env = run(cli, capsys, monkeypatch, "cv-list")
    assert (code, env["ok"], env["error"]["code"], env["error"]["write_happened"]) == (3, False, "login_required", False)
    assert "Sign in" in env["error"]["next_step"] and cli.calls == []  # never fell back to Chrome


def test_http_api_401_is_exit_3(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)
    http_calls(cli, monkeypatch, {CV_LIST: (401, {}, "")})
    code, env = run(cli, capsys, monkeypatch, "cv-list")
    assert (code, env["ok"], env["error"]["code"]) == (3, False, "auth_or_challenge")


def test_http_network_down_is_a_failure_never_ok(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)

    def down(*args, **kwargs):
        raise urllib.error.URLError("network unreachable")
    monkeypatch.setattr(cli.transport, "http_send", down)
    code, env = run(cli, capsys, monkeypatch, "cv-list")
    assert (code, env["ok"], env["error"]["write_happened"]) == (3, False, False) and env["error"]["code"] == "fetch_failed"


def test_http_cool_down_on_disk_stops_before_any_request(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)
    seen = http_calls(cli, monkeypatch, {CV_LIST: (429, {"retry-after": "300"}, "")})
    assert run(cli, capsys, monkeypatch, "cv-list")[0] == 5 and len(seen) == 1
    for _ in range(2):  # a second process sees the same state file
        code, env = run(cli, capsys, monkeypatch, "cv-list")
        assert (code, env["outcome"], len(seen)) == (5, "blocked", 1)
    assert (tmp_path / "state/infojobs-cli/rate").exists()


def test_http_drift_names_command_and_field_never_ok(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)
    data = json.loads((FIXTURES / "cv-list.json").read_text())["body"]
    renamed = [{("cvId" if key == "cvCode" else key): value for key, value in row.items()} for row in data]
    http_calls(cli, monkeypatch, {CV_LIST: (200, JSON_TYPE, json.dumps(renamed))})
    code, env = run(cli, capsys, monkeypatch, "cv-list")
    assert (code, env["ok"], env["error"]["code"]) == (4, False, "drift")
    assert env["data"]["command"] == "cv-list" and "cvCode" in env["data"]["field"]


def test_http_html_instead_of_json_is_drift(cli, capsys, monkeypatch, tmp_path):
    login(cli, capsys, monkeypatch, tmp_path)
    http_calls(cli, monkeypatch, {CV_LIST: (200, {"content-type": "text/html"}, "<html>maintenance</html>")})
    code, env = run(cli, capsys, monkeypatch, "cv-list")
    assert (code, env["ok"]) == (4, False)


def test_chrome_unreachable_read_and_write_fail_with_exit_3(cli, capsys, monkeypatch):
    def down(*args, **kwargs):
        raise cli.Failure("chrome_unreachable", 3)
    monkeypatch.setattr(cli.transport, "open_tab", down)
    monkeypatch.setattr(cli.transport, "tabs", down)
    for argv in (["cv-list"], ["cv-update", "--text-file", __file__, "--code", "c", "--commit"]):
        code, env = run(cli, capsys, monkeypatch, *argv)
        assert (code, env["ok"], env["error"]["write_happened"]) == (3, False, False), argv
        assert "remote-debugging-port" in env["error"]["next_step"], argv
    assert cli.calls == []


# --- past incidents (offer token slice, consent gate answered 500 without consent) ---

from test_cli import APPLY_FORM_HTML, FORM_COMMANDS, OFFER, OFFER_STATE, mock_forms  # noqa: E402


@pytest.mark.parametrize("token", ["i" + "0123456789abcdef0123456789abcd", "0123456789abcdef0123456789abcd"])
def test_offer_url_token_keeps_all_30_hex_chars(cli, token):
    # incident: dropping the leading "d" of an `of-id...` token gave 29 chars and a fake offer_closed
    assert cli.offer_code(token) == "0123456789abcdef0123456789abcd"


def gated_apply(cli, monkeypatch, tmp_path, onclick, consent_reply):
    html = APPLY_FORM_HTML.replace('<input name="xsrfa"', f'<button id="botonEnviar" onclick="{onclick}">Enviar</button><input name="xsrfa"')
    monkeypatch.setitem(FORM_COMMANDS, "apply", (html, *FORM_COMMANDS["apply"][1:]))
    mock_forms(cli, "apply")
    inner = cli.reply
    state = {"consent": False}

    def reply(url, post):
        if "consent" in url.lower():
            state["consent"] = state["consent"] or post
            return consent_reply(url, post)
        if post and url.endswith("apply.xhtml") and not state["consent"]:
            return {"status": 500, "kind": "basic", "body": "", "retryAfter": None, "challenge": False}  # IJ-9: no consent, no submit
        return inner(url, post)
    cli.reply = reply
    answers = tmp_path / "answers.json"; answers.write_text("{}")
    return ["apply", OFFER, "--cv", "profile", "--answers-file", str(answers), "--send"]


def test_consent_is_accepted_before_the_application_is_posted(cli, capsys, monkeypatch, tmp_path):
    argv = gated_apply(cli, monkeypatch, tmp_path, f"hasConsentAcceptedForOffer('{OFFER}', true)",
                       lambda url, post: {"status": 200, "kind": "basic", "body": "{}", "retryAfter": None, "challenge": False})
    code, env = run(cli, capsys, monkeypatch, *argv)
    assert (code, env["data"]["verified"], env["data"]["consent"]) == (0, True, "accepted")
    posts = [url for url, post in cli.calls if post]
    assert "consent" in posts[0].lower() and posts[-1].endswith("apply.xhtml")


def test_consent_check_that_stops_answering_json_is_drift_and_nothing_is_posted(cli, capsys, monkeypatch, tmp_path):
    argv = gated_apply(cli, monkeypatch, tmp_path, f"hasConsentAcceptedForOffer('{OFFER}', false)",
                       lambda url, post: {"status": 200, "kind": "basic", "body": "<html>moved</html>", "retryAfter": None, "challenge": False})
    code, env = run(cli, capsys, monkeypatch, *argv)
    assert (code, env["ok"], env["error"]["code"], env["error"]["write_happened"]) == (4, False, "drift", False)
    assert [url for url, post in cli.calls if post] == []

