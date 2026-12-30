"""WhatsApp settings and sending (R-35, R-42 to R-44).

WHATSAPP_MODE decides who receives an approved message:

- off (default): nobody. Sending is simulated and nothing leaves the computer.
- test: free text to one phone, WHATSAPP_TEST_RECIPIENT. `TestSender.send`
  takes only the text, so a customer's number can never be used. WhatsApp
  delivers free text only within 24 hours of that phone messaging the number.
- live: a template Meta approved, to the customer's number.

`reply` answers a message that just came in (R-46): free text, which WhatsApp
allows for 24 hours, to the sender's number. In test mode only the test phone is
answered. Outreach to a customer is never free text.

Credentials alone switch nothing on. A missing or bad setting stops start-up and
is named; its value is never echoed.
"""

from __future__ import annotations

import http.client
import json
import re
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from app import settings, templates

DEFAULT_VERSION = "v27.0"
TIMEOUT_SECONDS = 4     # below SQLite's 5 s wait: approval holds the write lock
FICTIONAL_PREFIX = "050-000-"      # the sample data's numbers
MODES = ("off", "test", "live")


class WhatsAppMisconfigured(Exception):
    pass


class SendFailed(Exception):
    """`code` is "send_failed" (refused, nothing went out) or "send_unknown"
    (no answer or a server error: it may have gone out)."""

    def __init__(self, code: str, reason: str):
        super().__init__(reason)
        self.code, self.reason = code, reason


class _Api:
    def __init__(self, token: str, version: str, opener):
        self._token, self._open = token, opener
        self._base = f"https://graph.facebook.com/{version}"

    def _call(self, url: str, body: dict | None = None) -> dict:
        headers = {"Authorization": f"Bearer {self._token}"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")
        request = urllib.request.Request(url, data=data, headers=headers,
                                         method="GET" if data is None else "POST")
        with self._open(request, timeout=TIMEOUT_SECONDS) as response:
            return json.load(response)

    def _post_message(self, number_id: str, body: dict) -> str:
        """Return WhatsApp's message id. It means accepted, not delivered."""
        try:
            answer = self._call(f"{self._base}/{number_id}/messages", body)
            return str(answer["messages"][0]["id"])
        except urllib.error.HTTPError as error:
            # Keep only the numbers: nothing from the request goes into the log.
            raise SendFailed("send_failed" if error.code < 500 else "send_unknown",
                             f"HTTP {error.code}, code {_error_code(error)}") from None
        except urllib.error.URLError as error:
            # No such host, refused or a bad certificate: the request never left.
            never_left = isinstance(error.reason, (socket.gaierror, ConnectionRefusedError,
                                                   ssl.SSLCertVerificationError))
            raise SendFailed("send_failed" if never_left else "send_unknown",
                             type(error.reason).__name__) from None
        except (OSError, http.client.HTTPException, ValueError, KeyError,
                IndexError, TypeError) as error:
            raise SendFailed("send_unknown", type(error).__name__) from None


class TestSender(_Api):
    __test__ = False    # not a test case, despite the name
    mode = "test"

    def __init__(self, token: str, phone_number_id: str, recipient: str,
                 version: str = DEFAULT_VERSION, opener=urllib.request.urlopen):
        super().__init__(token, version, opener)
        self._number_id, self._recipient = phone_number_id, recipient

    def send(self, text: str) -> str:
        return self._post_message(self._number_id, {
            "messaging_product": "whatsapp", "recipient_type": "individual",
            "to": self._recipient, "type": "text", "text": {"body": text}})

    def answers(self, sender: str) -> bool:
        return sender == self._recipient

    def reply(self, sender: str, text: str) -> str:
        if not self.answers(sender):
            raise SendFailed("send_failed", "number not usable")
        return self.send(text)


class LiveSender(_Api):
    mode = "live"

    def __init__(self, token: str, phone_number_id: str, account_id: str, names: dict,
                 language: str, version: str = DEFAULT_VERSION, opener=urllib.request.urlopen):
        super().__init__(token, version, opener)
        self._number_id, self._account_id = phone_number_id, account_id
        self._names, self._language = names, language   # names: reason[_wording] -> base name
        # The other wordings the manager may pick: only those with a template (R-63).
        self.extra = frozenset(
            (reason, wording) for reason, wordings in templates.WORDINGS.items()
            for wording in wordings if f"{reason}_{wording}" in names)

    def template_name(self, variant: str) -> str:
        """renewal_lenses_short_slot -> <WHATSAPP_TEMPLATE_LENSES_SHORT>_slot"""
        key, suffix = _split(variant)
        return f"{self._names[key]}_{suffix}"

    def variants(self) -> list:
        return [v for v in templates.META_VARIANTS if _split(v)[0] in self._names]

    def send(self, phone: str, variant: str, params: list) -> str:
        if phone.startswith(FICTIONAL_PREFIX) or not re.fullmatch(r"05\d-\d{3}-\d{4}", phone):
            raise SendFailed("send_failed", "number not usable")
        if variant not in self.variants():
            raise SendFailed("send_failed", "no template for this wording")
        return self._post_message(self._number_id, {
            "messaging_product": "whatsapp", "recipient_type": "individual",
            "to": "+972" + phone.replace("-", "")[1:], "type": "template",
            "template": {
                "name": self.template_name(variant), "language": {"code": self._language},
                "components": [{"type": "body", "parameters": [
                    {"type": "text", "text": value} for value in params]}]}})

    def answers(self, sender: str) -> bool:
        """`sender` is WhatsApp's form: country code and number, digits only."""
        return (re.fullmatch(r"[1-9][0-9]{7,14}", sender) is not None
                and not sender.startswith("972" + FICTIONAL_PREFIX.replace("-", "")[1:]))

    def reply(self, sender: str, text: str) -> str:
        if not self.answers(sender):
            raise SendFailed("send_failed", "number not usable")
        return self._post_message(self._number_id, {
            "messaging_product": "whatsapp", "recipient_type": "individual",
            "to": "+" + sender, "type": "text", "text": {"body": text}})

    def verify_templates(self) -> None:
        """Stop unless Meta holds every template, approved, with exactly our words.

        Otherwise a customer could receive words the manager never saw.
        """
        wrong = []
        for variant in self.variants():
            name = self.template_name(variant)
            query = urllib.parse.urlencode(
                {"name": name, "fields": "name,language,status,components", "limit": 100})
            try:
                found = self._call(f"{self._base}/{self._account_id}/message_templates?{query}")
                entry = next((t for t in found["data"]
                              if t["name"] == name and t["language"] == self._language), None)
                problem = _template_problem(entry, templates.meta_body(variant))
            except urllib.error.HTTPError as error:
                raise WhatsAppMisconfigured(
                    f"Meta refused the template check (HTTP {error.code}, code"
                    f" {_error_code(error)}). Check WHATSAPP_TOKEN and"
                    " WHATSAPP_BUSINESS_ACCOUNT_ID.") from None
            except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
                raise WhatsAppMisconfigured(
                    "Could not reach Meta to check the templates, so live mode did not"
                    " start.") from None
            if problem:
                key, suffix = _split(variant)
                setting = f"WHATSAPP_TEMPLATE_{key.upper()}"
                wrong.append(f"  <{setting}>_{suffix}: {problem}")
        if wrong:
            raise WhatsAppMisconfigured(
                "Live mode did not start. Templates in Meta do not match"
                " docs/whatsapp-templates.md:\n" + "\n".join(wrong))


def _split(variant: str) -> tuple:
    """("lenses_short", "slot_note") from renewal_lenses_short_slot_note."""
    found = re.fullmatch(r"renewal_(.+?)_((?:slot|open)(?:_note)?)", variant)
    return found[1], found[2]


def _template_problem(entry, body: str) -> str:
    if entry is None:
        return "not found in WHATSAPP_TEMPLATE_LANGUAGE"
    if entry.get("status") != "APPROVED":
        return "not approved"
    components = entry.get("components") or []
    if [c.get("type") for c in components] != ["BODY"]:
        return "must have a body only (no header, footer or buttons)"
    return "" if components[0].get("text") == body else "the body text is different"


def _error_code(error) -> str:
    try:
        return str(int(json.load(error)["error"]["code"]))
    except (OSError, ValueError, KeyError, TypeError):
        return "?"


@dataclass(frozen=True)
class Webhook:
    verify_token: str
    app_secret: str
    fallback_store: str
    phone_number_id: str = ""      # when set, events for other numbers are ignored


@dataclass(frozen=True)
class Config:
    mode: str
    sender: object = None
    webhook: Webhook | None = None


def environment(env_file: Path, environ) -> dict:
    """The WHATSAPP_ settings from .env and the environment; the environment wins."""
    return settings.read(env_file, environ, ("WHATSAPP_",))


def load(environ, opener=urllib.request.urlopen) -> Config:
    """Build the configuration, or say which settings are wrong (never their values)."""
    def get(name: str) -> str:
        return environ.get(name, "").strip()

    mode = get("WHATSAPP_MODE").lower() or "off"
    if mode not in MODES:
        raise WhatsAppMisconfigured("WHATSAPP_MODE must be off, test or live")
    wrong: list = []

    def need(name: str, pattern: str, hint: str, value: str | None = None) -> str:
        value = get(name) if value is None else value
        if not re.fullmatch(pattern, value):
            wrong.append(f"{name} ({hint})")
        return value

    hooked = bool(get("WHATSAPP_VERIFY_TOKEN") or get("WHATSAPP_APP_SECRET"))
    version = get("WHATSAPP_API_VERSION") or DEFAULT_VERSION
    token = number_id = recipient = account = language = ""
    names: dict = {}
    if mode != "off":
        need("WHATSAPP_API_VERSION", r"v[0-9]+\.[0-9]+", "like v27.0", version)
        token = need("WHATSAPP_TOKEN", r"[!-~]+", "missing, or contains spaces")
        number_id = need("WHATSAPP_PHONE_NUMBER_ID", r"[0-9]+", "digits only")
    if mode == "test":
        recipient = need("WHATSAPP_TEST_RECIPIENT", r"[1-9][0-9]{7,14}",
                         "your phone with country code, for example 9725XXXXXXXX",
                         re.sub(r"[ +\-]", "", get("WHATSAPP_TEST_RECIPIENT")))
    if mode == "live":
        account = need("WHATSAPP_BUSINESS_ACCOUNT_ID", r"[0-9]+", "digits only")
        for reason in ("glasses", "lenses"):
            names[reason] = need(f"WHATSAPP_TEMPLATE_{reason.upper()}", r"[a-z0-9_]{1,480}",
                                 "small English letters, digits and _")
        for reason, wordings in templates.WORDINGS.items():     # optional extra wordings
            for wording in wordings:
                setting = f"WHATSAPP_TEMPLATE_{reason.upper()}_{wording.upper()}"
                if wording != templates.STANDARD and get(setting):
                    names[f"{reason}_{wording}"] = need(setting, r"[a-z0-9_]{1,480}",
                                                        "small English letters, digits and _")
        language = need("WHATSAPP_TEMPLATE_LANGUAGE", r"[a-z]{2,3}(_[A-Z]{2})?",
                        "for Hebrew: he")
    webhook = None
    if hooked:
        webhook = Webhook(
            need("WHATSAPP_VERIFY_TOKEN", r"[!-~]+", "a phrase you choose, no spaces"),
            need("WHATSAPP_APP_SECRET", r"[!-~]+", "the Meta app's secret"),
            need("WHATSAPP_FALLBACK_STORE", r"[A-Za-z0-9_-]+", "a store id, for example S01"),
            get("WHATSAPP_PHONE_NUMBER_ID"))
    if wrong:
        raise WhatsAppMisconfigured("Missing or wrong settings: " + "; ".join(wrong))

    sender = None
    if mode == "test":
        sender = TestSender(token, number_id, recipient, version, opener)
    elif mode == "live":
        sender = LiveSender(token, number_id, account, names, language, version, opener)
    return Config(mode, sender, webhook)
