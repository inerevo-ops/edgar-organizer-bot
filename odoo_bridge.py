"""
Puente hacia Odoo CRM (XML-RPC) para buscar leads/contactos, leer tanto las
notas internas (`description`) como todo el historial del Chatter (`mail.message`),
y preparar el enlace directo `wa.me` para enviar el WhatsApp en un toque.
"""

import os
import re
import ssl
import urllib.parse
import xmlrpc.client
from html import unescape
from typing import Dict, List, Optional


def _strip_html(raw: Optional[str]) -> str:
    if not raw:
        return ""
    text = re.sub(r"<br\s*/?>", "\n", str(raw), flags=re.IGNORECASE)
    text = re.sub(r"</p>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = unescape(text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _clean_phone_for_wa(phone: str) -> str:
    digits = re.sub(r"\D", "", phone or "")
    return digits


def build_whatsapp_link(phone: str, message: str) -> str:
    digits = _clean_phone_for_wa(phone)
    encoded = urllib.parse.quote(message or "")
    if digits:
        return f"https://wa.me/{digits}?text={encoded}"
    return f"https://wa.me/?text={encoded}"


class OdooBridge:
    def __init__(self):
        self.url = os.getenv("ODOO_URL", "https://pramar-drinks-sl.odoo.com").strip()
        self.db = os.getenv("ODOO_DB", "pramar-drinks-sl").strip()
        self.user = os.getenv("ODOO_USER", "").strip()
        self.api_key = os.getenv("ODOO_API_KEY", "").strip()

    def _connect(self):
        if not (self.url and self.db and self.user and self.api_key):
            raise RuntimeError("Faltan credenciales de Odoo (ODOO_URL, ODOO_DB, ODOO_USER, ODOO_API_KEY) en .env")
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        common = xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/common", context=ctx)
        uid = common.authenticate(self.db, self.user, self.api_key, {})
        if not uid:
            raise RuntimeError("No se pudo autenticar en Odoo. Revisa ODOO_USER / ODOO_API_KEY.")
        models = xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/object", context=ctx)
        return uid, models

    def lookup_lead_context(self, query: str, max_chatter: int = 20) -> Dict:
        """Busca un lead/oportunidad en crm.lead (o contacto en res.partner) y devuelve sus notas + chatter."""
        uid, models = self._connect()
        q = query.strip()

        # 1. Buscar en crm.lead por nombre, empresa o contacto
        domain = ["|", "|", ("name", "ilike", q), ("partner_name", "ilike", q), ("contact_name", "ilike", q)]
        leads = models.execute_kw(
            self.db,
            uid,
            self.api_key,
            "crm.lead",
            "search_read",
            [domain],
            {
                "fields": [
                    "id",
                    "name",
                    "partner_name",
                    "contact_name",
                    "email_from",
                    "phone",
                    "stage_id",
                    "description",
                    "partner_id",
                ],
                "limit": 5,
                "order": "write_date desc",
            },
        )

        if leads:
            lead = leads[0]
            lead_id = lead["id"]
            messages = models.execute_kw(
                self.db,
                uid,
                self.api_key,
                "mail.message",
                "search_read",
                [[("model", "=", "crm.lead"), ("res_id", "=", lead_id)]],
                {
                    "fields": ["date", "author_id", "message_type", "subtype_id", "subject", "body"],
                    "limit": max_chatter,
                    "order": "date desc",
                },
            )
            chatter_items: List[Dict] = []
            for m in reversed(messages):
                body_txt = _strip_html(m.get("body"))
                if not body_txt:
                    continue
                author = m["author_id"][1] if isinstance(m.get("author_id"), list) and len(m["author_id"]) > 1 else ""
                chatter_items.append(
                    {
                        "date": m.get("date", ""),
                        "author": author,
                        "type": m.get("message_type", ""),
                        "body": body_txt[:800],
                    }
                )

            phone = lead.get("phone") or ""
            # Si el lead no tiene teléfono directo, miramos el res.partner vinculado
            if not phone and isinstance(lead.get("partner_id"), list) and lead["partner_id"]:
                partner_id = lead["partner_id"][0]
                p_rows = models.execute_kw(
                    self.db,
                    uid,
                    self.api_key,
                    "res.partner",
                    "read",
                    [[partner_id]],
                    {"fields": ["phone", "mobile", "comment"]},
                )
                if p_rows:
                    phone = p_rows[0].get("mobile") or p_rows[0].get("phone") or ""

            stage = lead["stage_id"][1] if isinstance(lead.get("stage_id"), list) and len(lead["stage_id"]) > 1 else ""
            return {
                "ok": True,
                "source": "crm.lead",
                "lead_id": lead_id,
                "name": lead.get("name", ""),
                "company": lead.get("partner_name") or "",
                "contact": lead.get("contact_name") or "",
                "email": lead.get("email_from") or "",
                "phone": phone,
                "stage": stage,
                "internal_notes": _strip_html(lead.get("description")),
                "chatter": chatter_items,
                "other_matches": [l.get("name") for l in leads[1:]],
            }

        # 2. Fallback en res.partner
        partners = models.execute_kw(
            self.db,
            uid,
            self.api_key,
            "res.partner",
            "search_read",
            [[("name", "ilike", q)]],
            {"fields": ["id", "name", "email", "phone", "mobile", "comment"], "limit": 5},
        )
        if not partners:
            return {"ok": False, "error": f"No encontré ningún lead ni contacto en Odoo parecido a '{q}'."}

        p = partners[0]
        messages = models.execute_kw(
            self.db,
            uid,
            self.api_key,
            "mail.message",
            "search_read",
            [[("model", "=", "res.partner"), ("res_id", "=", p["id"])]],
            {"fields": ["date", "author_id", "message_type", "body"], "limit": max_chatter, "order": "date desc"},
        )
        chatter_items = []
        for m in reversed(messages):
            body_txt = _strip_html(m.get("body"))
            if not body_txt:
                continue
            author = m["author_id"][1] if isinstance(m.get("author_id"), list) and len(m["author_id"]) > 1 else ""
            chatter_items.append({"date": m.get("date", ""), "author": author, "body": body_txt[:800]})

        return {
            "ok": True,
            "source": "res.partner",
            "partner_id": p["id"],
            "name": p.get("name", ""),
            "email": p.get("email") or "",
            "phone": p.get("mobile") or p.get("phone") or "",
            "internal_notes": _strip_html(p.get("comment")),
            "chatter": chatter_items,
        }
