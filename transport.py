"""Paced plain-HTTP requests with a cookie jar: sign-in, reads and writes; no browser."""

import base64
import http.cookiejar
import json
import os
import re
import time
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote_plus, urljoin, urlsplit
from uuid import uuid4

from cli_session import (
    Blocked,
    CoolingDown,
    LoggedOut,
    NotInstalled,
    Pacer,
    Session,
    entries_from_jar,
    jar_from_entries,
    read_jar,
    renew_from_chrome,
    user_agent,
)
from cli_session import save_jar as write_jar
from cli_session.pacing import Count, read_state, write_state

CONFIG_FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "infojobs-cli/config")


def read_config():
    """Optional KEY=VALUE file with non-secret settings; the environment always wins over it."""
    values = {}
    try:
        with open(CONFIG_FILE, encoding="utf-8") as f:
            for line in f:
                key, sep, value = line.strip().partition("=")
                if sep and not key.startswith("#"):
                    values[key.strip()] = value.strip().strip("\"'")
    except OSError:
        pass
    return values


CONFIG = read_config()


def setting(key, default=""):
    return os.environ.get(key) or CONFIG.get(key) or default


ORIGIN = "https://www.infojobs.net"
GATEWAY = "https://candidate-web.gw.infojobs.net"
WEB_GATEWAY = "https://web.gw.infojobs.net"
ACCOUNTS = "https://accounts.infojobs.net"
AUTHORIZE = ACCOUNTS + "/oauth/user/authorize?client_id=empleo_ij&response_type=code"  # what the legacy site redirects to when its cookies lapse
CV_UPDATE = "/candidate/cv/cv-edit/text-cv-run.xhtml"
PROFILE_UPDATE = "/candidate/cv/cv-edit/personal-data-run.xhtml"
APPLY_FORM = "/candidate/application/index.xhtml"
APPLY_POST = "/candidate/application/apply.xhtml"
# GDPR consent gate of offers with shouldAskConsent (candidate-application-index JS, jQuery XHRs).
CONSENT_CHECK = "/candidate/consent-gdpr/has-consent-accepted.xhtml"
CONSENT_ACCEPT = "/candidate/consent-gdpr/accept.xhtml"
AUTH_REFRESH = "/security/microservices/ms-authentication/user"
PROVINCE_LOOKUP = "/candidate/create-profile/get-province-from-postal-code.xhtml"
BLOCK_COMPANY_LOOKUP = "/candidate/settings/settings-privacy/search-block-companies.xhtml"
LEGACY_SEARCH = "/jobsearch/search-results/list.xhtml"
LEGACY_ENCODING = "iso-8859-15"
# The `--confirm` writes of the endpoint commands (the privacy forms, an alert's name, the last-searches list) and the JSON ones (cover letters, CV experiences).
FORM_WRITES = {"/candidate/settings/settings-privacy/update-advertising.xhtml", "/candidate/settings/settings-privacy/update-personalized-ads.xhtml",
               "/candidate/settings/settings-privacy/update-companies.xhtml", "/candidate/savedSearches/edit_saved_searches_name.xhtml",
               "/jobsearch/last-offer-search/delete-last-offer-search.xhtml"}
JSON_WRITES = ((re.compile(r"/2/cover-letter(?:/[\w-]+)?"), WEB_GATEWAY),
               (re.compile(r"/webapp/curriculum/[\w-]+/experiences(?:/[\w-]+)?"), ORIGIN))
WRITE_PATHS = {CV_UPDATE, PROFILE_UPDATE, APPLY_POST, CONSENT_ACCEPT} | FORM_WRITES
# Write stage -> sent | landed | rejected, so a later failure never hides an earlier landed write.
WRITES = {}
PROVING = False  # a change has gone out in this run
# Set by preview paths: no token refresh while previewing.
PREVIEW = False


def write_happened():
    """"unknown" if a write was sent without a plain yes or no (also when an earlier one landed: WRITES tells them apart), True if one landed, else False."""
    states = set(WRITES.values())
    return "unknown" if "sent" in states else "landed" in states


class Failure(Exception):
    def __init__(self, error, code=1, *, http=None, data=None):
        self.error = error
        self.code = code
        self.http = http
        self.data = data


_access_token = None
_wall_checked = False
_interval = setting("INFOJOBS_READ_INTERVAL", "0")
MIN_READ_INTERVAL = int(_interval) if _interval.isdecimal() else 0


@contextmanager
def browser_session():
    """Forget the in-memory gateway token when a command ends."""
    global _access_token
    try:
        yield
    finally:
        _access_token = None


# Typographic characters outside ISO-8859-15. The site stored them as literal "&#8211;", and
# shows a stored euro sign as "¤" because it serves the bytes as windows-1252.
PLAIN = str.maketrans({
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2015": "-", "\u2212": "-",
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u2032": "'", "\u201c": '"', "\u201d": '"', "\u201e": '"',
    "\u2033": '"', "\u2026": "...", "\u2022": "-", "\u2009": " ", "\u202f": " ", "\u2007": " ", "\u200b": "",
    "\u20ac": "EUR",
})


def legacy_text(value):
    """Free text as the legacy forms can store it; anything still unencodable fails instead of turning into &#N;."""
    value = unicodedata.normalize("NFC", value).translate(PLAIN)
    left = sorted({char for char in value if not char.encode(LEGACY_ENCODING, errors="ignore")} - {"\0"})
    if left:
        raise Failure("text_not_encodable", 2, data={"characters": left, "encoding": LEGACY_ENCODING})
    return value


def form_encoded(fields):
    def encode(value):
        value = re.sub(r"\r\n|\r|\n", "\r\n", value)
        try:
            raw = value.encode(LEGACY_ENCODING)
        except UnicodeEncodeError:
            raise Failure("text_not_encodable", 2) from None
        return quote_plus(raw, safe="*").replace("~", "%7E")

    return "&".join(f"{encode(key)}={encode(value)}" for key, value in fields)


def form_body(fields, multipart):
    pairs = fields.items() if isinstance(fields, dict) else fields
    if not multipart:
        return "application/x-www-form-urlencoded", form_encoded(pairs).encode("ascii")
    boundary = "----InfoJobsCLI" + uuid4().hex
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'
        for key, value in pairs
    ]
    body = "".join(parts) + f"--{boundary}--\r\n"
    try:
        return f"multipart/form-data; boundary={boundary}", body.encode(LEGACY_ENCODING)
    except UnicodeEncodeError:
        raise Failure("text_not_encodable", 2) from None


def runtime_file(name):
    run_dir = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
    return run_dir / name


def state_dir():
    """In XDG_STATE_HOME so a reboot does not wipe an active cool-down."""
    path = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "infojobs-cli"
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


class WallPacer(Pacer):
    """A browser-check stop ends by itself when the user's Chrome holds newer session cookies than the saved ones (it was opened after the stop).
    The same token again never lifts it, so one refused request is still the most a stop costs."""

    @contextmanager
    def turn(self):
        with self.locked() as f:  # renewing rewrites wall.json: never alongside another process
            state = read_state(f)
            if state["reason"] == "bot_wall" and state["until"] > time.time() and refresh_wall():
                write_state(f, {**state, "until": 0.0})
        global PROVING
        with super().turn(deadline=time.time() + 120, over_cap=PROVING) as cool:
            try:
                yield cool
            finally:
                PROVING = bool(WRITES)  # after a change, what follows proves it: counted, never held at the cap


def count():
    """Every request of this account, in the one total of the site."""
    return Count("infojobs", profile().lower())


def pacer():
    """Pacing clock and cool-down in one file under flock (cli_session): one command at a time, at least READ_INTERVAL apart.
    Each INFOJOBS_PROFILE has its own file: one profile's stop (wrong password, its own refused session) must not stop the others.
    shortcut: IP-level blocks cannot be told apart from a profile's own, so a block from one profile costs the other profile one refused request, not an hour."""
    name = "rate-" + profile().lower() if profile() else "rate"
    return WallPacer(state_dir() / name, (max(1, MIN_READ_INTERVAL), max(3, MIN_READ_INTERVAL)), count())


def cooling(stop):
    """The Failure for a running cool-down: a browser check and a requested code keep their own code (and next step), whatever else is `retry_after`."""
    return Failure(stop.reason if stop.reason in ("bot_wall", "mfa_required", "busy") else "retry_after", 5)


@contextmanager
def paced():
    """One turn of the pacer for a flow that is not one plain request; a running cool-down is the retry_after stop."""
    try:
        with pacer().turn() as cool:
            yield cool
    except CoolingDown as stop:
        raise cooling(stop) from None


def site():
    return Session(pacer(), jar_file(), CHROME_PROFILE, load=load_jar, classify=classify, renew=refresh_wall)


def block_kind(status, challenge=False):
    """What to call a stop: only a seen challenge marker says «challenge»; a bare 403 is «blocked»."""
    return "rate_limited" if status == 429 else "challenge" if challenge else "blocked"


def page_block(text):
    """The error code for a block page by its title («Just a moment» is a challenge; Access Denied and the queue are not), else None.
    «No podemos identificar tu navegador» is the browser-check page that wants the session cookies (auth wall)."""
    if "No podemos identificar tu navegador" in text[:60000] and "<html" in text[:300].lower():
        return "bot_wall"
    m = re.search(r"<title>[^<]*(Just a moment|Access Denied|Queue-Fair)", text[:12000], re.I)
    return m and ("challenge" if m.group(1).lower() == "just a moment" else "blocked")


def redirect_stop(location):
    """The block reason of a redirect target (waiting room, challenge path), else None."""
    target = urlsplit(location or "")
    if target.hostname == "infojobs.queue-fair.net" or target.path.startswith("/lavelada"):
        return "queue_fair"
    if re.search(r"(?:challenge|cdn-cgi)", target.path, re.I):
        return "challenge"


def classify(reply):
    """InfoJobs' stop markers as cli_session verdicts: the browser-check is «logged_out» (Chrome may hold newer cookies); a block is its reason."""
    challenge = reply.headers.get("cf-mitigated") == "challenge"
    if reply.status == 456:  # the site refused the session cookie (garbled or lapsed): Chrome may hold a newer one
        return "logged_out"
    if reply.status in (403, 429) or challenge:
        return block_kind(reply.status, challenge)
    if 300 <= reply.status < 400 and reply.status != 304:
        return redirect_stop(reply.headers.get("location")) or "ok"
    text = reply.body[:60000].decode("latin-1")
    kind = page_block(text) or ("blocked" if re.search(r"queue-fair\.net/lavelada", text[:12000], re.I) else None)
    return "logged_out" if kind == "bot_wall" else kind or "ok"


def stopped(stop, write_path=None):
    """The Failure for a cli_session stop. A browser-check Chrome could not renew starts the cool-down here."""
    if isinstance(stop, CoolingDown):
        WRITES.pop(write_path, None)  # nothing was sent
        return cooling(stop)
    if write_path and stop.write_happened != "unknown":  # a refused write may have landed: it stays "sent"
        WRITES[write_path] = "rejected"
    if isinstance(stop, LoggedOut):
        pacer().halt("bot_wall")
        return Failure("bot_wall", 5, http=stop.reply.status)
    return Failure(stop.verdict, 5, http=stop.reply.status)


def block(cool, retry_after, http, error="rate_limited"):
    """Persist a cool-down (Retry-After seconds or HTTP date, at least 60 s) and stop."""
    cool(error, retry_after)
    raise Failure(error, 5, http=http)


def halt(error, http=None, retry_after=None):
    """A durable stop outside a paced request (waiting room, doctor, drift): same cool-down file, same lock."""
    pacer().halt(error, retry_after)
    raise Failure(error, 5, http=http)


def lapse_failure(location, status):
    target = urlsplit(location or "")
    if target.hostname == "accounts.infojobs.net" and target.path.startswith("/oauth/user/authorize"):
        raise Failure("session_lapsed", 3, http=status, data=location)  # legacy cookies gone, SSO may be alive: resuming() tries it
    if target.hostname == "login.infojobs.net" or re.search(r"(?:login|sign-in|signin|oauth)", target.path, re.I):
        raise Failure("login_required", 3, http=status)


def unauthenticated(origin, write):
    """A 401 from the site's own origin means its cookies lapsed and the SSO may be alive: resuming() tries once.
    Gateways and writes keep the plain failure (a write is never retried)."""
    if origin == ORIGIN and not write:
        return Failure("session_lapsed", 3, http=401, data=AUTHORIZE)
    return Failure("auth_or_challenge", 3, http=401)



# --- HTTP transport: a cookie jar filled by `infojobs auth login` (password sign-in) ---

# the user's Chrome user-data dir: its Cookies file is read from disk (no browser started) for the session cookies.
CHROME_PROFILE = os.path.expanduser(setting("INFOJOBS_CHROME_PROFILE", "~/.config/google-chrome"))
COOKIE_DOMAIN = "infojobs.net"


# Default: the user's Chrome's own User-Agent.
USER_AGENT = setting("INFOJOBS_USER_AGENT") or user_agent(CHROME_PROFILE)


def profile():
    """INFOJOBS_PROFILE=ALT selects INFOJOBS_ALT_EMAIL / _PASSWORD and its own cookie file; unset = the default account."""
    return re.sub(r"[^A-Z0-9]+", "_", setting("INFOJOBS_PROFILE").upper()).strip("_")


def credential(kind):
    """INFOJOBS_[<PROFILE>_]EMAIL|PASSWORD from the environment only (never the config file, never argv)."""
    return os.environ.get("INFOJOBS_" + (profile() + "_" if profile() else "") + kind, "")


def jar_file():
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "infojobs-cli" / (
        f"cookies-{profile().lower()}.json" if profile() else "cookies.json")


def import_cookies(entries):
    """Validate a cookie list (name, value, domain, path, secure, expires) and keep only InfoJobs' cookies, 0600."""
    keep = [e for e in entries if isinstance(e, dict) and isinstance(e.get("name"), str) and isinstance(e.get("value"), str)
            and str(e.get("domain", "")).lstrip(".").endswith(COOKIE_DOMAIN)] if isinstance(entries, list) else []
    if not keep:
        raise Failure("invalid_cookie_file", 2)
    save_jar(keep)
    return len(keep)


def wall_file():
    return jar_file().with_name("wall.json")


def import_wall(entries):
    """Keep only the legacy-page session cookie of a cookie list (not tied to the account; every profile shares it). Accepts a cookie list or {"cookies": [...]}."""
    entries = entries.get("cookies") if isinstance(entries, dict) else entries
    keep = [e for e in entries if isinstance(e, dict) and e.get("name") == "reese84" and isinstance(e.get("value"), str)
            and str(e.get("domain", "")).lstrip(".").endswith(COOKIE_DOMAIN)] if isinstance(entries, list) else []
    if not keep:
        raise Failure("invalid_cookie_file", 2)
    save_jar(keep, wall_file())
    return len(keep)


def refresh_wall():
    """Save the user's Chrome session cookie (its profile files, no browser) as wall.json; True only when it differs from the one saved (a repeat of the same cookie cannot help)."""
    return renew_from_chrome(wall_file(), CHROME_PROFILE, COOKIE_DOMAIN, names={"reese84"})


def wall_live(entries):
    return any(e.get("name") == "reese84" and (not e.get("expires") or e["expires"] <= 0 or e["expires"] > time.time()) for e in entries if isinstance(e, dict))


def save_jar(entries, path=None):
    write_jar(path or jar_file(), entries)


def load_jar():
    try:
        entries = json.loads(jar_file().read_text())
    except OSError:
        raise Failure("login_required", 3) from None
    except ValueError:
        raise Failure("invalid_cookie_file", 2) from None
    wall = read_jar(wall_file())
    global _wall_checked
    if not wall_live(wall) and not _wall_checked:  # no cookie yet, or it lapsed: take the user's Chrome once per command
        _wall_checked = True
        if refresh_wall():
            wall = read_jar(wall_file())
    names = {e.get("name") for e in wall}  # the wall file wins: a copy saved in the jar goes stale after a renewal
    return jar_from_entries([e for e in entries if e.get("name") not in names] + wall)


def browser_headers(referrer, *, document=False, api=False):  # api = cross-origin gateway call
    major = re.search(r"Chrome/(\d+)", USER_AGENT)
    version = major.group(1) if major else "0"
    headers = {
        "User-Agent": USER_AGENT, "Accept-Language": "es-ES,es;q=0.9,en;q=0.8", "Referer": referrer or ORIGIN + "/",
        "sec-ch-ua": f'"Chromium";v="{version}", "Not-A.Brand";v="24", "Google Chrome";v="{version}"',
        "sec-ch-ua-mobile": "?0", "sec-ch-ua-platform": '"Linux"',
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8" if document else "*/*",
        "Sec-Fetch-Site": "same-site" if api else "same-origin",
    }
    if document:
        headers.update({"Sec-Fetch-Dest": "document", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-User": "?1", "Upgrade-Insecure-Requests": "1"})
    else:
        headers.update({"Sec-Fetch-Dest": "empty", "Sec-Fetch-Mode": "cors"})
    if api:
        headers["Origin"] = ORIGIN
    return headers


def decode_body(raw, content_type):
    """The legacy pages send "charset=windows-1252" but their bytes are the ISO-8859-15 of their <meta> (same rule as the in-page fetch)."""
    charset = (re.search(rb"<meta[^>]*charset\s*=\s*[\"']?([\w-]+)", raw[:8192], re.I) if "html" in content_type.lower() else None)
    charset = charset.group(1).decode("ascii") if charset else (re.search(r"charset\s*=\s*[\"']?([\w-]+)", content_type, re.I) or [None, "utf-8"])[1]
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def http_document(url, fields):
    """Read one top-level document: no redirects followed, same stop rules."""
    headers = browser_headers(None, document=True)
    body = None
    if fields is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        body = form_encoded(fields.items()).encode("ascii")
    try:
        reply = site().request("GET" if body is None else "POST", url, headers, body, idempotent=True)  # the search POST is a read
    except (Blocked, LoggedOut) as stop:
        raise stopped(stop) from None
    except OSError:
        raise Failure("request_failed", 3) from None
    if 300 <= reply.status < 400 and reply.status != 304:
        destination = urlsplit(urljoin(url, reply.headers.get("location", "")))
        lapse_failure(destination.geturl(), reply.status)
        return {"http": reply.status, "location": destination._replace(query="", fragment="").geturl()}
    if reply.status == 401:
        raise Failure("auth_or_challenge", 3, http=reply.status)
    if reply.status != 200:
        raise Failure("http_error", 4, http=reply.status)
    return {"http": reply.status, "body": decode_body(reply.body, reply.headers.get("content-type", ""))}


LOGIN_PAGE = ORIGIN + "/candidate/candidate-login/candidate-login.xhtml"
LOGIN_API = ORIGIN + "/webapp/1/iam-candidate/login"


def password_login():
    """Sign in over plain HTTP with the profile's email and password (what the login page's own script posts) and keep the cookies.
    A wrong password stops for an hour: retrying could lock the account. So does a request for a code: each repeat would send another one."""
    email, password = credential("EMAIL"), credential("PASSWORD")
    if not (email and password):
        raise Failure("login_required", 3)
    jar = http.cookiejar.CookieJar()
    with paced() as cool:
        def refused(status, reply, raw):
            if stop := redirect_stop(reply.get("location")):  # the waiting room
                block(cool, reply.get("retry-after"), status, stop)
            if status in (403, 405, 429) or reply.get("cf-mitigated") == "challenge" or page_block(raw[:12000].decode("latin-1")):
                block(cool, reply.get("retry-after"), status, block_kind(status, reply.get("cf-mitigated") == "challenge"))
        try:
            status, reply, _page = site().send(jar, "GET", LOGIN_PAGE, browser_headers(None, document=True))
            refused(status, reply, b"")  # a blocked login page: the password is not posted
            count().take(deadline=time.time() + 120, over_cap=PROVING)  # the turn counted the page; this is a second request of it
            body = json.dumps({"username": email, "usernameEncrypted": False, "password": password, "rememberMe": True,
                               "mfa": {"type": "code", "code": None}}).encode()
            status, reply, raw = site().send(jar, "POST", LOGIN_API, {
                **browser_headers(LOGIN_PAGE), "Accept": "application/json, text/plain, */*",
                "Content-Type": "application/json;charset=utf-8", "Origin": ORIGIN}, body)
        except OSError:
            raise Failure("login_failed", 4) from None
        refused(status, reply, raw)
        try:
            answer = json.loads(raw)
        except ValueError:
            answer = {}
        if status == 400 and answer.get("code") == "BadCredentials":
            block(cool, 3600, status, "bad_credentials")
        if status == 400 and answer.get("code") == "MfaRequiredByCode":
            block(cool, 3600, status, "mfa_required")
        if status != 200 or "redirectUrl" not in answer:
            raise Failure("login_failed", 4, http=status, data={"code": answer.get("code")})
    save_jar(entries_from_jar(jar))


def http_resume(authorize_url):
    """The OAuth authorize URL the legacy site bounced to, followed hop by hop with the jar (the SSO cookies renew the legacy ones)."""
    with paced() as cool:
        jar = load_jar()
        url = authorize_url
        for hop in range(8):
            if hop:
                count().take(deadline=time.time() + 120, over_cap=PROVING)  # the turn counted the first one
            try:
                status, reply, _raw = site().send(jar, "GET", url, browser_headers(None, document=True))
            except OSError:
                raise Failure("request_failed", 3) from None
            if status in (403, 405, 429):  # a refusal is no lost session: signing in again would only insist
                save_jar(entries_from_jar(jar))  # the hops before it may have renewed the cookies
                block(cool, reply.get("retry-after"), status, block_kind(status, reply.get("cf-mitigated") == "challenge"))
            if not (300 <= status < 400 and reply.get("location")):
                break
            url = urljoin(url, reply["location"])
        save_jar(entries_from_jar(jar))
        if stop := redirect_stop(url):
            block(cool, None, status, stop)
        lapse_failure(url, status)
        if urlsplit(url).hostname != urlsplit(ORIGIN).hostname:
            raise Failure("login_required", 3, http=status)


def resume_session(authorize_url):
    """The legacy site's cookies lapsed but the account SSO may still be alive: follow the OAuth authorize URL it
    redirected to with the jar; only that URL renews them (the dashboard shows the sign-in form instead)."""
    return http_resume(authorize_url)


def resuming(call):
    """Run a read. If InfoJobs bounced it to the OAuth authorize URL, resume the session once; if the session is gone
    (no cookies, or the SSO is dead too) sign in with the profile's password; then retry once."""
    try:
        return call()
    except Failure as lapsed:
        if lapsed.error not in ("session_lapsed", "login_required"):
            raise
        authorize_url = lapsed.data if lapsed.error == "session_lapsed" else None
    try:
        if authorize_url is None:
            raise Failure("login_required", 3)
        resume_session(authorize_url)
    except Failure as dead:
        if dead.error != "login_required" or not credential("PASSWORD"):
            raise
        password_login()
    try:
        return call()
    except Failure as again:
        if again.error == "session_lapsed":  # still bounced after the sign-in: the account itself is refused
            raise Failure("auth_or_challenge" if again.http == 401 else "login_required", 3, http=again.http) from None
        raise


def document_request(path, *, origin=ORIGIN, fields=None):
    """Read one top-level document without loading scripts, redirects or form actions."""
    allowed = {
        (ORIGIN, "/candidate/cv-views/companies.xhtml"),
        (ORIGIN, "/candidate/dashboard.xhtml"),
        (ORIGIN, "/candidate/help/index.xhtml"),
        (ORIGIN, LEGACY_SEARCH),
        (ACCOUNTS, "/security/accounts/login-modify/email-responsive.xhtml"),
        (ACCOUNTS, "/security/accounts/login-modify/password-responsive.xhtml"),
    }
    if (origin, urlsplit(path).path) not in allowed or (fields is not None and (origin, path) != (ORIGIN, LEGACY_SEARCH)):
        raise Failure("unsupported_request", 2)
    return resuming(lambda: http_document(origin + path, fields))


def token_timestamps(token):
    """Read only scheduling hints from the JWT. InfoJobs verifies the token when used."""
    if not isinstance(token, str) or not re.fullmatch(r"[\w-]+\.[\w-]+\.[\w-]+", token):
        raise ValueError("invalid token format")
    payload = token.split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    expires = claims["exp"]
    if type(expires) not in (int, float):
        raise ValueError("invalid expiry")
    return claims.get("iat"), expires


def refresh_access_token():
    global _access_token
    try:
        token = json.loads(request_once(AUTH_REFRESH))["token"]
        _, expires = token_timestamps(token)
        if expires <= time.time():
            raise ValueError("expired token")
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Failure("auth_or_challenge", 3, http=401) from None
    _access_token = token, expires
    return token


def request(path, *, origin=ORIGIN, **kwargs):
    if origin == ORIGIN or PREVIEW or kwargs.get("fields") is not None:
        return request_once(path, origin=origin, **kwargs)
    if _access_token is not None:
        token, expires = _access_token
        if expires <= time.time() + max(30, MIN_READ_INTERVAL + 18):
            token = refresh_access_token()
    else:
        token = None
    try:
        return request_once(path, origin=origin, bearer=token, **kwargs)
    except Failure as exc:
        if exc.http != 401:
            raise
    return request_once(path, origin=origin, bearer=refresh_access_token(), **kwargs)


def request_once(*args, **kwargs):
    return resuming(lambda: fetch_once(*args, **kwargs))


def fetch_once(path, *, origin=ORIGIN, fields=None, referrer=None, binary=False, bearer=None):
    if (
        origin not in (ORIGIN, GATEWAY, WEB_GATEWAY) or not path.startswith("/")
        or path.startswith("//") or "\\" in path
        or (fields is not None and (origin != ORIGIN or path not in {
            CV_UPDATE, PROFILE_UPDATE, APPLY_POST, PROVINCE_LOOKUP, BLOCK_COMPANY_LOOKUP, CONSENT_ACCEPT,
        } | FORM_WRITES))
        or (referrer is not None and (
            path.split("?")[0] not in {APPLY_POST, CONSENT_CHECK, CONSENT_ACCEPT}
            or not referrer.startswith(APPLY_FORM + "?")))
    ):
        raise Failure("unsupported_request", 2)
    write = fields is not None and path in WRITE_PATHS
    api = origin != ORIGIN or path == AUTH_REFRESH
    headers = {**browser_headers(ORIGIN + referrer if referrer else None, api=origin != ORIGIN),
               **({"X-Adevinta-Channel": "web", "X-Schibsted-Tenant": "infojobs", "portalId": "0"} if api else {}),
               **({"X-Adevinta-Bearer": bearer} if bearer else {}),
               **({"X-Requested-With": "XMLHttpRequest"} if path.split("?")[0] in {CONSENT_CHECK, CONSENT_ACCEPT} else {})}
    body = None
    if fields is not None:
        media_type, body = form_body(fields, path == PROFILE_UPDATE)
        headers.update({"Content-Type": media_type, "Origin": ORIGIN})
    if write:
        WRITES[path] = "sent"
    try:
        reply = site().request("GET" if body is None else "POST", origin + path, headers, body, idempotent=not write)  # a write is never repeated
    except (Blocked, LoggedOut) as stop:
        raise stopped(stop, path if write else None) from None
    except (Failure, NotInstalled):  # no usable session file, or not an installed copy: nothing was sent
        WRITES.pop(path, None)
        raise
    except OSError:
        if write:
            raise Failure("write_unverified", 4) from None  # the bytes may have left (timeout, cut)
        raise Failure("fetch_failed", 3) from None
    status = reply.status
    if 300 <= status < 400 and status != 304:
        if write:
            raise Failure("write_unverified", 4)
        lapse_failure(reply.headers.get("location"), status)
        raise Failure("redirect_unexpected", 4, http=status)
    if write and (status >= 500 or status in (304, 408)):
        raise Failure("write_unverified", 4, http=status)
    if write:
        WRITES[path] = "landed" if 200 <= status < 300 else "rejected"
    if status == 401 or (path == AUTH_REFRESH and status == 406):  # 406 "User non authenticated"
        raise unauthenticated(origin, write)
    if not 200 <= status < 300:
        raise Failure("http_error", 4, http=status)
    return reply.body if binary else decode_body(reply.body, reply.headers.get("content-type", ""))


def write_json(method, path, *, origin, body=None):
    """One JSON write of a `--confirm` command (cover letters, CV experiences): only the routes in JSON_WRITES, once, never repeated."""
    if method not in ("POST", "PUT", "DELETE") or not any(origin == host and rx.fullmatch(path) for rx, host in JSON_WRITES):
        raise Failure("unsupported_request", 2)
    token = csrf = None
    if origin != ORIGIN:
        token = _access_token[0] if _access_token and _access_token[1] > time.time() + 30 else refresh_access_token()
        csrf = gateway_csrf(origin, token)
    return resuming(lambda: json_once(method, path, origin, body, token, csrf))


def gateway_headers(origin, bearer):
    return {**browser_headers(None, api=True), "Origin": ORIGIN, "X-Adevinta-Channel": "web", "X-Schibsted-Tenant": "infojobs", "portalId": "0", "X-Adevinta-Bearer": bearer}


def gateway_csrf(origin, bearer):
    """The gateway refuses a POST, PUT or DELETE (412) without X-Adevinta-Csrf-Token; the web client takes it from the answer to a GET of /api/session/validate marked csrf_renew."""
    try:
        reply = site().request("GET", origin + "/api/session/validate", {**gateway_headers(origin, bearer), "csrf_renew": "true"}, None, idempotent=True)
    except (Blocked, LoggedOut) as stop:
        raise stopped(stop) from None
    except OSError:
        raise Failure("fetch_failed", 3) from None
    token = reply.headers.get("x-adevinta-csrf-token")
    if not token:
        raise Failure("csrf_missing", 4, http=reply.status)
    return token


def json_once(method, path, origin, body, bearer, csrf=None):
    api = origin != ORIGIN
    headers = {**(gateway_headers(origin, bearer) if api else browser_headers(None, api=False)), "Origin": ORIGIN, **({"X-Adevinta-Csrf-Token": csrf} if csrf else {})}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json;charset=utf-8"
        data = json.dumps(body).encode()  # \u escapes: InfoJobs stored raw UTF-8 accents broken
    WRITES[path] = "sent"
    try:
        reply = site().request(method, origin + path, headers, data, idempotent=False)
    except (Blocked, LoggedOut) as stop:
        raise stopped(stop, path) from None
    except (Failure, NotInstalled):  # no usable session file, or not an installed copy: nothing was sent
        WRITES.pop(path, None)
        raise
    except OSError:
        raise Failure("write_unverified", 4) from None  # the bytes may have left (timeout, cut)
    status = reply.status
    if 300 <= status < 400 or status >= 500 or status == 408:
        raise Failure("write_unverified", 4, http=status)
    WRITES[path] = "landed" if 200 <= status < 300 else "rejected"
    if status == 401:
        raise unauthenticated(origin, True)
    if not 200 <= status < 300:
        raise Failure("http_error", 4, http=status, data={"upstream_body": decode_body(reply.body, reply.headers.get("content-type", ""))[:600]})  # the site's own reason for a 4xx
    return decode_body(reply.body, reply.headers.get("content-type", ""))
