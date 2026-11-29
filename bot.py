#!/usr/bin/env python3
"""
Asistente Personal y de Proyectos en Telegram (texto + notas de voz).
- Conversación natural con memoria persistente (SQLite)
- Gestión de proyectos y vida personal en Google Sheets + Google Calendar
- Recordatorios programados con aviso directo en Telegram
- Lista de compras, lista de deseos y buscador de ofertas en tiempo real (Google Search)
"""

import asyncio
import json
import logging
import os
import tempfile
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Optional

from dotenv import load_dotenv
from google import genai
from google.genai import types
from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

MAIN_MENU_KEYBOARD = ReplyKeyboardMarkup(
    [
        ["📋 Tareas", "🚀 Innerevo", "📅 Hoy"],
        ["🔥 Rachas", "📖 Diario", "⏰ Avisos"],
        ["📝 Notas", "🛒 Compras", "📬 Emails"],
    ],
    resize_keyboard=True,
    is_persistent=True,
)

from email_monitor import fetch_unread_emails, load_email_accounts
from memory import MemoryStore
from organizer_bridge import OrganizerBridge, TZ

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("telegram_assistant")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip()
ALLOWED_USER_ID_RAW = os.getenv("ALLOWED_TELEGRAM_USER_ID", "").strip()
ALLOWED_USER_ID: Optional[int] = int(ALLOWED_USER_ID_RAW) if ALLOWED_USER_ID_RAW.isdigit() else None

memory = MemoryStore()
bridge = OrganizerBridge()
genai_client: Optional[genai.Client] = None


def get_genai_client() -> genai.Client:
    global genai_client
    if genai_client is None:
        if not GEMINI_API_KEY:
            raise RuntimeError("Falta GEMINI_API_KEY en el archivo .env")
        genai_client = genai.Client(api_key=GEMINI_API_KEY)
    return genai_client


DEFAULT_HABITS = [
    "Entrenar 20 minutos",
    "Estirar 10 minutos",
    "Leer 20 minutos",
    "Estudiar chino 30 minutos",
    "No porno",
    "Enviar sticker a Magda",
    "Meditar 10 minutos",
    "Gratitud (3 cosas positivas)",
    "Tocar el piano 15 minutos",
    "Limpiar 10 minutos la habitación",
    "Escribir objetivos diarios",
    "Apagar pantallas a las 21:00",
]


def get_target_chat_id() -> Optional[int]:
    if ALLOWED_USER_ID is not None:
        return ALLOWED_USER_ID
    saved = memory.get_setting("primary_chat_id")
    return int(saved) if saved and saved.lstrip("-").isdigit() else None


def is_authorized(update: Update) -> bool:
    if update.effective_chat:
        chat_id = update.effective_chat.id
        if ALLOWED_USER_ID is None or (update.effective_user and update.effective_user.id == ALLOWED_USER_ID):
            memory.set_setting("primary_chat_id", str(chat_id))
            memory.ensure_default_habits(chat_id, DEFAULT_HABITS)
    if ALLOWED_USER_ID is None:
        return True
    user = update.effective_user
    return bool(user and user.id == ALLOWED_USER_ID)


def build_system_prompt(chat_id: int) -> str:
    now = datetime.now(TZ)
    recent_notes = memory.get_recent_notes(chat_id, limit=8)
    pending_shopping = memory.list_shopping_items(chat_id, status="pending")[:10]
    pending_reminders = memory.list_pending_reminders(chat_id)[:8]

    notes_block = (
        "\n".join(f"- [{n['category']}] {n['content']}" for n in recent_notes)
        if recent_notes
        else "(Sin notas guardadas todavía)"
    )
    shopping_block = (
        "\n".join(
            f"- [{s['category']}] {s['item']}"
            + (f" (precio objetivo: {s['target_price']})" if s["target_price"] else "")
            for s in pending_shopping
        )
        if pending_shopping
        else "(Lista de compras vacía)"
    )
    reminders_block = (
        "\n".join(f"- {r['trigger_at']}: {r['message']}" for r in pending_reminders)
        if pending_reminders
        else "(Sin recordatorios pendientes)"
    )

    return f"""Eres el asistente personal de vida y proyectos de Edgar en Telegram.
Fecha y hora actual en España (Europe/Madrid): {now.strftime('%Y-%m-%d %H:%M (%A)')}.

Tu rol:
- Habla en español natural, cercano, claro y directo (respuestas breves pensadas para leer en móvil).
- Ayudas a Edgar con TODO:
  1. Proyectos de trabajo: Innerevo / Inerevo (`@innerevo`, marca personal de mentoría 1 a 1 premium para personas de negocios, closers y emprendedores — foco en reach y followers — y vertical Language Revolution / LR), Pramar Drinks (PD), GHS Villas (GV), Nova Solutions (NS).
     - Kit y automatización de contenido: `~/Kit-Innerevo` (La Nave, Wide Studio y `editor-video-ia` con identidad `@innerevo`) y publicación por API en `~/Kit-Innerevo/Agencia/publicar/` (YouTube conectado al canal «Aprende Idiomas con Edgar»; Instagram y TikTok pendientes de API).
  2. Vida personal y rutinas diarias (Personal / PE): tareas de casa (lavadora, limpiar, cocinar), entrenamientos, quedar con gente (ej. Magda), recados, hábitos y reflexiones/"rayadas".
  3. Compras del día a día, lista de deseos (Black Friday, caprichos, equipamiento) y búsqueda de ofertas/recomendaciones reales en internet.
- Distingue siempre entre:
  * Desahogarse / reflexiones / resumen del día → escucha, guarda el resumen con `save_daily_journal` o `save_note`, y **propón 1 a 3 tareas concretas** basadas en lo que contó preguntando si quiere que las añadas al tablero o calendario.
  * Tareas pendientes → usa `add_task`.
  * Eventos con hora fija (ej. quedar con Magda, entrenar a las 19:00) → usa `schedule_event`.
  * Avisos puntuales (ej. "recuérdame sacar la lavadora en 1 hora") → usa `add_reminder` con fecha ISO en hora de Madrid.
  * Compras o deseos → usa `add_shopping_item` (categoría: `dia_a_dia`, `deseo`, `oferta`).
  * Petición de ofertas o recomendaciones de compra → usa `search_deals_and_recommendations`.

Contexto actual de Edgar:
[Notas recientes]
{notes_block}

[Lista de compras / deseos pendientes]
{shopping_block}

[Recordatorios pendientes]
{reminders_block}
"""


def build_tools_for_chat(chat_id: int):
    """Devuelve las funciones Python que Gemini puede invocar automáticamente."""

    def add_task(project: str, task_name: str, priority: str = "YELLOW") -> str:
        """Añade una tarea al Tablero Maestro de Google Sheets.
        project: 'Personal', 'Inerevo', 'Pramar Drinks', 'GHS Villas' o 'Nova Solutions'.
        priority: 'RED' (urgente), 'YELLOW' (media), 'GREEN' (baja) o 'PURPLE' (backlog).
        """
        res = bridge.add_task(project=project, task_name=task_name, priority=priority)
        return json.dumps(res, ensure_ascii=False)

    def list_active_tasks(project: str = "") -> str:
        """Lista las tareas activas del Tablero Maestro. Pasa project vacío para ver todos los proyectos."""
        res = bridge.list_active_tasks(project=project or None)
        return json.dumps(res, ensure_ascii=False)

    def schedule_event(
        title: str,
        date_str: str,
        start_time: str,
        duration_minutes: int = 30,
        project: str = "Personal",
        description: str = "",
    ) -> str:
        """Agenda un evento en Google Calendar.
        date_str: formato YYYY-MM-DD.
        start_time: formato HH:MM (24h, hora de Madrid).
        project: 'Personal', 'Inerevo', 'Pramar Drinks', 'GHS Villas' o 'Nova Solutions'.
        """
        res = bridge.schedule_event(
            title=title,
            date_str=date_str,
            start_time=start_time,
            duration_minutes=duration_minutes,
            project=project,
            description=description,
        )
        return json.dumps(res, ensure_ascii=False)

    def list_schedule(date_str: str = "") -> str:
        """Consulta los eventos de Google Calendar para una fecha YYYY-MM-DD (vacío = hoy)."""
        res = bridge.list_schedule(date_str=date_str or None)
        return json.dumps(res, ensure_ascii=False)

    def save_note(category: str, content: str) -> str:
        """Guarda una nota personal, reflexión, idea o rutina de entrenamiento en la memoria persistente.
        category: por ejemplo 'personal', 'entreno', 'reflexion', 'idea', 'rutina'.
        """
        note_id = memory.add_note(chat_id, category, content)
        return json.dumps({"ok": True, "id": note_id, "category": category, "content": content}, ensure_ascii=False)

    def search_notes(query: str) -> str:
        """Busca en las notas personales guardadas anteriormente."""
        rows = memory.search_notes(chat_id, query)
        return json.dumps(rows, ensure_ascii=False)

    def add_reminder(message: str, trigger_at_iso: str) -> str:
        """Programa un aviso por Telegram.
        trigger_at_iso: fecha y hora ISO con zona horaria de Madrid, ej. '2026-11-24T19:30:00+01:00'.
        """
        rem_id = memory.add_reminder(chat_id, message, trigger_at_iso)
        return json.dumps({"ok": True, "id": rem_id, "message": message, "trigger_at": trigger_at_iso}, ensure_ascii=False)

    def add_shopping_item(
        item: str,
        category: str = "dia_a_dia",
        target_price: str = "",
        notes: str = "",
    ) -> str:
        """Añade un producto a la lista de compras o deseos.
        category: 'dia_a_dia' (super/casa), 'deseo' (pendiente de comprar/capricho) o 'oferta' (esperando chollo/Black Friday).
        """
        item_id = memory.add_shopping_item(chat_id, item, category, target_price, notes)
        return json.dumps({"ok": True, "id": item_id, "item": item, "category": category}, ensure_ascii=False)

    def list_shopping_items(category: str = "") -> str:
        """Lista los artículos pendientes de compra o en seguimiento de ofertas."""
        rows = memory.list_shopping_items(chat_id, status="pending", category=category or None)
        return json.dumps(rows, ensure_ascii=False)

    def mark_shopping_bought(item_query: str) -> str:
        """Marca como comprado un artículo de la lista de compras."""
        count = memory.mark_shopping_bought(chat_id, item_query)
        return json.dumps({"ok": True, "updated": count}, ensure_ascii=False)

    def search_deals_and_recommendations(query: str) -> str:
        """Busca en internet ofertas actuales, precios en España y recomendaciones de compra usando Google Search."""
        client = get_genai_client()
        prompt = (
            f"Busca en internet ofertas actuales en España (tiendas fiables como Amazon.es, PcComponentes, "
            f"El Corte Inglés, Decathlon, etc.) y recomendaciones concretas para: {query}. "
            f"Devuelve precios aproximados, mejores opciones calidad-precio y enlaces o nombres de tienda claros."
        )
        resp = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())],
                temperature=0.3,
            ),
        )
        return resp.text or "No encontré resultados claros ahora mismo."

    def check_recent_emails() -> str:
        """Revisa los correos no leídos en todas las cuentas de email configuradas."""
        accounts = load_email_accounts()
        if not accounts:
            return json.dumps({"ok": False, "error": "No hay cuentas configuradas en email_accounts.json"}, ensure_ascii=False)
        emails = fetch_unread_emails(max_per_account=5)
        return json.dumps({"ok": True, "accounts": len(accounts), "unread": emails}, ensure_ascii=False)

    def add_habit(name: str) -> str:
        """Crea un hábito diario para seguir su racha (ej. 'Entrenar', 'Leer 20 min', 'Acostarme antes de las 12')."""
        hid = memory.add_habit(chat_id, name)
        return json.dumps({"ok": True, "id": hid, "name": name}, ensure_ascii=False)

    def mark_habit_done(habit_name: str, date_str: str = "") -> str:
        """Marca un hábito como completado hoy (o en la fecha YYYY-MM-DD indicada) y actualiza la racha."""
        day = date_str or datetime.now(TZ).strftime("%Y-%m-%d")
        matched = memory.mark_habit_done(chat_id, habit_name, day)
        if not matched:
            return json.dumps({"ok": False, "error": f"No encontré un hábito parecido a '{habit_name}'"}, ensure_ascii=False)
        streaks = memory.get_habits_with_streaks(chat_id, datetime.now(TZ).strftime("%Y-%m-%d"))
        current = next((s for s in streaks if s["name"] == matched), None)
        return json.dumps({"ok": True, "habit": matched, "date": day, "streak": current["streak"] if current else 1}, ensure_ascii=False)

    def get_habit_streaks() -> str:
        """Devuelve todos los hábitos diarios activos con su racha actual y si están hechos hoy."""
        today_str = datetime.now(TZ).strftime("%Y-%m-%d")
        return json.dumps(memory.get_habits_with_streaks(chat_id, today_str), ensure_ascii=False)

    def save_daily_journal(summary: str, mood: str = "", highlights: str = "", date_str: str = "") -> str:
        """Guarda el resumen diario / entrada de diario personal de Edgar (lo que hizo hoy, reflexiones, estado de ánimo)."""
        day = date_str or datetime.now(TZ).strftime("%Y-%m-%d")
        entry_id = memory.save_journal_entry(chat_id, day, summary, mood, highlights)
        return json.dumps({"ok": True, "id": entry_id, "date": day}, ensure_ascii=False)

    def list_journal_entries(limit: int = 7) -> str:
        """Recupera las últimas entradas del diario personal de Edgar."""
        return json.dumps(memory.get_recent_journal(chat_id, limit=limit), ensure_ascii=False)

    return [
        add_task,
        list_active_tasks,
        schedule_event,
        list_schedule,
        save_note,
        search_notes,
        add_reminder,
        add_shopping_item,
        list_shopping_items,
        mark_shopping_bought,
        search_deals_and_recommendations,
        check_recent_emails,
        add_habit,
        mark_habit_done,
        get_habit_streaks,
        save_daily_journal,
        list_journal_entries,
    ]


def run_gemini_turn(chat_id: int, user_text: str, audio_bytes: Optional[bytes] = None, audio_mime: str = "audio/ogg") -> str:
    client = get_genai_client()
    history = memory.get_recent_messages(chat_id, limit=14)

    contents = []
    for msg in history:
        role = "user" if msg["role"] == "user" else "model"
        contents.append(types.Content(role=role, parts=[types.Part.from_text(text=msg["content"])]))

    user_parts = []
    if audio_bytes:
        user_parts.append(types.Part.from_bytes(data=audio_bytes, mime_type=audio_mime))
        user_parts.append(
            types.Part.from_text(
                text=user_text or "Escucha esta nota de voz de Edgar y responde o ejecuta las acciones necesarias."
            )
        )
    else:
        user_parts.append(types.Part.from_text(text=user_text))

    contents.append(types.Content(role="user", parts=user_parts))

    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=build_system_prompt(chat_id),
            tools=build_tools_for_chat(chat_id),
            temperature=0.5,
        ),
    )

    reply_text = (response.text or "Listo.").strip()
    saved_user_label = user_text if user_text else "[Nota de voz]"
    memory.add_message(chat_id, "user", saved_user_label)
    memory.add_message(chat_id, "assistant", reply_text)
    return reply_text


# ── Comandos de Telegram ───────────────────────────────────────────────────
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    user = update.effective_user
    uid = user.id if user else "?"
    lock_hint = (
        f"\n\n🔒 *Tu Telegram User ID es* `{uid}`. Ponlo en `ALLOWED_TELEGRAM_USER_ID` en `.env` para hacerlo 100% privado."
        if ALLOWED_USER_ID is None
        else ""
    )
    text = (
        "¡Hola Edgar! Soy tu asistente personal y de proyectos.\n\n"
        "Puedes escribirme o mandarme **notas de voz** con cualquier cosa:\n"
        "• Rutinas de casa, entrenos, recados y planes (ej. lavadora, gym, quedar con Magda)\n"
        "• Tareas y calendario de tus proyectos (Inerevo, Pramar, GHS Villas, Nova, Personal)\n"
        "• Rayadas, notas e ideas para ordenar la cabeza\n"
        "• Lista de compras, lista de deseos y búsqueda de ofertas\n\n"
        "Comandos rápidos: /hoy · /tareas · /rachas · /diario · /compras · /ofertas · /emails · /notas · /recordatorios · /reset"
        + lock_hint
    )
    await update.message.reply_text(text, parse_mode="Markdown", reply_markup=MAIN_MENU_KEYBOARD)


async def cmd_hoy(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    await update.message.chat.send_action("typing")
    try:
        events = await asyncio.to_thread(bridge.list_schedule)
    except Exception as e:
        await update.message.reply_text(f"No pude leer tu calendario: {e}")
        return
    if not events:
        await update.message.reply_text("Hoy no tienes eventos agendados en Google Calendar.")
        return
    lines = ["📅 *Tu agenda de hoy:*"] + [f"• `{e['start']}–{e['end']}` {e['summary']}" for e in events]
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


def _build_tasks_keyboard(tasks_by_proj: dict) -> tuple[str, InlineKeyboardMarkup]:
    emoji = {"RED": "🔴", "YELLOW": "🟡", "GREEN": "🟢", "PURPLE": "🟣"}
    buttons = []
    total = 0
    for proj, tasks in tasks_by_proj.items():
        for t in tasks[:6]:
            total += 1
            prio = emoji.get(t["priority"], "⚪")
            code = t["project_code"]
            row_idx = t["row_index"]
            label = f"⬜ {prio} [{code}] {t['task_name']}"
            if len(label) > 58:
                label = label[:55] + "…"
            buttons.append([InlineKeyboardButton(label, callback_data=f"done:{code}:{row_idx}")])
    header = (
        f"📋 *Tareas pendientes ({total}):*\nPulsa cualquier tarea para tacharla directamente en el Tablero Maestro:"
        if total
        else "✅ No tienes tareas pendientes en el Tablero Maestro."
    )
    return header, InlineKeyboardMarkup(buttons)


async def cmd_tareas(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    await update.message.chat.send_action("typing")
    try:
        tasks_by_proj = await asyncio.to_thread(bridge.list_active_tasks)
    except Exception as e:
        await update.message.reply_text(f"No pude leer el Tablero Maestro: {e}")
        return
    text, kb = _build_tasks_keyboard(tasks_by_proj)
    await update.message.reply_text(text, parse_mode="Markdown", reply_markup=kb)


async def cmd_innerevo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    await update.message.chat.send_action("typing")
    try:
        tasks_by_proj = await asyncio.to_thread(bridge.list_active_tasks, "Inerevo")
    except Exception as e:
        await update.message.reply_text(f"No pude leer las tareas de Innerevo: {e}")
        return
    text, kb = _build_tasks_keyboard(tasks_by_proj)
    status_line = (
        "🚀 *Innerevo (`@innerevo`)* · Mentoría 1 a 1 · Foco: Reach & Followers\n"
        "📡 APIs: YouTube ✅ · Instagram ⏳ · TikTok ⏳\n\n"
    )
    await update.message.reply_text(status_line + text, parse_mode="Markdown", reply_markup=kb)


async def handle_task_checkbox(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data or not query.data.startswith("done:"):
        return
    if not is_authorized(update):
        await query.answer("No autorizado", show_alert=True)
        return
    _, code, row_str = query.data.split(":", 2)
    await query.answer("Marcando como completada…")
    try:
        await asyncio.to_thread(bridge.toggle_task_completed, code, int(row_str), True)
        tasks_by_proj = await asyncio.to_thread(bridge.list_active_tasks)
        text, kb = _build_tasks_keyboard(tasks_by_proj)
        await query.edit_message_text(text, parse_mode="Markdown", reply_markup=kb)
    except Exception as e:
        logger.exception("Error tachando tarea")
        await query.answer(f"Error: {e}", show_alert=True)


async def cmd_compras(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    items = memory.list_shopping_items(update.effective_chat.id, status="pending")
    if not items:
        await update.message.reply_text("Tu lista de compras y deseos está vacía. Dime qué quieres añadir.")
        return
    lines = ["🛒 *Lista de compras y deseos:*"]
    for it in items:
        extra = f" — obj: {it['target_price']}" if it["target_price"] else ""
        lines.append(f"• `[{it['category']}]` {it['item']}{extra}")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def cmd_ofertas(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    chat_id = update.effective_chat.id
    query = " ".join(context.args).strip()
    if not query:
        items = memory.list_shopping_items(chat_id, status="pending")
        if not items:
            await update.message.reply_text("Uso: `/ofertas auriculares sony` o añade antes productos a `/compras`.", parse_mode="Markdown")
            return
        query = ", ".join(it["item"] for it in items[:5])
    await update.message.chat.send_action("typing")
    reply = await asyncio.to_thread(
        run_gemini_turn,
        chat_id,
        f"Busca ofertas actuales y recomendaciones de compra en España para: {query}",
    )
    await update.message.reply_text(reply)


async def cmd_emails(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    accounts = load_email_accounts()
    if not accounts:
        await update.message.reply_text(
            "Todavía no hay cuentas en `email_accounts.json`. Copia `email_accounts.example.json` a `email_accounts.json` y añade tus cuentas con su contraseña de aplicación.",
            parse_mode="Markdown",
        )
        return
    await update.message.chat.send_action("typing")
    unread = await asyncio.to_thread(fetch_unread_emails, 5)
    if not unread:
        await update.message.reply_text(f"📬 Revisadas {len(accounts)} cuenta(s): no tienes correos nuevos sin leer.")
        return
    lines = [f"📬 *Correos no leídos ({len(unread)}):*"]
    for m in unread[:10]:
        lines.append(f"• *[{m['label']}]* {m['subject']} — _{m['from']}_")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


def _build_habits_view(chat_id: int, header: str = "🔥 *Tus rachas de hábitos:*") -> tuple[str, InlineKeyboardMarkup]:
    memory.ensure_default_habits(chat_id, DEFAULT_HABITS)
    today_str = datetime.now(TZ).strftime("%Y-%m-%d")
    habits = memory.get_habits_with_streaks(chat_id, today_str)
    buttons = []
    for h in habits:
        check = "✅" if h["done_today"] else "⬜"
        fire = f" 🔥 {h['streak']}d" if h["streak"] > 0 else " (0d)"
        buttons.append([InlineKeyboardButton(f"{check} {h['name']}{fire}", callback_data=f"habit:{h['id']}")])
    text = (
        f"{header}\nPulsa cada hábito para marcarlo hecho hoy, o cuéntame cómo fue tu día para guardarlo en /diario."
    )
    return text, InlineKeyboardMarkup(buttons)


async def cmd_rachas(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    msg, kb = _build_habits_view(update.effective_chat.id)
    await update.message.reply_text(msg, parse_mode="Markdown", reply_markup=kb)


async def handle_habit_checkbox(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data or not query.data.startswith("habit:"):
        return
    if not is_authorized(update):
        await query.answer("No autorizado", show_alert=True)
        return
    habit_id = int(query.data.split(":", 1)[1])
    today_str = datetime.now(TZ).strftime("%Y-%m-%d")
    now_done = memory.toggle_habit_by_id(habit_id, today_str)
    await query.answer("✅ ¡Hecho!" if now_done else "⬜ Desmarcado")
    msg, kb = _build_habits_view(update.effective_chat.id)
    await query.edit_message_text(msg, parse_mode="Markdown", reply_markup=kb)


async def cmd_diario(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    entries = memory.get_recent_journal(update.effective_chat.id, limit=7)
    if not entries:
        await update.message.reply_text("Todavía no hay entradas en tu diario. Cuéntame qué tal fue tu día por texto o nota de voz.")
        return
    lines = ["📖 *Tu diario reciente:*"]
    for e in entries:
        mood = f" ({e['mood']})" if e["mood"] else ""
        lines.append(f"\n*{e['log_date']}*{mood}\n{e['summary']}")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def cmd_notas(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    notes = memory.get_recent_notes(update.effective_chat.id, limit=12)
    if not notes:
        await update.message.reply_text("Todavía no tienes notas guardadas.")
        return
    lines = ["📝 *Últimas notas:*"] + [f"• `[{n['category']}]` {n['content']}" for n in notes]
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def cmd_recordatorios(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    rems = memory.list_pending_reminders(update.effective_chat.id)
    if not rems:
        await update.message.reply_text("No tienes recordatorios pendientes.")
        return
    lines = ["⏰ *Recordatorios pendientes:*"] + [f"• `{r['trigger_at']}` — {r['message']}" for r in rems]
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def cmd_reset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    memory.clear_messages(update.effective_chat.id)
    await update.message.reply_text("Conversación reiniciada (tus notas, compras y tareas siguen guardadas).")


# ── Mensajes de texto y notas de voz ───────────────────────────────────────
MENU_ROUTES = {
    "📋 Tareas": cmd_tareas,
    "🚀 Innerevo": cmd_innerevo,
    "📅 Hoy": cmd_hoy,
    "🔥 Rachas": cmd_rachas,
    "📖 Diario": cmd_diario,
    "⏰ Avisos": cmd_recordatorios,
    "📝 Notas": cmd_notas,
    "🛒 Compras": cmd_compras,
    "📬 Emails": cmd_emails,
}


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update) or not update.message or not update.message.text:
        return
    txt = update.message.text.strip()
    if txt in MENU_ROUTES:
        await MENU_ROUTES[txt](update, context)
        return
    await update.message.chat.send_action("typing")
    try:
        reply = await asyncio.to_thread(run_gemini_turn, update.effective_chat.id, txt)
    except Exception as e:
        logger.exception("Error procesando mensaje de texto")
        reply = f"Hubo un error al procesar tu mensaje: {e}"
    await update.message.reply_text(reply, reply_markup=MAIN_MENU_KEYBOARD)


async def handle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update) or not update.message:
        return
    media = update.message.voice or update.message.audio
    if not media:
        return
    await update.message.chat.send_action("typing")
    try:
        tg_file = await context.bot.get_file(media.file_id)
        mime = getattr(media, "mime_type", None) or "audio/ogg"
        suffix = ".mp3" if "mpeg" in mime else ".ogg"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp_path = tmp.name
        await tg_file.download_to_drive(tmp_path)
        with open(tmp_path, "rb") as f:
            audio_bytes = f.read()
        os.unlink(tmp_path)
        reply = await asyncio.to_thread(
            run_gemini_turn,
            update.effective_chat.id,
            "",
            audio_bytes,
            mime,
        )
    except Exception as e:
        logger.exception("Error procesando nota de voz")
        reply = f"No pude procesar la nota de voz: {e}"
    await update.message.reply_text(reply, reply_markup=MAIN_MENU_KEYBOARD)


# ── Bucle periódico de recordatorios (sin depender de JobQueue) ────────────
async def reminders_loop(app: Application) -> None:
    while True:
        try:
            now_iso = datetime.now(TZ).isoformat()
            due = memory.get_due_reminders(now_iso)
            for r in due:
                try:
                    await app.bot.send_message(chat_id=r["chat_id"], text=f"⏰ Recordatorio: {r['message']}")
                    memory.mark_reminder_sent(r["id"])
                except Exception:
                    logger.exception("No se pudo enviar el recordatorio %s", r["id"])
        except Exception:
            logger.exception("Error comprobando recordatorios")
        await asyncio.sleep(30)


def _is_email_important(mail_item: dict) -> tuple[bool, str]:
    """Usa Gemini para filtrar spam/newsletters y resumir en 1 línea los correos importantes."""
    try:
        client = get_genai_client()
        prompt = (
            "Eres un filtro de alertas de correo para Edgar. Responde SOLO en JSON estricto con "
            '{"important": true/false, "summary": "resumen breve en 1 frase en español"}.\n'
            "Marca important=true solo para correos humanos, clientes, pagos, multas, citas, bancos, "
            "problemas urgentes o reservas; false para newsletters, promociones o notificaciones automáticas irrelevantes.\n\n"
            f"Cuenta: {mail_item['label']}\nDe: {mail_item['from']}\nAsunto: {mail_item['subject']}\n"
            f"Fragmento: {mail_item['snippet'][:350]}"
        )
        resp = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0.1, response_mime_type="application/json"),
        )
        data = json.loads(resp.text or "{}")
        return bool(data.get("important", False)), str(data.get("summary", mail_item["subject"]))
    except Exception:
        return True, mail_item["subject"]


async def email_alerts_loop(app: Application) -> None:
    """Comprueba todas las cuentas de correo cada 5 minutos y avisa por Telegram si hay algo importante."""
    while True:
        await asyncio.sleep(300)
        target_chat = get_target_chat_id()
        if target_chat is None or not load_email_accounts():
            continue
        try:
            unread = await asyncio.to_thread(fetch_unread_emails, 6)
            for item in unread:
                if memory.is_email_seen(item["account"], item["uid"]):
                    continue
                memory.mark_email_seen(item["account"], item["uid"])
                important, summary = await asyncio.to_thread(_is_email_important, item)
                if important:
                    msg = (
                        f"📩 *Correo importante ({item['label']})*\n"
                        f"*De:* {item['from']}\n"
                        f"*Asunto:* {item['subject']}\n"
                        f"💡 {summary}"
                    )
                    await app.bot.send_message(chat_id=target_chat, text=msg, parse_mode="Markdown")
        except Exception:
            logger.exception("Error en el monitor de correos")


async def habit_checkin_21h_loop(app: Application) -> None:
    """Envía el resumen y check-in diario de rachas de hábitos todos los días a las 21:00 (hora de Madrid)."""
    last_sent_date: Optional[str] = None
    while True:
        await asyncio.sleep(30)
        target_chat = get_target_chat_id()
        if target_chat is None:
            continue
        now = datetime.now(TZ)
        today_str = now.strftime("%Y-%m-%d")
        if now.hour == 21 and now.minute == 0 and last_sent_date != today_str:
            last_sent_date = today_str
            try:
                msg, kb = _build_habits_view(target_chat, header="🌙 *Check-in de las 21:00 — Rachas de hábitos:*")
                await app.bot.send_message(chat_id=target_chat, text=msg, parse_mode="Markdown", reply_markup=kb)
            except Exception:
                logger.exception("Error enviando el check-in de rachas de las 21:00")


async def post_init(app: Application) -> None:
    await app.bot.set_my_commands(
        [
            BotCommand("start", "Abrir menú principal"),
            BotCommand("tareas", "Resumen de tareas pendientes"),
            BotCommand("innerevo", "Tareas y estado de Innerevo"),
            BotCommand("hoy", "Agenda de hoy en Google Calendar"),
            BotCommand("rachas", "Tus rachas de hábitos"),
            BotCommand("diario", "Tu diario y resúmenes diarios"),
            BotCommand("compras", "Lista de compras y deseos"),
            BotCommand("ofertas", "Buscar ofertas en internet"),
            BotCommand("emails", "Revisar correos importantes"),
            BotCommand("notas", "Tus notas y reflexiones"),
            BotCommand("recordatorios", "Recordatorios pendientes"),
        ]
    )
    asyncio.create_task(reminders_loop(app))
    asyncio.create_task(email_alerts_loop(app))
    asyncio.create_task(habit_checkin_21h_loop(app))


def bootstrap_cloud_files() -> None:
    """En la nube (Render), reconstruye los JSON de Google desde variables de entorno sin subir secretos a Git."""
    base = os.path.dirname(os.path.abspath(__file__))
    for env_key, filename in (
        ("GOOGLE_TOKEN_JSON", "token_inerevo.json"),
        ("GOOGLE_CLIENT_SECRET_JSON", "client_secret_inerevo.json"),
    ):
        raw = os.getenv(env_key, "").strip()
        target = os.path.join(base, filename)
        if raw and not os.path.exists(target):
            with open(target, "w", encoding="utf-8") as f:
                f.write(raw)
            logger.info("Archivo %s reconstruido desde variable de entorno %s", filename, env_key)


def start_health_server() -> None:
    """Servidor HTTP mínimo para Render Web Service (responde 200 OK en $PORT)."""
    port_raw = os.getenv("PORT", "").strip()
    if not port_raw.isdigit():
        return
    port = int(port_raw)

    class _HealthHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"EdgarOrganizerBot OK")

        def log_message(self, format, *args):
            return

    server = HTTPServer(("0.0.0.0", port), _HealthHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    logger.info("Health server escuchando en 0.0.0.0:%s", port)


def main() -> None:
    bootstrap_cloud_files()
    start_health_server()

    if not TELEGRAM_BOT_TOKEN:
        raise SystemExit("❌ Falta TELEGRAM_BOT_TOKEN en telegram_assistant/.env")
    if not GEMINI_API_KEY:
        raise SystemExit("❌ Falta GEMINI_API_KEY en telegram_assistant/.env")

    app = Application.builder().token(TELEGRAM_BOT_TOKEN).post_init(post_init).build()

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("hoy", cmd_hoy))
    app.add_handler(CommandHandler("tareas", cmd_tareas))
    app.add_handler(CommandHandler("innerevo", cmd_innerevo))
    app.add_handler(CommandHandler("rachas", cmd_rachas))
    app.add_handler(CommandHandler("diario", cmd_diario))
    app.add_handler(CommandHandler("compras", cmd_compras))
    app.add_handler(CommandHandler("ofertas", cmd_ofertas))
    app.add_handler(CommandHandler("emails", cmd_emails))
    app.add_handler(CommandHandler("notas", cmd_notas))
    app.add_handler(CommandHandler("recordatorios", cmd_recordatorios))
    app.add_handler(CommandHandler("reset", cmd_reset))

    app.add_handler(CallbackQueryHandler(handle_task_checkbox, pattern=r"^done:"))
    app.add_handler(CallbackQueryHandler(handle_habit_checkbox, pattern=r"^habit:"))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, handle_voice))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    logger.info("🤖 Asistente de Telegram iniciado (modelo: %s)", GEMINI_MODEL)
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
