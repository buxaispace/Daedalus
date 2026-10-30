"""Signup flood protection for Daedalus.

Account creation is limited with counters stored in the database (Neon in production),
so the limits hold on more than one instance and survive restarts. An in-process
cache only skips repeat writes after the database has already said no.

Bot check: set both env vars to turn Cloudflare Turnstile on. If either is missing,
Turnstile is skipped and these rate limits are what stop a flood. Sign-in has its
own per-IP windows (LOGIN_IP_PER_10MIN, LOGIN_IP_PER_HOUR). A browser that sends
a device id is also capped (SIGNUP_DEVICE_ACCOUNT_CAP), and one IP can only open
SIGNUP_IP_ACCOUNT_CAP accounts inside SIGNUP_IP_ACCOUNT_DAYS.

    TURNSTILE_SITE_KEY
    TURNSTILE_SECRET_KEY

Optional limits (defaults stop a burst like one account every couple of seconds):

    SIGNUP_IP_PER_10MIN       default 5
    SIGNUP_IP_PER_HOUR        default 8
    SIGNUP_IP_PER_DAY         default 12
    SIGNUP_GLOBAL_PER_10MIN   default 15
    SIGNUP_GLOBAL_PER_HOUR    default 40
    SIGNUP_UNVERIFIED_TTL_HOURS  default 48

Pending signups and unverified accounts older than the TTL are deleted. A user row
is not created until the address is verified when email delivery is configured.
"""

from __future__ import annotations

import hashlib
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    bindparam,
    text,
)
from sqlalchemy import Table

metadata = MetaData()

signup_rate_buckets = Table(
    "signup_rate_buckets",
    metadata,
    Column("bucket", String(160), primary_key=True),
    Column("hits", Integer, nullable=False),
    Column("expires_at", DateTime, nullable=False),
)

pending_signups = Table(
    "pending_signups",
    metadata,
    Column("email", String(255), primary_key=True),
    Column("password_hash", String(255), nullable=False),
    Column("display_name", String(100), nullable=False),
    Column("birthday", String(32)),
    Column("verify_token", String(128), nullable=False, unique=True),
    Column("created_at", DateTime, nullable=False),
)

class RateDecision:
    def __init__(self, message: str = "", scope: str = ""):
        self.message = message
        self.scope = scope

    @property
    def blocked(self) -> bool:
        return bool(self.message)


RATE_LIMIT_MESSAGE = "Too many new accounts are being created. Please wait a little while and try again."
LOGIN_LIMIT_MESSAGE = "Too many sign-in attempts. Please wait a little while and try again."
RESET_LIMIT_MESSAGE = "Too many reset attempts. Please wait a little while and try again."
EMAIL_MESSAGE = "Please use a regular personal email address."
NAME_MESSAGE = "Please choose a different name."
TURNSTILE_MESSAGE = "Please complete the check and try again."

# Labels that mark a domain as disposable even on a lookalike host.
_DISPOSABLE_LABELS = frozenset({
    "10minutemail", "10minemail", "20minutemail", "burnermail", "dispostable",
    "dropmail", "emailfake", "fakemailgenerator", "fakeinbox", "getnada",
    "guerrillamail", "guerrillamailblock", "mailcatch", "maildrop", "mailinator",
    "mailnesia", "mailnull", "minuteinbox", "moakt", "mohmal", "sharklasers",
    "spambox", "spamgourmet", "tempail", "tempinbox", "tempmail", "throwawaymail",
    "trashmail", "yopmail",
})

# Exact domains, including disposable hosts whose name does not contain those labels.
_DISPOSABLE_DOMAINS = frozenset({
    "0-mail.com", "0clickemail.com", "10mail.org", "10minutemail.com", "10minutemail.net",
    "10minemail.com", "20email.eu", "20minutemail.com", "20minutemail.it", "2prong.com",
    "30minutemail.com",
    "anonbox.net", "anonymbox.com", "antichef.com", "antichef.net", "antireg.ru",
    "beefmilk.com", "binkmail.com", "bobmail.info", "bugmenot.com", "bumpymail.com",
    "byom.de", "chammy.info", "cool.fr.nf", "courriel.fr.nf", "cust.in",
    "dacoolest.com", "dandikmail.com", "deadaddress.com", "despam.it", "despammed.com",
    "devnullmail.com", "discard.email", "discardmail.com", "discardmail.de",
    "disposableaddress.com", "disposableemailaddresses.com", "disposeamail.com",
    "disposemail.com", "dispostable.com", "dodgeit.com", "dodgit.com", "dodgit.org",
    "donemail.ru", "dontreg.com", "dontsendmespam.de", "dropmail.me", "dumpmail.de",
    "dumpyemail.com", "e4ward.com", "email60.com", "emaildienst.de", "emailigo.de",
    "emailinfive.com", "emaillime.com", "emailmiser.com", "emailtemporanea.com",
    "emailtemporanea.net", "emailtemporario.com.br", "emailthe.net", "emailtmp.com",
    "emailto.de", "emailwarden.com", "emailx.at.hm", "emailxfer.com", "emz.net",
    "ephemail.net", "explodemail.com", "eyepaste.com", "fakeinbox.com", "fakemail.net",
    "fastacura.com", "fastchevy.com", "fastkawasaki.com", "fastmazda.com",
    "fastmitsubishi.com", "fastnissan.com", "fastsubaru.com", "fastsuzuki.com",
    "fasttoyota.com", "fastyamaha.com", "filzmail.com", "fizmail.com", "fr33mail.info",
    "fux0ringduh.com", "garliclife.com", "gelitik.in", "get1mail.com", "get2mail.fr",
    "getairmail.com", "getnada.com", "getonemail.com", "getonemail.net", "ghosttexter.de",
    "giantmail.de", "gishpuppy.com", "grr.la", "guerrillamail.biz", "guerrillamail.com",
    "guerrillamail.de", "guerrillamail.info", "guerrillamail.net", "guerrillamail.org",
    "guerrillamailblock.com", "haltospam.com", "hatespam.org", "hidemail.de",
    "hidzz.com", "hopemail.biz", "ieatspam.eu", "ieatspam.info", "ihateyoualot.info",
    "iheartspam.org", "imails.info", "incognitomail.com", "incognitomail.net",
    "incognitomail.org", "inboxalias.com", "inboxclean.com", "inboxclean.org",
    "inboxkitten.com", "ipoo.org", "jetable.com", "jetable.fr.nf", "jetable.net",
    "jetable.org", "kasmail.com", "kaspop.com", "killmail.com", "killmail.net",
    "klassmaster.com", "klzlk.com", "koszmail.pl", "kulturbetrieb.info", "kurzepost.de",
    "lawlita.com", "letthemeatspam.com", "lhsdv.com", "link2mail.net", "lortemail.dk",
    "lr78.com", "maboard.com", "mail-temporaire.fr", "mail114.net", "mail333.com",
    "mailbidon.com", "mailblocks.com", "mailbucket.org", "mailcat.biz", "mailcatch.com",
    "mailde.de", "mailde.info", "maildrop.cc", "maildrop.cf", "maildrop.ga", "maildrop.gq",
    "maildrop.ml", "maildx.com", "maileimer.de", "mailexpire.com", "mailfa.tk",
    "mailforspam.com", "mailfreeonline.com", "mailguard.me", "mailhazard.com",
    "mailhazard.us", "mailhz.me", "mailimate.com", "mailin8r.com", "mailinater.com",
    "mailinator.com", "mailinator.net", "mailinator.org", "mailinator2.com",
    "mailincubator.com", "mailismagic.com", "mailme24.com", "mailmetrash.com",
    "mailmoat.com", "mailnator.com", "mailnesia.com", "mailnull.com", "mailorg.org",
    "mailpick.biz", "mailrock.biz", "mailscrap.com", "mailshell.com", "mailsiphon.com",
    "mailslite.com", "mailtemp.info", "mailtome.de", "mailtothis.com", "mailtrash.net",
    "mailtv.net", "mailzilla.com", "mbx.cc", "mega.zik.dj", "meinspamschutz.de",
    "meltmail.com", "messagebeamer.de", "mierdamail.com", "mintemail.com",
    "moncourrier.fr.nf", "monemail.fr.nf", "monmail.fr.nf", "monumentmail.com",
    "mt2009.com", "mycleaninbox.net", "mymail-in.net",
    "myphantomemail.com", "myspamless.com", "mytemp.email", "mytempemail.com",
    "mytempmail.com", "mytrashmail.com", "mytrashmailer.com", "nepwk.com", "nervmich.net",
    "nervtmich.net", "netmails.com", "netmails.net", "netzidiot.de", "neverbox.com",
    "no-spam.ws", "nobulk.com", "noclickemail.com", "nogmailspam.info", "nomail.xl.cx",
    "nomail2me.com", "nomorespamemails.com", "nospam.ze.tc", "nospam4.us", "nospamfor.us",
    "nospammail.net", "notmailinator.com", "nowmymail.com", "nurfuerspam.de",
    "objectmail.com", "obobbo.com", "oneoffemail.com", "onewaymail.com", "oopi.org",
    "otherinbox.com", "owlpic.com", "pancakemail.com", "pjjkp.com", "plexolan.de",
    "politikerclub.de", "poofy.org", "pookmail.com", "privatdemail.net", "proxymail.eu",
    "prtnx.com", "putthisinyourspamdatabase.com", "quickinbox.com", "rcpt.at",
    "recursor.net", "regbypass.com", "rejectmail.com", "rhyta.com",
    "rklips.com", "rmqkr.net", "rppkn.com", "rtrtr.com", "s0ny.net", "safersignup.de",
    "safetymail.info", "safetypost.de", "sandelf.de", "saynotospams.com", "schafmail.de",
    "schrott-email.de", "secretemail.de", "secure-mail.biz", "selfdestructingmail.com",
    "sendspamhere.com", "sharklasers.com", "shiftmail.com", "shitmail.me", "shitmail.org",
    "shortmail.net", "skeefmail.com", "slopsbox.com", "smellfear.com", "snakemail.com",
    "sneakemail.com", "snkmail.com", "sofimail.com", "sofort-mail.de", "sogetthis.com",
    "soodonims.com", "spam.la", "spam.su", "spam4.me", "spamavert.com", "spambob.com",
    "spambob.net", "spambob.org", "spambog.com", "spambog.de", "spambog.ru",
    "spambox.info", "spambox.us", "spamcannon.com", "spamcannon.net", "spamcero.com",
    "spamcon.org", "spamcorptastic.com", "spamcowboy.com", "spamcowboy.net",
    "spamcowboy.org", "spamday.com", "spamex.com", "spamfree.eu", "spamfree24.com",
    "spamfree24.de", "spamfree24.eu", "spamfree24.info", "spamfree24.net",
    "spamfree24.org", "spamgoes.in", "spamgourmet.com", "spamgourmet.net",
    "spamgourmet.org", "spamherelots.com", "spamhereplease.com", "spamhole.com",
    "spamify.com", "spaminator.de", "spamkill.info", "spaml.com", "spaml.de",
    "spammotel.com", "spamobox.com", "spamoff.de", "spamslicer.com", "spamspot.com",
    "spamstack.net", "spamthis.co.uk", "spamthisplease.com", "spamtrail.com",
    "speed.1s.fr", "supergreatmail.com", "supermailer.jp", "suremail.info",
    "teewars.org", "teleworm.com", "teleworm.us", "temp-mail.com", "temp-mail.de",
    "temp-mail.io", "temp-mail.org", "temp-mail.ru", "tempalias.com", "tempe-mail.com",
    "tempemail.biz", "tempemail.com", "tempemail.net", "tempinbox.co.uk",
    "tempinbox.com", "tempmail.com", "tempmail.eu", "tempmail.io", "tempmail.it",
    "tempmail.net", "tempmail.plus", "tempmailaddress.com", "tempmaildemo.com",
    "tempmailer.com", "tempmailer.de", "tempmailo.com", "tempomail.fr", "temporarily.de",
    "temporarioemail.com.br", "temporaryemail.net", "temporaryemail.us",
    "temporaryforwarding.com", "temporaryinbox.com", "temporarymailaddress.com",
    "tempthe.net", "thankyou2010.com", "thisisnotmyrealemail.com",
    "throwaway.email", "throwawayemailaddress.com", "throwawaymail.com", "tilien.com",
    "tmail.com", "tmail.io", "tmail.ws", "tmailinator.com", "toomail.biz",
    "tradermail.info", "trash-mail.at", "trash-mail.com", "trash-mail.de",
    "trash2009.com", "trashdevil.com", "trashdevil.de", "trashemail.de", "trashmail.at",
    "trashmail.com", "trashmail.de", "trashmail.me", "trashmail.net", "trashmail.org",
    "trashmail.ws", "trashmailer.com", "trashymail.com", "trialmail.de", "trillianpro.com",
    "twinmail.de", "tyldd.com", "uggsrock.com", "uroid.com", "venompen.com",
    "veryrealemail.com", "viditag.com", "vpn.st", "vubby.com", "wasteland.rfc822.org",
    "webemail.me", "weg-werf-email.de", "wegwerf-emails.de", "wegwerfadresse.de",
    "wegwerfemail.com", "wegwerfemail.de", "wegwerfemail.net", "wegwerfemail.org",
    "wegwerfmail.de", "wegwerfmail.net", "wegwerfmail.org", "wh4f.org", "whyspam.me",
    "willhackforfood.biz", "willselfdestruct.com", "winemaven.info", "wronghead.com",
    "wuzup.net", "wuzupmail.net", "xagloo.com", "xemaps.com", "xents.com", "xmaily.com",
    "xoxy.net", "yep.it", "yogamaven.com", "yopmail.com", "yopmail.fr", "yopmail.gq",
    "yopmail.net", "yuurok.com", "z1p.biz", "zehnminuten.de", "zehnminutenmail.de",
    "zippymail.info", "zoaxe.com", "zoemail.net", "zoemail.org", "zomg.info",
    "mailpoof.com", "mail7.io", "generator.email", "fakemailgenerator.com",
    "burnermail.io", "minuteinbox.com", "tempr.email", "disposablemail.com",
    "mailtemp.net", "spamdecoy.net", "tmpmail.net", "tmpmail.org", "tmpeml.com",
    "inboxbear.com", "vomoto.com", "nada.email", "moakt.cc", "moakt.co", "moakt.ws",
    "emailondeck.com", "crazymailing.com", "tempmailgen.com", "clrmail.com",
    "dropjar.com", "givmail.com", "tafmail.com", "boximail.com", "abyssmail.com",
    "1secmail.com", "1secmail.org", "1secmail.net", "wwjmp.com", "esiix.com",
    "vjuum.com", "laafd.com", "txcct.com", "guerrillamailblock.com",
})

# Real inboxes and privacy relays that must keep working.
_ALLOWED_DOMAINS = frozenset({
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com",
    "yahoo.com", "icloud.com", "me.com", "mac.com", "proton.me", "protonmail.com",
    "pm.me", "fastmail.com", "hey.com", "zoho.com", "aol.com", "gmx.com", "gmx.net",
    "mail.com", "duck.com", "mozmail.com", "privaterelay.appleid.com",
    "simplelogin.com", "simplelogin.co", "anonaddy.com", "anonaddy.me",
    "passmail.net", "passinbox.com", "slmail.me",
})

_HEX_TAIL = re.compile(r"^[a-z0-9](?:[a-z0-9._]{0,40})-([0-9a-f]{8})$")
_ALPHA_THEN_HEX = re.compile(r"^([a-z]{3,32})([0-9a-f]{8,32})$")
_PURE_HEX = re.compile(r"^[0-9a-f]{16,}$")
_DOMAIN_RE = re.compile(
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+"
)

_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "q": "g"})

# Long tokens matched inside a collapsed name. Short words are token-only so
# ordinary words that happen to contain them (scunthorpe) still pass.
_SUBSTRING_SLURS = (
    "nigger", "nigga", "nword", "faggot", "wetback", "tranny", "retard", "whore", "bitch",
)
_TOKEN_PROFANITY = ("kike", "spic", "gook", "slut", "cunt", "fuck", "shit", "twat")
_TOKEN_SUFFIXES = ("", "s", "es", "ed", "ing", "er", "ers", "ty")

_LOCAL_BLOCK: Dict[str, float] = {}
_GLOBAL_BLOCK_UNTIL = 0.0
_BLOCK_LOCK = threading.Lock()


def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, str(default)).strip()))
    except ValueError:
        return default


def ttl_hours() -> int:
    return _env_int("SIGNUP_UNVERIFIED_TTL_HOURS", 48)


def limit_config() -> Dict[str, int]:
    return {
        "ip_10m": _env_int("SIGNUP_IP_PER_10MIN", 5),
        "ip_hour": _env_int("SIGNUP_IP_PER_HOUR", 8),
        "ip_day": _env_int("SIGNUP_IP_PER_DAY", 12),
        "global_10m": _env_int("SIGNUP_GLOBAL_PER_10MIN", 15),
        "global_hour": _env_int("SIGNUP_GLOBAL_PER_HOUR", 40),
    }


def login_limit_config() -> Dict[str, int]:
    return {
        "ip_10m": _env_int("LOGIN_IP_PER_10MIN", 20),
        "ip_hour": _env_int("LOGIN_IP_PER_HOUR", 60),
    }


def reset_limit_config() -> Dict[str, int]:
    return {
        "ip_10m": _env_int("RESET_IP_PER_10MIN", 5),
        "ip_hour": _env_int("RESET_IP_PER_HOUR", 10),
        "email_hour": _env_int("RESET_EMAIL_PER_HOUR", 3),
    }


def account_cap_config() -> Dict[str, int]:
    return {
        "ip_accounts": _env_int("SIGNUP_IP_ACCOUNT_CAP", 12),
        "ip_days": _env_int("SIGNUP_IP_ACCOUNT_DAYS", 7),
        "device_accounts": _env_int("SIGNUP_DEVICE_ACCOUNT_CAP", 4),
    }


def turnstile_keys() -> tuple:
    site = os.getenv("TURNSTILE_SITE_KEY", "").strip()
    secret = os.getenv("TURNSTILE_SECRET_KEY", "").strip()
    return site, secret


def turnstile_configured() -> bool:
    site, secret = turnstile_keys()
    return bool(site and secret)


def turnstile_partial() -> bool:
    site, secret = turnstile_keys()
    return bool(site) != bool(secret)


def site_key_for_page() -> str:
    site, secret = turnstile_keys()
    return site if site and secret else ""


def ensure_schema(bind) -> None:
    metadata.create_all(bind)


def _naive(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _header(headers: Optional[Mapping[str, str]], name: str) -> str:
    if not headers:
        return ""
    try:
        direct = headers.get(name)  # type: ignore[attr-defined]
    except Exception:
        direct = None
    if direct:
        return str(direct)
    lowered = name.lower()
    try:
        items = headers.items()
    except Exception:
        return ""
    for key, value in items:
        if str(key).lower() == lowered and value:
            return str(value)
    return ""


def client_ip(headers: Optional[Mapping[str, str]], fallback: str = "") -> str:
    """Real client address. Cloudflare's header wins. Otherwise the last
    X-Forwarded-For hop, which is the one Render appends, so a caller cannot
    rotate a forged address at the front of the list."""
    cf = _header(headers, "cf-connecting-ip").strip()
    if cf:
        return cf[:80]
    parts = [p.strip() for p in _header(headers, "x-forwarded-for").split(",") if p.strip()]
    if parts:
        return parts[-1][:80]
    return (fallback or "").strip()[:80]


def ip_key(ip: str, secret: str) -> str:
    raw = (ip or "").strip() or "unknown"
    material = (secret or "signup") + "|signup|" + raw
    return hashlib.sha256(material.encode()).hexdigest()[:40]


def _stamp(now: datetime, kind: str) -> str:
    now = now.astimezone(timezone.utc)
    if kind == "10":
        return now.strftime("%Y%m%d%H") + str(now.minute // 10)
    if kind == "h":
        return now.strftime("%Y%m%d%H")
    return now.strftime("%Y%m%d")


def _window_end(now: datetime, kind: str) -> datetime:
    now = now.astimezone(timezone.utc).replace(second=0, microsecond=0)
    if kind == "10":
        start = now.replace(minute=(now.minute // 10) * 10)
        return _naive(start + timedelta(minutes=10))
    if kind == "h":
        start = now.replace(minute=0)
        return _naive(start + timedelta(hours=1))
    start = now.replace(hour=0, minute=0)
    return _naive(start + timedelta(days=1))


def _increment(db, bucket: str, expires_at: datetime) -> int:
    row = db.execute(
        text(
            """
            INSERT INTO signup_rate_buckets (bucket, hits, expires_at)
            VALUES (:bucket, 1, :expires)
            ON CONFLICT (bucket) DO UPDATE
              SET hits = signup_rate_buckets.hits + 1
            RETURNING hits
            """
        ),
        {"bucket": bucket, "expires": expires_at},
    ).first()
    return int(row[0]) if row else 1


def consume_signup(db, ip_hash: str, now: Optional[datetime] = None) -> RateDecision:
    """Count one account-creation attempt. The caller must commit.

    A blocked decision means this IP or the whole service is over its window.
    Scope is "global" when the shared window is full, so one instance can stop
    hitting the database while the flood continues.
    """
    now = now or datetime.now(timezone.utc)
    cfg = limit_config()
    ip_hash = ip_hash or "unknown"
    checks = (
        (f"ip:{ip_hash}:10:{_stamp(now, '10')}", cfg["ip_10m"], "10", "ip"),
        (f"ip:{ip_hash}:h:{_stamp(now, 'h')}", cfg["ip_hour"], "h", "ip"),
        (f"ip:{ip_hash}:d:{_stamp(now, 'd')}", cfg["ip_day"], "d", "ip"),
        (f"g:10:{_stamp(now, '10')}", cfg["global_10m"], "10", "global"),
        (f"g:h:{_stamp(now, 'h')}", cfg["global_hour"], "h", "global"),
    )
    scopes = set()
    ip_over = False
    global_over = False
    for bucket, cap, kind, which in checks:
        # Once a window is full, further retries must not keep raising the
        # longer windows. Otherwise one address could lock the whole service.
        if which == "ip" and ip_over:
            continue
        if which == "global" and (ip_over or global_over):
            continue
        hits = _increment(db, bucket, _window_end(now, kind))
        if hits > cap:
            scopes.add(which)
            if which == "ip":
                ip_over = True
            else:
                global_over = True
    if not scopes:
        return RateDecision()
    scope = "global" if "global" in scopes else "ip"
    return RateDecision(RATE_LIMIT_MESSAGE, scope)


def consume_login(db, ip_hash: str, now: Optional[datetime] = None) -> RateDecision:
    """Count one sign-in attempt for this IP. The caller must commit."""
    now = now or datetime.now(timezone.utc)
    cfg = login_limit_config()
    ip_hash = ip_hash or "unknown"
    checks = (
        (f"login:{ip_hash}:10:{_stamp(now, '10')}", cfg["ip_10m"], "10"),
        (f"login:{ip_hash}:h:{_stamp(now, 'h')}", cfg["ip_hour"], "h"),
    )
    over = False
    for bucket, cap, kind in checks:
        if over:
            continue
        hits = _increment(db, bucket, _window_end(now, kind))
        if hits > cap:
            over = True
    if over:
        return RateDecision(LOGIN_LIMIT_MESSAGE, "ip")
    return RateDecision()


def consume_password_reset(db, ip_hash: str, email_hash: str, now: Optional[datetime] = None) -> RateDecision:
    """Count one password-reset request for this IP and email hash. The caller must commit."""
    now = now or datetime.now(timezone.utc)
    cfg = reset_limit_config()
    ip_hash = ip_hash or "unknown"
    email_hash = email_hash or "unknown"
    checks = (
        (f"reset:{ip_hash}:10:{_stamp(now, '10')}", cfg["ip_10m"], "10"),
        (f"reset:{ip_hash}:h:{_stamp(now, 'h')}", cfg["ip_hour"], "h"),
        (f"reset-mail:{email_hash}:h:{_stamp(now, 'h')}", cfg["email_hour"], "h"),
    )
    over = False
    for bucket, cap, kind in checks:
        if over:
            continue
        hits = _increment(db, bucket, _window_end(now, kind))
        if hits > cap:
            over = True
    if over:
        return RateDecision(RESET_LIMIT_MESSAGE, "ip")
    return RateDecision()


_DEVICE_ID = re.compile(r"^[A-Za-z0-9_\-]{8,80}$")


def device_key(device_id: str, secret: str) -> str:
    """Stable hash for a browser device id. Empty when the client did not send one."""
    raw = (device_id or "").strip()
    if not _DEVICE_ID.fullmatch(raw):
        return ""
    material = (secret or "signup") + "|device|" + raw
    return hashlib.sha256(material.encode()).hexdigest()[:40]


def account_cap_reached(db, ip_hash: str, device_hash: str = "", now: Optional[datetime] = None) -> bool:
    """True when this IP or device already has too many accounts.

    A database that does not have the hash columns yet is treated as under the
    cap. The rolling IP windows still apply in that case.
    """
    cfg = account_cap_config()
    now_naive = _naive(now or datetime.now(timezone.utc))
    cutoff = (now_naive - timedelta(days=cfg["ip_days"])).strftime("%Y-%m-%d %H:%M:%S")
    try:
        if ip_hash:
            row = db.execute(
                text(
                    "SELECT COUNT(*) FROM users WHERE signup_ip_hash = :h "
                    "AND (created_at IS NULL OR created_at >= :cutoff)"
                ),
                {"h": ip_hash, "cutoff": cutoff},
            ).first()
            if row and int(row[0]) >= cfg["ip_accounts"]:
                return True
        if device_hash:
            row = db.execute(
                text("SELECT COUNT(*) FROM users WHERE signup_device_hash = :h"),
                {"h": device_hash},
            ).first()
            if row and int(row[0]) >= cfg["device_accounts"]:
                return True
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
    return False


def admission_cached(ip_hash: str) -> bool:
    now = time.monotonic()
    with _BLOCK_LOCK:
        if _GLOBAL_BLOCK_UNTIL > now:
            return True
        until = _LOCAL_BLOCK.get(ip_hash or "", 0.0)
        if until > now:
            return True
        if until:
            _LOCAL_BLOCK.pop(ip_hash, None)
    return False


def remember_admission_block(ip_hash: str, scope: str, seconds: float = 30.0) -> None:
    until = time.monotonic() + seconds
    with _BLOCK_LOCK:
        global _GLOBAL_BLOCK_UNTIL
        if scope == "global":
            _GLOBAL_BLOCK_UNTIL = max(_GLOBAL_BLOCK_UNTIL, until)
        else:
            _LOCAL_BLOCK[ip_hash or "unknown"] = until
        if len(_LOCAL_BLOCK) > 5000:
            now = time.monotonic()
            for key in [k for k, exp in _LOCAL_BLOCK.items() if exp <= now]:
                _LOCAL_BLOCK.pop(key, None)


def clear_admission_cache() -> None:
    global _GLOBAL_BLOCK_UNTIL
    with _BLOCK_LOCK:
        _LOCAL_BLOCK.clear()
        _GLOBAL_BLOCK_UNTIL = 0.0


def normalize_email(raw: Optional[str]) -> Optional[str]:
    email = (raw or "").strip().lower()
    if not email or len(email) > 254 or email.count("@") != 1:
        return None
    local, _, domain = email.partition("@")
    if not local or len(local) > 64 or not domain or len(domain) > 253:
        return None
    if domain.startswith(".") or domain.endswith(".") or ".." in domain:
        return None
    if not _DOMAIN_RE.fullmatch(domain):
        return None
    if not re.fullmatch(r"[a-z0-9._%+\-]+", local):
        return None
    return email


def _domain_blocked(domain: str) -> bool:
    domain = domain.lower().rstrip(".")
    if domain in _ALLOWED_DOMAINS:
        return False
    if domain in _DISPOSABLE_DOMAINS:
        return True
    labels = domain.split(".")
    for i in range(len(labels)):
        tail = ".".join(labels[i:])
        if tail in _DISPOSABLE_DOMAINS:
            return True
    for label in labels[:-1]:
        if label in _DISPOSABLE_LABELS:
            return True
    return False


def looks_generated(local: str) -> bool:
    """Machine-looking local parts such as arizona-6c712625.

    The 8-character tail has to contain a letter a-f. A hyphen plus a birthday
    (alex-19850312) stays allowed.
    """
    base = (local or "").split("+", 1)[0].lower()
    tail = _HEX_TAIL.fullmatch(base)
    if tail and re.search(r"[a-f]", tail.group(1)):
        return True
    if _PURE_HEX.fullmatch(base) and re.search(r"[a-f]", base):
        return True
    match = _ALPHA_THEN_HEX.fullmatch(base)
    if match and re.search(r"[a-f]", match.group(2)):
        return True
    return False


def email_block_reason(email: str) -> Optional[str]:
    normalized = normalize_email(email)
    if not normalized:
        return "email"
    _local, _, domain = normalized.partition("@")
    if _domain_blocked(domain) or looks_generated(_local):
        return "email"
    if identity_has_blocked_language(_local):
        return "email"
    return None


def _collapse(value: str) -> str:
    return re.sub(r"[^a-z]", "", (value or "").lower().translate(_LEET))


def _contains_slur(collapsed: str) -> bool:
    if not collapsed:
        return False
    for slur in _SUBSTRING_SLURS:
        start = 0
        while True:
            found = collapsed.find(slur, start)
            if found < 0:
                break
            # "snigger" contains "nigger"; "niggardly" contains "nigga".
            if slur == "nigger" and found > 0 and collapsed[found - 1] == "s":
                start = found + 1
                continue
            if slur == "nigga" and found + len(slur) < len(collapsed) and collapsed[found + len(slur)] == "r":
                start = found + 1
                continue
            if slur == "retard" and collapsed.startswith("retardant", found):
                start = found + 1
                continue
            return True
    return False


def _token_profanity(token: str) -> bool:
    for word in _TOKEN_PROFANITY:
        for suffix in _TOKEN_SUFFIXES:
            if token == word + suffix:
                return True
    return False


def identity_has_blocked_language(*parts: str) -> bool:
    collapsed_all = []
    for part in parts:
        if not part:
            continue
        for token in re.split(r"[^a-z0-9]+", part.lower()):
            collapsed = _collapse(token)
            if not collapsed:
                continue
            collapsed_all.append(collapsed)
            if _contains_slur(collapsed) or _token_profanity(collapsed):
                return True
    joined = "".join(collapsed_all)
    return _contains_slur(joined)


def signup_block_reason(email: str, display_name: str) -> Optional[str]:
    if email_block_reason(email):
        return "email"
    name = (display_name or "").strip()
    if not name or len(name) > 100 or not re.search(r"[a-zA-Z0-9]", name):
        return "name"
    if identity_has_blocked_language(name):
        return "name"
    return None


def message_for(reason: Optional[str]) -> str:
    if reason == "name":
        return NAME_MESSAGE
    if reason == "turnstile":
        return TURNSTILE_MESSAGE
    return EMAIL_MESSAGE


async def verify_turnstile(token: str, remote_ip: str, post=None) -> str:
    """skip when keys are unset, ok, reject, or outage.

    An outage still allows the signup. The database rate limit has already
    been counted, so a Cloudflare blip cannot lock the form or open a flood.
    A missing or invalid token is reject when the keys are set.
    """
    if not turnstile_configured():
        return "skip"
    token = (token or "").strip()
    if not token or len(token) > 2048:
        return "reject"
    _site, secret = turnstile_keys()

    async def _post(url: str, data: Dict[str, str]):
        import httpx
        async with httpx.AsyncClient(timeout=4.0) as http:
            return await http.post(url, data=data)

    poster = post or _post
    try:
        response = await poster(
            "https://challenges.cloudflare.com/turnstile/v0/siteverify",
            {"secret": secret, "response": token, "remoteip": remote_ip or ""},
        )
        status = int(getattr(response, "status_code", 200) or 200)
        if status >= 500:
            return "outage"
        body = response.json() if hasattr(response, "json") else {}
        if callable(body):
            body = body()
        if hasattr(body, "__await__"):
            body = await body
        return "ok" if isinstance(body, dict) and body.get("success") is True else "reject"
    except Exception:
        return "outage"


def turnstile_allows(status: str) -> bool:
    return status in ("skip", "ok", "outage")


def upsert_pending(db, email: str, password_hash: str, display_name: str, birthday: Optional[str], token: str, now: Optional[datetime] = None) -> None:
    created = _naive(now or datetime.now(timezone.utc))
    db.execute(
        text(
            """
            INSERT INTO pending_signups (email, password_hash, display_name, birthday, verify_token, created_at)
            VALUES (:email, :password_hash, :display_name, :birthday, :token, :created)
            ON CONFLICT (email) DO UPDATE SET
              password_hash = excluded.password_hash,
              display_name = excluded.display_name,
              birthday = excluded.birthday,
              verify_token = excluded.verify_token,
              created_at = excluded.created_at
            """
        ),
        {
            "email": email,
            "password_hash": password_hash,
            "display_name": display_name[:100],
            "birthday": birthday,
            "token": token,
            "created": created,
        },
    )


def get_pending_by_token(db, token: str) -> Optional[Dict[str, Any]]:
    if not token:
        return None
    row = db.execute(
        text(
            """
            SELECT email, password_hash, display_name, birthday, verify_token, created_at
            FROM pending_signups WHERE verify_token = :token
            """
        ),
        {"token": token},
    ).mappings().first()
    return dict(row) if row else None


def pending_is_fresh(row: Mapping[str, Any], now: Optional[datetime] = None, hours: Optional[int] = None) -> bool:
    created = row.get("created_at")
    if isinstance(created, str):
        try:
            created = datetime.fromisoformat(created)
        except ValueError:
            return False
    if not isinstance(created, datetime):
        return False
    created = _naive(created)
    cutoff = _naive(now or datetime.now(timezone.utc)) - timedelta(hours=hours if hours is not None else ttl_hours())
    return created >= cutoff


def delete_pending_email(db, email: str) -> None:
    db.execute(text("DELETE FROM pending_signups WHERE email = :email"), {"email": email})


def delete_pending_token(db, token: str) -> None:
    db.execute(text("DELETE FROM pending_signups WHERE verify_token = :token"), {"token": token})


def purge_expired_rows(db, now: Optional[datetime] = None) -> int:
    now_naive = _naive(now or datetime.now(timezone.utc))
    cutoff = now_naive - timedelta(hours=ttl_hours())
    pending = db.execute(text("DELETE FROM pending_signups WHERE created_at < :cutoff"), {"cutoff": cutoff})
    buckets = db.execute(text("DELETE FROM signup_rate_buckets WHERE expires_at < :now"), {"now": now_naive})
    db.commit()
    return int(pending.rowcount or 0) + int(buckets.rowcount or 0)


def _missing_relation(exc: BaseException) -> bool:
    message = str(exc).lower()
    return "no such table" in message or "does not exist" in message or "undefinedtable" in message


def _exec_ids(conn, sql: str, ids: Sequence[int]) -> None:
    if not ids:
        return
    statement = text(sql).bindparams(bindparam("ids", expanding=True))
    nested = conn.begin_nested()
    try:
        conn.execute(statement, {"ids": list(ids)})
        nested.commit()
    except Exception as exc:
        nested.rollback()
        if not _missing_relation(exc):
            raise


def user_ids_with_messages(conn, ids: Sequence[int]) -> set:
    id_list = [int(i) for i in ids]
    if not id_list:
        return set()
    statement = text(
        "SELECT DISTINCT c.user_id FROM conversations c "
        "JOIN messages m ON m.conversation_id = c.id WHERE c.user_id IN :ids"
    ).bindparams(bindparam("ids", expanding=True))
    nested = conn.begin_nested()
    try:
        rows = conn.execute(statement, {"ids": id_list}).all()
        nested.commit()
        return {int(row[0]) for row in rows}
    except Exception as exc:
        nested.rollback()
        if _missing_relation(exc):
            return set()
        raise


def delete_user_ids(conn, ids: Sequence[int]) -> None:
    """Remove users and the rows that reference them.

    conversations and messages cascade in Neon. usage_counters and
    mcp_connections do not, so they are removed first. The extra deletes are
    harmless when the database cascades as well.
    """
    id_list = [int(i) for i in ids]
    if not id_list:
        return
    _exec_ids(conn, "DELETE FROM messages WHERE conversation_id IN (SELECT id FROM conversations WHERE user_id IN :ids)", id_list)
    _exec_ids(conn, "DELETE FROM conversations WHERE user_id IN :ids", id_list)
    _exec_ids(conn, "DELETE FROM usage_counters WHERE user_id IN :ids", id_list)
    _exec_ids(conn, "DELETE FROM mcp_connections WHERE user_id IN :ids", id_list)
    _exec_ids(conn, "UPDATE contact_messages SET user_id = NULL WHERE user_id IN :ids", id_list)
    _exec_ids(conn, "DELETE FROM users WHERE id IN :ids", id_list)


def _row_protected(row: Mapping[str, Any], owner_emails: Iterable[str], include_paid: bool) -> Optional[str]:
    email = str(row.get("email") or "").strip().lower()
    if email and email in {e.strip().lower() for e in owner_emails if e}:
        return "owner"
    if include_paid:
        return None
    plan = str(row.get("plan") or "free").strip().lower()
    if plan not in ("", "free"):
        return "paid plan"
    if row.get("plan_expires_at") or row.get("stripe_customer_id") or row.get("stripe_subscription_id") or row.get("payment_code") or row.get("pending_plan"):
        return "billing"
    return None


def users_matching_email(conn, pattern: str) -> List[Dict[str, Any]]:
    compiled = re.compile(pattern)
    dialect = getattr(getattr(conn, "dialect", None), "name", "")
    columns = "id, email, plan, stripe_customer_id, stripe_subscription_id, payment_code, pending_plan, plan_expires_at"
    if dialect == "postgresql":
        rows = conn.execute(text(f"SELECT {columns} FROM users WHERE email ~ :pat"), {"pat": pattern}).mappings().all()
        return [dict(row) for row in rows]
    rows = conn.execute(text(f"SELECT {columns} FROM users")).mappings().all()
    return [dict(row) for row in rows if compiled.search(str(row.get("email") or ""))]


def classify_email_matches(rows: Sequence[Mapping[str, Any]], owner_emails: Iterable[str], include_paid: bool) -> Dict[str, List[Dict[str, Any]]]:
    delete, skip = [], []
    for row in rows:
        reason = _row_protected(row, owner_emails, include_paid)
        item = dict(row)
        if reason:
            item["skip_reason"] = reason
            skip.append(item)
        else:
            delete.append(item)
    return {"delete": delete, "skip": skip}


def delete_pending_matching(conn, pattern: str) -> int:
    compiled = re.compile(pattern)
    dialect = getattr(getattr(conn, "dialect", None), "name", "")
    nested = conn.begin_nested()
    try:
        if dialect == "postgresql":
            result = conn.execute(text("DELETE FROM pending_signups WHERE email ~ :pat"), {"pat": pattern})
            nested.commit()
            return int(result.rowcount or 0)
        rows = conn.execute(text("SELECT email FROM pending_signups")).all()
        emails = [row[0] for row in rows if compiled.search(str(row[0] or ""))]
        if emails:
            statement = text("DELETE FROM pending_signups WHERE email IN :emails").bindparams(bindparam("emails", expanding=True))
            conn.execute(statement, {"emails": emails})
        nested.commit()
        return len(emails)
    except Exception as exc:
        nested.rollback()
        if _missing_relation(exc):
            return 0
        raise
