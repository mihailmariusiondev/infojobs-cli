"""Paced requests made in a signed-in Chrome tab, using its live session."""

import base64
import fcntl
import http.cookiejar
import json
import os
import random
import re
import time
import unicodedata
from contextlib import closing, contextmanager
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote_plus, urljoin, urlsplit
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4

from websocket import WebSocketException, create_connection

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


PORT = setting("INFOJOBS_CDP_PORT", "9222")  # DevTools port of the signed-in Chrome
CDP = f"http://127.0.0.1:{PORT}"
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
WRITE_PATHS = {CV_UPDATE, PROFILE_UPDATE, APPLY_POST, CONSENT_ACCEPT}
# Write stage -> sent | landed | rejected, so a later failure never hides an earlier landed write.
WRITES = {}
# Set by preview paths: no token refresh while previewing.
PREVIEW = False


def write_happened():
    """True if any write landed, None if one was sent without a receipt, False otherwise."""
    states = set(WRITES.values())
    return True if "landed" in states else None if "sent" in states else False


class Failure(Exception):
    def __init__(self, error, code=1, *, http=None, data=None):
        self.error = error
        self.code = code
        self.http = http
        self.data = data


@contextmanager
def cdp_lock():
    path = setting("INFOJOBS_CDP_LOCK")
    if not path:
        yield
        return
    with open(path, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def tabs():
    try:
        with cdp_lock(), build_opener(ProxyHandler({})).open(f"{CDP}/json/list", timeout=5) as response:
            targets = json.load(response)
        return [target for target in targets if target.get("type") == "page"]
    except (OSError, ValueError, TypeError, AttributeError):
        raise Failure("chrome_unreachable", 3) from None


_owned_tab = None
_access_token = None
_interval = setting("INFOJOBS_READ_INTERVAL", "0")
MIN_READ_INTERVAL = int(_interval) if _interval.isdecimal() else 0


def open_tab():
    opener = build_opener(ProxyHandler({}))
    try:
        with cdp_lock(), opener.open(Request(CDP + "/json/new?about:blank", method="PUT"), timeout=5) as response:
            target = json.load(response)
        if re.fullmatch(r"[A-F0-9]{32}", target["id"]):
            return target
    except (OSError, ValueError, KeyError, TypeError):
        pass
    raise Failure("chrome_unreachable", 3)


def close_tab(target):
    try:
        with cdp_lock(), build_opener(ProxyHandler({})).open(CDP + "/json/close/" + target["id"], timeout=5):
            pass
    except OSError:
        pass  # Chrome may already have closed the target.


@contextmanager
def browser_session():
    """Create the site's tab only when needed and release it on every exit path."""
    global _owned_tab, _access_token
    try:
        yield
    finally:
        if _owned_tab is not None:
            close_tab(_owned_tab)
            _owned_tab = None
        _access_token = None


def current_page():
    global _owned_tab
    if _owned_tab is None:
        if any(urlsplit(target["url"]).hostname == "infojobs.queue-fair.net" for target in tabs()):
            halt("queue_fair")
        with paced_request() as pace:
            _owned_tab = open_tab()
            result = read_document(_owned_tab, ORIGIN + "/", None, pace)
            if "location" in result:
                raise Failure("redirect_check_chrome", 4, http=result["http"])
    return _owned_tab


def evaluate(target, expression, url):
    uri = f"ws://127.0.0.1:{PORT}/devtools/page/{target['id']}"
    try:
        with cdp_lock(), closing(create_connection(uri, suppress_origin=True, timeout=22)) as ws:
            ws.send(json.dumps({"id": 1, "method": "Network.enable"}))
            while (event := json.loads(ws.recv())).get("id") != 1:
                continue
            if "error" in event:
                raise Failure("chrome_request_failed", 3)
            ws.send(json.dumps({
                "id": 2, "method": "Runtime.evaluate",
                "params": {"expression": expression, "awaitPromise": True, "returnByValue": True},
            }))
            request_id = None
            headers, status = {}, None
            while (event := json.loads(ws.recv())).get("id") != 2:
                params = event.get("params", {})
                method = event.get("method")
                if method == "Network.requestWillBeSent" and params["request"]["url"] == url:
                    request_id = params["requestId"]
                elif method == "Network.responseReceivedExtraInfo" and params["requestId"] == request_id:
                    headers, status = params["headers"], params["statusCode"]
                elif method == "Network.responseReceived" and params["requestId"] == request_id and not headers:
                    headers, status = params["response"]["headers"], params["response"]["status"]
            result = event["result"]["result"]["value"]
            headers = {key.lower(): value for key, value in headers.items()}
            if status and (result.get("kind") in ("opaque", "opaqueredirect") or result.get("error") == "fetch_failed"):
                result.update(networkStatus=status, location=headers.get("location"))
            if status in (403, 429) or headers.get("cf-mitigated") == "challenge":
                result.update(networkStatus=status, retryAfter=headers.get("retry-after"),
                              challenge=headers.get("cf-mitigated") == "challenge")
            return result
    except (OSError, WebSocketException, KeyError, ValueError):
        raise Failure("chrome_request_failed", 3) from None


# Typographic characters outside ISO-8859-15. The site stored them as literal "&#8211;" (IJ-10), and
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


def cooldown_file():
    """Pacing clock and cool-down: in XDG_STATE_HOME so a reboot does not wipe an active cool-down."""
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "infojobs-cli"
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    return state / "rate"


@contextmanager
def paced_request():
    rate_path = cooldown_file()
    with rate_path.open("a+", encoding="ascii") as pace:
        fcntl.flock(pace, fcntl.LOCK_EX)
        pace.seek(0)
        if float(pace.read() or "0") > time.time():
            raise Failure("retry_after", 5)
        last = rate_path.with_name("last-read")
        delay = MIN_READ_INTERVAL - (time.time() - last.stat().st_mtime) if last.exists() else 0
        time.sleep(max(delay, random.uniform(1, 3)))
        try:
            yield pace
        finally:
            last.touch()


def block_kind(status, challenge=False):
    """What to call a stop: only a seen challenge marker says «challenge»; a bare 403 is «blocked»."""
    return "rate_limited" if status == 429 else "challenge" if challenge else "blocked"


def page_block(text):
    """The error code for a block page by its title («Just a moment» is a challenge; Access Denied and the queue are not), else None.
    «No podemos identificar tu navegador» is the bot wall that wants the `reese84` token (auth wall)."""
    if "No podemos identificar tu navegador" in text[:60000] and "<html" in text[:300].lower():
        return "bot_wall"
    m = re.search(r"<title>[^<]*(Just a moment|Access Denied|Queue-Fair)", text[:12000], re.I)
    return m and ("challenge" if m.group(1).lower() == "just a moment" else "blocked")


def block(pace, retry_after, http, error="rate_limited"):
    """403/429/challenge: persist a cool-down (Retry-After seconds or HTTP date, at least 60 s) and stop."""
    raw = str(retry_after or "").strip()
    try:
        delay = int(raw) if raw.isdecimal() else parsedate_to_datetime(raw).timestamp() - time.time()
    except (TypeError, ValueError):
        delay = 0
    pace.seek(0)
    pace.truncate()
    pace.write(str(time.time() + max(60, delay)))
    pace.flush()
    raise Failure(error, 5, http=http)


def halt(error, http=None, retry_after=None):
    """A durable stop outside a paced request (waiting room, doctor, drift): same cool-down file, same lock."""
    with cooldown_file().open("a+", encoding="ascii") as pace:
        fcntl.flock(pace, fcntl.LOCK_EX)
        block(pace, retry_after, http, error)


def redirect_failure(pace, location, status):
    target = urlsplit(location or "")
    if target.hostname == "accounts.infojobs.net" and target.path.startswith("/oauth/user/authorize"):
        raise Failure("session_lapsed", 3, http=status, data=location)  # legacy cookies gone, SSO may be alive: resuming() tries it
    if target.hostname == "infojobs.queue-fair.net" or target.path.startswith("/lavelada"):
        block(pace, None, status, "queue_fair")
    if re.search(r"(?:challenge|cdn-cgi)", target.path, re.I):
        block(pace, None, status, "challenge")
    if target.hostname == "login.infojobs.net" or re.search(r"(?:login|sign-in|signin|oauth)", target.path, re.I):
        raise Failure("login_required", 3, http=status)


def unauthenticated(origin, write):
    """A 401 from the site's own origin means its cookies lapsed and the SSO may be alive: resuming() tries once.
    Gateways and writes keep the plain failure (a write is never retried)."""
    if origin == ORIGIN and not write:
        return Failure("session_lapsed", 3, http=401, data=AUTHORIZE)
    return Failure("auth_or_challenge", 3, http=401)



# --- HTTP transport: the same requests without Chrome, from a cookie file imported once (`infojobs auth login`) ---

USER_AGENT = setting("INFOJOBS_USER_AGENT", "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36")
COOKIE_DOMAIN = "infojobs.net"


def profile():
    """INFOJOBS_PROFILE=TEST_A selects INFOJOBS_TEST_A_EMAIL / _PASSWORD and its own cookie file; unset = the default account."""
    return re.sub(r"[^A-Z0-9]+", "_", setting("INFOJOBS_PROFILE").upper()).strip("_")


def credential(kind):
    """INFOJOBS_[<PROFILE>_]EMAIL|PASSWORD from the environment only (never the config file, never argv)."""
    return os.environ.get("INFOJOBS_" + (profile() + "_" if profile() else "") + kind, "")


def jar_file():
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "infojobs-cli" / (
        f"cookies-{profile().lower()}.json" if profile() else "cookies.json")


def http_mode():
    """INFOJOBS_TRANSPORT=http (default) or chrome (legacy: every request runs in a signed-in Chrome tab)."""
    return setting("INFOJOBS_TRANSPORT", "http") != "chrome"


def cookie_entries(jar):
    return [{"name": c.name, "value": c.value, "domain": c.domain, "path": c.path, "secure": c.secure,
             "expires": c.expires if c.expires else -1} for c in jar]


def import_cookies(entries):
    """Validate a CDP-shaped cookie list (name, value, domain, path, secure, expires) and keep only InfoJobs' cookies, 0600."""
    keep = [e for e in entries if isinstance(e, dict) and isinstance(e.get("name"), str) and isinstance(e.get("value"), str)
            and str(e.get("domain", "")).lstrip(".").endswith(COOKIE_DOMAIN)] if isinstance(entries, list) else []
    if not keep:
        raise Failure("invalid_cookie_file", 2)
    save_jar(keep)
    return len(keep)


def wall_file():
    return jar_file().with_name("wall.json")


def import_wall(entries):
    """Keep only the `reese84` cookie of a cookie list: InfoJobs' bot wall serves its pages to a client that holds one
    (a token a browser minted for its User-Agent, not tied to the account) and every profile shares it. Accepts a cookie list or {"cookies": [...]}."""
    entries = entries.get("cookies") if isinstance(entries, dict) else entries
    keep = [e for e in entries if isinstance(e, dict) and e.get("name") == "reese84" and isinstance(e.get("value"), str)
            and str(e.get("domain", "")).lstrip(".").endswith(COOKIE_DOMAIN)] if isinstance(entries, list) else []
    if not keep:
        raise Failure("invalid_cookie_file", 2)
    save_jar(keep, wall_file())
    return len(keep)


def save_jar(entries, path=None):
    path = path or jar_file()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(path.name + ".part")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(entries, f)
    os.replace(tmp, path)


def load_jar():
    try:
        entries = json.loads(jar_file().read_text())
    except OSError:
        raise Failure("login_required", 3) from None
    except ValueError:
        raise Failure("invalid_cookie_file", 2) from None
    jar = http.cookiejar.CookieJar()
    try:
        wall = json.loads(wall_file().read_text())
    except (OSError, ValueError):
        wall = []
    entries += [e for e in wall if isinstance(e, dict) and e.get("name") not in {x["name"] for x in entries}]
    for e in entries:
        domain, expires = e["domain"], e.get("expires")
        jar.set_cookie(http.cookiejar.Cookie(0, e["name"], e["value"], None, False, domain, True, domain.startswith("."),
                                             e.get("path", "/"), True, bool(e.get("secure")), expires if expires and expires > 0 else None,
                                             not expires or expires <= 0, None, None, {}))
    return jar


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # a 3xx is read, never followed: the callers decide


def http_send(jar, method, url, headers, body=None):
    """One request; returns (status, lower-cased headers, bytes). Cookies go in and out through the jar."""
    opener = build_opener(ProxyHandler({}), NoRedirect, HTTPCookieProcessor(jar))
    try:
        reply = opener.open(Request(url, data=body, method=method, headers=headers), timeout=18)
    except HTTPError as error:
        reply = error
    with reply:
        return reply.status, {key.lower(): value for key, value in reply.headers.items()}, reply.read()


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


def http_fetch(spec):
    """The result dict the in-page fetch returns, from a plain request (reads and writes)."""
    jar = load_jar()
    before = cookie_entries(jar)
    cross_site = urlsplit(spec["url"]).hostname != urlsplit(ORIGIN).hostname
    headers = {**browser_headers(spec["referrer"], api=cross_site),
               **({"X-Adevinta-Channel": "web", "X-Schibsted-Tenant": "infojobs", "portalId": "0"} if spec["api"] else {}),
               **({"X-Adevinta-Bearer": spec["bearer"]} if spec["bearer"] else {}),
               **({"X-Requested-With": "XMLHttpRequest"} if spec["xhr"] else {}),
               **({"Content-Type": spec["contentType"], "Origin": ORIGIN} if spec["contentType"] else {})}
    try:
        status, reply, raw = http_send(jar, "GET" if spec["body"] is None else "POST", spec["url"], headers,
                                       None if spec["body"] is None else bytes(spec["body"]))
    except OSError:
        return {"error": "fetch_failed"}
    if cookie_entries(jar) != before:
        save_jar(cookie_entries(jar))
    result = {"status": status, "kind": "basic", "retryAfter": reply.get("retry-after"), "challenge": reply.get("cf-mitigated") == "challenge",
              "body": base64.b64encode(raw).decode("ascii") if spec["binary"] and 200 <= status < 300 else decode_body(raw, reply.get("content-type", ""))}
    if 300 <= status < 400 and status != 304:
        result.update(status=0, kind="opaqueredirect", networkStatus=status, location=reply.get("location"))
    return result


def http_document(url, fields, pace):
    """Read one top-level document like read_document does through Chrome: no redirects followed, same stop rules."""
    jar = load_jar()
    before = cookie_entries(jar)
    headers = browser_headers(None, document=True)
    body = None
    if fields is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        body = form_encoded(fields.items()).encode("ascii")
    try:
        status, reply, raw = http_send(jar, "GET" if body is None else "POST", url, headers, body)
    except OSError:
        raise Failure("chrome_request_failed", 3) from None
    if cookie_entries(jar) != before:
        save_jar(cookie_entries(jar))
    if 300 <= status < 400 and status != 304:
        destination = urlsplit(urljoin(url, reply.get("location", "")))
        redirect_failure(pace, destination.geturl(), status)
        return {"http": status, "location": destination._replace(query="", fragment="").geturl()}
    if status in (403, 429) or reply.get("cf-mitigated") == "challenge":
        block(pace, reply.get("retry-after"), status, block_kind(status, reply.get("cf-mitigated") == "challenge"))
    if status == 401:
        raise Failure("auth_or_challenge", 3, http=status)
    if status != 200:
        raise Failure("http_error", 4, http=status)
    text = decode_body(raw, reply.get("content-type", ""))
    if page_block(text):
        block(pace, None, status, page_block(text))
    return {"http": status, "body": text}


LOGIN_PAGE = ORIGIN + "/candidate/candidate-login/candidate-login.xhtml"
LOGIN_API = ORIGIN + "/webapp/1/iam-candidate/login"


def password_login():
    """Sign in over plain HTTP with the profile's email and password (what the login page's own script posts) and keep the cookies.
    A wrong password stops for an hour: retrying could lock the account."""
    email, password = credential("EMAIL"), credential("PASSWORD")
    if not (email and password):
        raise Failure("login_required", 3)
    jar = http.cookiejar.CookieJar()
    with paced_request() as pace:
        try:
            http_send(jar, "GET", LOGIN_PAGE, browser_headers(None, document=True))
            body = json.dumps({"username": email, "usernameEncrypted": False, "password": password, "rememberMe": True,
                               "mfa": {"type": "code", "code": None}}).encode()
            status, reply, raw = http_send(jar, "POST", LOGIN_API, {
                **browser_headers(LOGIN_PAGE), "Accept": "application/json, text/plain, */*",
                "Content-Type": "application/json;charset=utf-8", "Origin": ORIGIN}, body)
        except OSError:
            raise Failure("login_failed", 4) from None
        if status in (403, 405, 429) or reply.get("cf-mitigated") == "challenge" or page_block(raw[:12000].decode("latin-1")):
            block(pace, reply.get("retry-after"), status, block_kind(status, reply.get("cf-mitigated") == "challenge"))
        try:
            answer = json.loads(raw)
        except ValueError:
            answer = {}
        if status == 400 and answer.get("code") == "BadCredentials":
            block(pace, 3600, status, "bad_credentials")
        if status != 200 or "redirectUrl" not in answer:
            raise Failure("login_failed", 4, http=status, data={"code": answer.get("code")})
    save_jar(cookie_entries(jar))


def http_resume(authorize_url):
    """The OAuth authorize URL the legacy site bounced to, followed hop by hop with the jar (the SSO cookies renew the legacy ones)."""
    with paced_request() as pace:
        jar = load_jar()
        url = authorize_url
        for _ in range(8):
            try:
                status, reply, _raw = http_send(jar, "GET", url, browser_headers(None, document=True))
            except OSError:
                raise Failure("chrome_request_failed", 3) from None
            if not (300 <= status < 400 and reply.get("location")):
                break
            url = urljoin(url, reply["location"])
        save_jar(cookie_entries(jar))
        redirect_failure(pace, url, status)
        if urlsplit(url).hostname != urlsplit(ORIGIN).hostname:
            raise Failure("login_required", 3, http=status)


def resume_session(authorize_url):
    """The legacy site's cookies lapsed but the account SSO may still be alive: one top-level load of the
    authorize URL it redirected to lets Chrome follow the OAuth redirects (fetch with redirect=manual cannot)
    and set them again. Only loading that URL works: the dashboard shows the sign-in form instead."""
    if http_mode():
        return http_resume(authorize_url)
    with paced_request() as pace:
        target = open_tab()
        try:
            uri = f"ws://127.0.0.1:{PORT}/devtools/page/{target['id']}"
            with cdp_lock(), closing(create_connection(uri, suppress_origin=True, timeout=22)) as ws:
                ws.send(json.dumps({"id": 1, "method": "Page.enable"}))
                ws.send(json.dumps({"id": 2, "method": "Page.navigate", "params": {"url": authorize_url}}))
                while json.loads(ws.recv()).get("method") != "Page.loadEventFired":
                    continue
                ws.send(json.dumps({"id": 3, "method": "Runtime.evaluate",
                                    "params": {"expression": "location.href", "returnByValue": True}}))
                while (event := json.loads(ws.recv())).get("id") != 3:
                    continue
            href = event["result"]["result"]["value"]
        except (OSError, WebSocketException, KeyError, ValueError):
            raise Failure("chrome_request_failed", 3) from None
        finally:
            close_tab(target)
        redirect_failure(pace, href, 302)
        if urlsplit(href).hostname != urlsplit(ORIGIN).hostname:
            raise Failure("login_required", 3, http=302)  # the SSO is dead too: a real sign-in is needed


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
        if dead.error != "login_required" or not http_mode() or not credential("PASSWORD"):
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
    def read():
        if http_mode():
            with paced_request() as pace:
                return http_document(origin + path, fields, pace)
        with paced_request() as pace:
            target = open_tab()
            try:
                return read_document(target, origin + path, fields, pace)
            finally:
                close_tab(target)
    return resuming(read)


def read_document(target, url, fields, pace):
    uri = f"ws://127.0.0.1:{PORT}/devtools/page/{target['id']}"
    try:
        with cdp_lock(), closing(create_connection(uri, suppress_origin=True, timeout=18)) as ws:
            def send(seq, operation, **params):
                ws.send(json.dumps({"id": seq, "method": operation, "params": params}))

            send(1, "Network.enable")
            send(2, "Fetch.enable", patterns=[{"urlPattern": "*"}])
            while (event := json.loads(ws.recv())).get("id") != 2:
                continue
            if "error" in event:
                raise Failure("chrome_interception_failed", 3)
            send(3, "Page.navigate", url=url)
            seq = 4
            details = None
            response_id = None
            body_command = None
            document_sent = False
            while True:
                event = json.loads(ws.recv())
                method, params = event.get("method"), event.get("params", {})
                if method == "Fetch.requestPaused":
                    request_data = params["request"]
                    if (not document_sent and params["resourceType"] == "Document"
                            and request_data["method"] == "GET" and request_data["url"] == url):
                        overrides = {}
                        if fields is not None:
                            overrides = {"method": "POST",
                                         "postData": base64.b64encode(form_encoded(fields.items()).encode("ascii")).decode("ascii"),
                                         "headers": [{"name": key, "value": value} for key, value in request_data["headers"].items()
                                                     if key.lower() != "content-type"] +
                                                    [{"name": "Content-Type", "value": "application/x-www-form-urlencoded"}]}
                        send(seq, "Fetch.continueRequest", requestId=params["requestId"], **overrides)
                        document_sent = True
                    else:
                        send(seq, "Fetch.failRequest", requestId=params["requestId"], errorReason="BlockedByClient")
                    seq += 1
                elif method == "Network.requestWillBeSent" and params.get("redirectResponse", {}).get("url") == url:
                    destination = urlsplit(params["request"]["url"])
                    redirect_failure(pace, destination.geturl(), params["redirectResponse"]["status"])
                    return {"http": params["redirectResponse"]["status"],
                            "location": destination._replace(query="", fragment="").geturl()}
                elif method == "Network.responseReceived" and params["response"]["url"] == url:
                    details, response_id = params["response"], params["requestId"]
                    status = details["status"]
                    headers = {key.lower(): value for key, value in details["headers"].items()}
                    if status in (403, 429) or headers.get("cf-mitigated") == "challenge":
                        block(pace, headers.get("retry-after"), status, block_kind(status, headers.get("cf-mitigated") == "challenge"))
                    if status == 401:
                        raise Failure("auth_or_challenge", 3, http=status)
                    if status != 200:
                        raise Failure("http_error", 4, http=status)
                elif method == "Network.loadingFinished" and response_id and params["requestId"] == response_id:
                    body_command = seq
                    send(body_command, "Network.getResponseBody", requestId=response_id)
                    seq += 1
                elif body_command is not None and event.get("id") == body_command and "result" in event and "body" in event["result"]:
                    body = event["result"]["body"]
                    if event["result"].get("base64Encoded"):
                        body = base64.b64decode(body).decode("utf-8", errors="replace")
                    if page_block(body):
                        block(pace, None, details["status"], page_block(body))
                    return {"http": details["status"], "body": body}
    except (OSError, WebSocketException, KeyError, ValueError):
        raise Failure("chrome_request_failed", 3) from None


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
        }))
        or (referrer is not None and (
            path.split("?")[0] not in {APPLY_POST, CONSENT_CHECK, CONSENT_ACCEPT}
            or not referrer.startswith(APPLY_FORM + "?")))
    ):
        raise Failure("unsupported_request", 2)
    write = fields is not None and path in WRITE_PATHS
    over_http = http_mode()
    target = None if over_http else current_page()
    with paced_request() as pace:
        spec = {"url": origin + path, "body": None, "contentType": None,
                "referrer": ORIGIN + referrer if referrer else None, "binary": binary,
                "api": origin != ORIGIN or path == AUTH_REFRESH, "bearer": bearer,
                "xhr": path.split("?")[0] in {CONSENT_CHECK, CONSENT_ACCEPT}}
        if fields is not None:
            media_type, body = form_body(fields, path == PROFILE_UPDATE)
            spec.update(body=list(body), contentType=media_type)
        if write:
            WRITES[path] = "sent"
        try:
            if over_http:
                result = http_fetch(spec)
            else:
                result = evaluate(target, fr"""(async () => {{
                if (location.origin !== {json.dumps(ORIGIN)}) return {{error: "tab_changed"}};
                const spec = {json.dumps(spec)};
                try {{
                    const reply = await fetch(spec.url, {{
                        method: spec.body === null ? "GET" : "POST",
                        body: spec.body === null ? undefined : Uint8Array.from(spec.body),
                        headers: {{
                            ...(spec.api ? {{
                                "X-Adevinta-Channel": "web", "X-Schibsted-Tenant": "infojobs", "portalId": "0"
                            }} : {{}}),
                            ...(spec.bearer ? {{"X-Adevinta-Bearer": spec.bearer}} : {{}}),
                            ...(spec.xhr ? {{"X-Requested-With": "XMLHttpRequest"}} : {{}}),
                            ...(spec.contentType ? {{"Content-Type": spec.contentType}} : {{}}),
                        }},
                        referrer: spec.referrer ?? undefined,
                        credentials: "include", redirect: "manual", cache: "no-store",
                        signal: AbortSignal.timeout(18000)
                    }});
                    const contentType = reply.headers.get("Content-Type") || "";
                    const bytes = await reply.arrayBuffer();
                    let body;
                    if (spec.binary && reply.ok) {{
                        const array = new Uint8Array(bytes);
                        let encoded = "";
                        for (let start = 0; start < array.length; start += 8192)
                            encoded += String.fromCharCode(...array.subarray(start, start + 8192));
                        body = btoa(encoded);
                    }}
                    // The legacy pages send "charset=windows-1252" but their bytes are the ISO-8859-15 of
                    // their <meta>; decode by the meta so form values survive a resubmit byte for byte.
                    const charset = (/html/i.test(contentType) && /<meta[^>]*charset\s*=\s*["']?([\w-]+)/i.exec(
                            new TextDecoder().decode(bytes.slice(0, 8192)))?.[1])
                        || /charset\s*=\s*["']?([\w-]+)/i.exec(contentType)?.[1] || "utf-8";
                    return {{
                        status: reply.status, kind: reply.type, body: body ?? new TextDecoder(charset).decode(bytes),
                        retryAfter: reply.headers.get("Retry-After"),
                        challenge: reply.headers.get("cf-mitigated") === "challenge",
                    }};
                }} catch {{ return {{error: "fetch_failed"}}; }}
            }})()""", spec["url"])
        except Failure:
            if write:  # the CDP socket broke after the fetch may have started
                raise Failure("write_unverified", 4) from None
            raise
        network_status = result.get("networkStatus")
        if network_status in (403, 429) or result.get("challenge"):
            if write:
                WRITES[path] = "rejected"
            block(pace, result.get("retryAfter"), network_status or result.get("status"),
                  block_kind(network_status, result.get("challenge")))
        if not write and network_status and 300 <= network_status < 400:
            redirect_failure(pace, result.get("location"), network_status)
        if not write and result.get("error") == "fetch_failed" and network_status == 401:
            raise unauthenticated(origin, write)
        if result.get("error"):
            # tab_changed is caught before fetch; fetch_failed may come after the bytes left (timeout, cut).
            if write and result["error"] == "fetch_failed":
                raise Failure("write_unverified", 4)
            if write:
                WRITES.pop(path, None)
            raise Failure(result["error"], 3)
        status = result["status"]
        body = result["body"]
        kind = ("challenge" if result["challenge"] else page_block(body)
                or ("blocked" if re.search(r"queue-fair\.net/lavelada", body[:12000], re.I) else None))
        if write and (status in (403, 429) or kind):
            WRITES[path] = "rejected"
        if status in (403, 429) or kind:
            block(pace, result.get("retryAfter"), status, block_kind(status, kind == "challenge") if status in (403, 429) else kind)
        if result["kind"] == "opaqueredirect":
            if write:
                raise Failure("write_unverified", 4)
            raise Failure("redirect_check_chrome", 4, http=network_status)
        if write and (status >= 500 or status == 408):
            raise Failure("write_unverified", 4, http=status)
        if write:
            WRITES[path] = "landed" if 200 <= status < 300 else "rejected"
        if status == 401 or (path == AUTH_REFRESH and status == 406):  # 406 "User non authenticated"
            raise unauthenticated(origin, write)
        if not 200 <= status < 300:
            raise Failure("http_error", 4, http=status)
        return base64.b64decode(body, validate=True) if binary else body
