"""
Monitor de múltiples cuentas de correo vía IMAP SSL (Gmail, iCloud, Outlook, dominio propio).
Lee los correos no leídos nuevos, filtra spam/newsletters con Gemini y avisa por Telegram.
"""

import email
import imaplib
import json
import logging
import os
from email.header import decode_header
from typing import Dict, List

logger = logging.getLogger("telegram_assistant.email")

ACCOUNTS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "email_accounts.json")


def _decode_mime(value: str) -> str:
    if not value:
        return ""
    parts = decode_header(value)
    decoded = []
    for chunk, charset in parts:
        if isinstance(chunk, bytes):
            decoded.append(chunk.decode(charset or "utf-8", errors="replace"))
        else:
            decoded.append(str(chunk))
    return "".join(decoded).strip()


def _extract_snippet(msg: email.message.Message, max_chars: int = 500) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition", "")):
                payload = part.get_payload(decode=True)
                if payload:
                    return payload.decode(part.get_content_charset() or "utf-8", errors="replace").strip()[:max_chars]
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            return payload.decode(msg.get_content_charset() or "utf-8", errors="replace").strip()[:max_chars]
    return ""


def load_email_accounts() -> List[Dict]:
    """Carga cuentas desde email_accounts.json o desde la variable de entorno EMAIL_ACCOUNTS_JSON."""
    env_json = os.getenv("EMAIL_ACCOUNTS_JSON", "").strip()
    if env_json:
        try:
            data = json.loads(env_json)
            return [a for a in data if a.get("enabled", True) and a.get("email") and a.get("app_password")]
        except Exception:
            logger.exception("Error parseando EMAIL_ACCOUNTS_JSON")
    if not os.path.exists(ACCOUNTS_FILE):
        return []
    try:
        with open(ACCOUNTS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return [a for a in data if a.get("enabled", True) and a.get("email") and a.get("app_password")]
    except Exception:
        logger.exception("Error leyendo email_accounts.json")
        return []


def fetch_unread_emails(max_per_account: int = 8) -> List[Dict]:
    """Devuelve los últimos correos NO LEÍDOS de todas las cuentas configuradas."""
    accounts = load_email_accounts()
    results: List[Dict] = []

    for acc in accounts:
        label = acc.get("label") or acc["email"]
        host = acc.get("imap_host", "imap.gmail.com")
        port = int(acc.get("imap_port", 993))
        user = acc["email"]
        password = acc["app_password"]

        try:
            with imaplib.IMAP4_SSL(host, port) as mail:
                mail.login(user, password)
                mail.select("INBOX")
                status, data = mail.uid("search", None, "UNSEEN")
                if status != "OK" or not data or not data[0]:
                    continue
                uids = data[0].split()[-max_per_account:]
                for uid_bytes in uids:
                    uid = uid_bytes.decode("utf-8", errors="ignore")
                    st, msg_data = mail.uid("fetch", uid_bytes, "(BODY.PEEK[])")
                    if st != "OK" or not msg_data or not msg_data[0]:
                        continue
                    raw = msg_data[0][1]
                    msg = email.message_from_bytes(raw)
                    results.append(
                        {
                            "account": user,
                            "label": label,
                            "uid": uid,
                            "from": _decode_mime(msg.get("From", "")),
                            "subject": _decode_mime(msg.get("Subject", "(Sin asunto)")),
                            "date": msg.get("Date", ""),
                            "snippet": _extract_snippet(msg),
                        }
                    )
        except Exception as e:
            logger.warning("No se pudo revisar el correo %s (%s): %s", user, host, e)

    return results
