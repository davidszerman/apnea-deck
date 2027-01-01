"""Account e-mails, sent through an existing SMTP server. Standard library only. Off unless a server is set."""
import os
import queue
import re
import smtplib
import ssl
import sys
import threading
import time
import urllib.parse
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import format_datetime, formataddr, make_msgid
from datetime import datetime, timezone


def setting(name):
    return os.environ.get("APNEA_DECK_" + name, "").strip()


URL = setting("URL").rstrip("/")
HOST, PORT = setting("SMTP_HOST"), setting("SMTP_PORT") or "587"
SECURITY = setting("SMTP_SECURITY").lower() or "starttls"
USER, PASSWORD = setting("SMTP_USER"), os.environ.get("APNEA_DECK_SMTP_PASSWORD", "")
SENDER = setting("SMTP_FROM")
ENABLED = bool(HOST)
TIMEOUT = 10
# Only plain ASCII addresses: no line break, no second recipient
ADDRESS = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9-]{1,63}(\.[A-Za-z0-9-]{1,63})+")
HOUR, DAY = 3600, 86400
MESSAGES_PER_HOUR = 100

# {0} is the username, {1} the link. Nothing else varies, so nobody can write to a stranger through the app.
TEXTS = {
    "waiting": {
        "fr": (
            "Votre compte Apnea Deck est créé",
            "Le compte {0} est créé. L'administrateur doit encore l'activer. "
            "Confirmez votre adresse avec ce lien, valable 24 heures :\n\n{1}\n\n"
            "Si vous n'avez rien demandé, ignorez ce message.",
        ),
        "en": (
            "Your Apnea Deck account has been created",
            "The account {0} has been created. The administrator still has to activate it. "
            "Confirm your address with this link, valid for 24 hours:\n\n{1}\n\n"
            "If you did not ask for this, ignore this message.",
        ),
    },
    "ready": {
        "fr": (
            "Votre compte Apnea Deck est créé",
            "Le compte {0} est prêt. Confirmez votre adresse avec ce lien, valable 24 heures :\n\n{1}\n\n"
            "Si vous n'avez rien demandé, ignorez ce message.",
        ),
        "en": (
            "Your Apnea Deck account has been created",
            "The account {0} is ready. Confirm your address with this link, valid for 24 hours:\n\n{1}\n\n"
            "If you did not ask for this, ignore this message.",
        ),
    },
    "invited": {
        "fr": (
            "Votre compte Apnea Deck est créé",
            "L'administrateur a créé le compte {0} pour vous. "
            "Choisissez votre mot de passe avec ce lien, valable une fois pendant 24 heures :\n\n{1}",
        ),
        "en": (
            "Your Apnea Deck account has been created",
            "The administrator created the account {0} for you. "
            "Choose your password with this link, which works once, for 24 hours:\n\n{1}",
        ),
    },
    "activated": {
        "fr": ("Votre compte Apnea Deck est activé", "Vous pouvez vous connecter avec le compte {0} :\n\n{1}"),
        "en": ("Your Apnea Deck account is active", "You can sign in with the account {0}:\n\n{1}"),
    },
    "forgotten": {
        "fr": (
            "Choisir un nouveau mot de passe Apnea Deck",
            "Pour changer le mot de passe du compte {0}, ouvrez ce lien, valable une fois pendant 1 heure :\n\n{1}\n\n"
            "Si vous n'avez rien demandé, ignorez ce message : votre mot de passe ne change pas.",
        ),
        "en": (
            "Choose a new Apnea Deck password",
            "To change the password of the account {0}, open this link, which works once, for 1 hour:\n\n{1}\n\n"
            "If you did not ask for this, ignore this message: your password does not change.",
        ),
    },
    "address": {
        "fr": (
            "Confirmez votre adresse pour Apnea Deck",
            "Confirmez cette adresse pour le compte {0} avec ce lien, valable 24 heures :\n\n{1}\n\n"
            "Si vous n'avez rien demandé, ignorez ce message.",
        ),
        "en": (
            "Confirm your address for Apnea Deck",
            "Confirm this address for the account {0} with this link, valid for 24 hours:\n\n{1}\n\n"
            "If you did not ask for this, ignore this message.",
        ),
    },
    "request": {
        "fr": (
            "Un compte Apnea Deck attend votre activation",
            "Le compte {0} attend votre activation dans « Gérer les comptes » :\n\n{1}",
        ),
        "en": (
            "An Apnea Deck account is waiting for you",
            "The account {0} is waiting for activation in “Manage accounts”:\n\n{1}",
        ),
    },
    "test": {
        "fr": ("Essai d'envoi d'Apnea Deck", "L'envoi des e-mails fonctionne."),
        "en": ("Apnea Deck test e-mail", "Sending e-mails works."),
    },
}

# Added to each message of the administrator
REASON = {
    "fr": "Vous recevez ce message car vous avez accepté les messages de l'administrateur d'Apnea Deck. "
          "Pour ne plus en recevoir : « Mon compte », puis « Adresse e-mail ».",
    "en": "You receive this message because you agreed to messages from the administrator of Apnea Deck. "
          "To stop: “My account”, then “E-mail address”.",
}
BROADCASTS_PER_DAY = 10
# After this many failures in a row, the server is down: the others are not tried
GIVE_UP = 3
waiting = queue.Queue(maxsize=200)
sent, sent_lock = {}, threading.Lock()
failed = False
# The last message of the administrator: only numbers are kept, until the next one or a restart
progress = {"total": 0, "sent": 0, "failed": 0}


def check_settings(accounts):
    """What is wrong with the settings, or None."""
    if not ENABLED:
        # A forgotten host must not look like a working configuration
        others = [n for n in ("SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM") if setting(n)]
        return f"APNEA_DECK_{others[0]} is set, but APNEA_DECK_SMTP_HOST is not." if others else None
    if not accounts:
        return "E-mails need accounts. Set APNEA_DECK_ACCOUNTS=1, or remove APNEA_DECK_SMTP_HOST."
    if not re.fullmatch(r"https?://[^\s/?#@]+(/[^\s?#]*)?", URL):
        return "APNEA_DECK_URL must be the public address of the app, such as https://apnea.example.org."
    if not re.fullmatch(r"[0-9]{1,5}", PORT) or not 0 < int(PORT) < 65536:
        return "APNEA_DECK_SMTP_PORT must be a port number."
    if SECURITY not in ("starttls", "tls"):
        return "APNEA_DECK_SMTP_SECURITY must be starttls or tls."
    if not ADDRESS.fullmatch(SENDER):
        return "APNEA_DECK_SMTP_FROM must be an e-mail address."
    if bool(USER) != bool(PASSWORD):
        return "APNEA_DECK_SMTP_USER and APNEA_DECK_SMTP_PASSWORD go together."
    return None


def allowed(*limits):
    """Count one message against each (key, most, seconds), unless one of them is reached."""
    now = time.monotonic()
    limits = [("server", MESSAGES_PER_HOUR, HOUR), *limits]
    with sent_lock:
        for key in [k for k, times in sent.items() if times[-1] < now - DAY]:
            del sent[key]
        if any(len([t for t in sent.get(key, []) if t > now - seconds]) >= most for key, most, seconds in limits):
            return False
        for key, _, _ in limits:
            sent[key] = [*[t for t in sent.get(key, []) if t > now - DAY], now]
        return True


def deliver(kind, lang, address, name="", ending=""):
    """Send one message now. Raises an error if the server does not take it."""
    global failed
    subject, body = TEXTS[kind][lang]
    try:
        transmit(address, subject, body.format(name, URL + "/" + ending), automatic=True)
    except Exception:
        failed = True
        raise
    failed = False


def transmit(address, subject, body, automatic=False):
    message = EmailMessage(policy=SMTP)
    message["From"] = formataddr(("Apnea Deck", SENDER))
    message["To"] = address
    message["Subject"] = subject
    message["Date"] = format_datetime(datetime.now(timezone.utc))
    message["Message-ID"] = make_msgid(domain=SENDER.split("@")[1])
    if automatic:
        message["Auto-Submitted"] = "auto-generated"
    message.set_content(body + "\n")
    options = {"timeout": TIMEOUT, "local_hostname": urllib.parse.urlsplit(URL).hostname}
    context = ssl.create_default_context()
    if SECURITY == "tls":
        server = smtplib.SMTP_SSL(HOST, int(PORT), context=context, **options)
    else:
        server = smtplib.SMTP(HOST, int(PORT), **options)
    with server:
        if SECURITY == "starttls":
            server.starttls(context=context)
        if USER:
            server.login(USER, PASSWORD)
        server.send_message(message, SENDER, [address])


def broadcast(subject, body, recipients):
    """Send a message of the administrator to each (address, language), one by one. Returns why it is refused, or None.
    It has its own thread: the account e-mails never wait behind a long list."""
    global progress
    now = time.monotonic()
    with sent_lock:
        if progress["sent"] + progress["failed"] < progress["total"]:
            return 409, "The previous message is still being sent"
        recent = [t for t in sent.get("broadcasts", []) if t > now - DAY]
        if len(recent) >= BROADCASTS_PER_DAY:
            return 429, "Too many messages today"
        sent["broadcasts"] = [*recent, now]
        progress = {"total": len(recipients), "sent": 0, "failed": 0}
    threading.Thread(target=send_each, args=(subject, body, recipients, progress), daemon=True).start()
    return None


def send_each(subject, body, recipients, counts):
    in_a_row = 0
    for address, lang in recipients:
        if in_a_row < GIVE_UP:
            try:
                transmit(address, subject, body + "\n\n-- \n" + REASON[lang])
                counts["sent"] += 1
                in_a_row = 0
                continue
            except Exception as error:
                # The details could contain the address
                print("Message not sent:", type(error).__name__, file=sys.stderr, flush=True)
                # One refused address says nothing about the others
                in_a_row = 0 if isinstance(error, smtplib.SMTPRecipientsRefused) else in_a_row + 1
        counts["failed"] += 1


def send(*message):
    """Send in the background: a slow or broken server never blocks the app."""
    global failed
    try:
        waiting.put_nowait(message)
    except queue.Full:
        failed = True


def work():
    while True:
        message = waiting.get()
        try:
            deliver(*message)
        except Exception as error:
            # The details could contain the address
            print("E-mail not sent:", type(error).__name__, file=sys.stderr, flush=True)


def start():
    if ENABLED:
        threading.Thread(target=work, daemon=True).start()
