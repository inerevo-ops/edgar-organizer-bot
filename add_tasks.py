#!/usr/bin/env python3
"""
Script para añadir tareas nuevas al Tablero Maestro y agendar eventos específicos en el calendario.
Uso: python3 add_tasks.py
"""

import sys
import os

# Añadir directorio base al path para reutilizar daily_organizer
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from daily_organizer import DailyOrganizer, PROJECTS, COLORS, create_cell
import zoneinfo
from datetime import datetime, timedelta

TZ = zoneinfo.ZoneInfo("Europe/Madrid")

# ==============================================================================
# Nuevas tareas a añadir
# Estructura: (project_name, task_text, priority)
#   project_name: "GHS Villas", "Pramar Drinks", "Language Revolution", "Nova Solutions"
#   priority: "RED", "YELLOW", "GREEN", "PURPLE"
# ==============================================================================

NEW_TASKS = [
    # ── GHS Villas ──────────────────────────────────────────────────────────
    ("GHS Villas",        "Terminar lo de las portadas",                            "RED"),
    ("GHS Villas",        "Mirar lo de las descripciones",                          "YELLOW"),
    ("GHS Villas",        "Campaña de Brevo",                                        "GREEN"),

    # ── Pramar Drinks ────────────────────────────────────────────────────────
    ("Pramar Drinks",     "Preparar reunión Antigravity viernes",                   "YELLOW"),

    # ── Language Revolution ──────────────────────────────────────────────────
    ("Language Revolution", "50 leads para Pepe",                                   "RED"),
    ("Language Revolution", "Crear audios Google AI Studio para Jorge 5678",        "YELLOW"),
    ("Language Revolution", "David: crear audios de la semana",                     "YELLOW"),
    ("Language Revolution", "David: crear material semana 2",                       "YELLOW"),
    ("Language Revolution", "Material Breaking Bad urgente",                         "YELLOW"),
    ("Language Revolution", "Crear más material para David",                         "RED"),
    ("Language Revolution", "Crear más material para Jorge",                         "RED"),
    ("Language Revolution", "Agendar llamadas con los dos estudiantes",             "YELLOW"),
]

# ==============================================================================
# Eventos de calendario con hora fija
# Estructura: (project_code, summary, start_iso, end_iso, description)
# ==============================================================================

CALENDAR_EVENTS = [
    # Preparar reunión Antigravity → mañana (2026-08-14) a las 12:00
    (
        "PD",
        "Preparar reunión Antigravity viernes",
        "2026-08-14T12:00:00+02:00",
        "2026-08-14T12:30:00+02:00",
        "Preparación previa a la reunión del viernes."
    ),
    # Reunión con Juliette y Cayetana → mañana (2026-08-14) de 13:00 a 14:00
    (
        "PD",
        "Reunión con Juliette y Cayetana",
        "2026-08-14T13:00:00+02:00",
        "2026-08-14T14:00:00+02:00",
        "Reunión mensual con Juliette y Cayetana."
    ),
]


def get_spreadsheet_id(organizer):
    return organizer.get_or_create_spreadsheet()


def read_existing_tasks(organizer, spreadsheet_id):
    """Lee las tareas activas actuales del Tablero Maestro."""
    return organizer.get_active_tasks(spreadsheet_id)


def append_tasks_to_board(organizer, spreadsheet_id, new_tasks_by_project):
    """
    Añade nuevas tareas al final de las existentes en el Tablero Maestro,
    sin sobrescribir las actuales.
    """
    sheets_svc = organizer.sheets_service

    # Obtener sheetId del Tablero Maestro
    ss_metadata = sheets_svc.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
    tablero_id = next(
        sheet['properties']['sheetId']
        for sheet in ss_metadata['sheets']
        if sheet['properties']['title'] == "Tablero Maestro"
    )

    # Leer las tareas actuales para conocer cuántas hay por proyecto
    existing = read_existing_tasks(organizer, spreadsheet_id)
    
    # Calcular el número de filas ocupadas por proyecto (empezando en fila 3, índice 2)
    rows_used = {p["name"]: len(existing[p["name"]]) for p in PROJECTS}
    max_existing = max(rows_used.values()) if any(rows_used.values()) else 0

    # Construir las filas a escribir
    # Determinamos el número total de filas que necesitaremos tras el append
    max_new = max([len(tasks) for tasks in new_tasks_by_project.values()] + [0])
    
    # Leer el tablero completo actual (valores) para determinar primera fila vacía por proyecto
    first_empty_row = {}
    for p in PROJECTS:
        first_empty_row[p["name"]] = rows_used[p["name"]]  # 0-indexed offset desde fila 3

    # Para cada proyecto con tareas nuevas, las escribimos en las filas vacías tras las existentes
    requests = []

    for p in PROJECTS:
        proj_name = p["name"]
        col = p["col_idx"]
        tasks_to_add = new_tasks_by_project.get(proj_name, [])
        if not tasks_to_add:
            continue

        start_row_offset = first_empty_row[proj_name]  # offset desde fila 3 (índice 2)
        start_row_index = 2 + start_row_offset  # índice absoluto 0-based

        rows_data = []
        for task_text, priority in tasks_to_add:
            bg = COLORS.get(priority, COLORS["GREEN"])
            task_cell = create_cell(
                task_text,
                bg_color=bg,
                bold=False,
                font_size=10,
                align="LEFT",
                valign="MIDDLE",
                wrap=True
            )
            rows_data.append({"values": [task_cell]})

        # Escribir sólo la columna de texto (col+1); la col del checkbox ya tiene validación
        requests.append({
            "updateCells": {
                "rows": rows_data,
                "fields": "userEnteredValue,userEnteredFormat",
                "range": {
                    "sheetId": tablero_id,
                    "startRowIndex": start_row_index,
                    "endRowIndex": start_row_index + len(tasks_to_add),
                    "startColumnIndex": col + 1,
                    "endColumnIndex": col + 2
                }
            }
        })
        print(f"  [{proj_name}] Añadiendo {len(tasks_to_add)} tarea(s) desde fila {start_row_index + 1}")

    if requests:
        sheets_svc.spreadsheets().batchUpdate(
            spreadsheetId=spreadsheet_id,
            body={"requests": requests}
        ).execute()
        print("✅ Tareas añadidas al Tablero Maestro.")
    else:
        print("ℹ️  No hay nuevas tareas para añadir.")


def create_calendar_event(organizer, proj_code, summary, start_iso, end_iso, description=""):
    """Crea un evento de calendario con hora fija."""
    cal_ids = organizer.get_or_create_project_calendars()
    cal_id = cal_ids.get(proj_code, "primary")

    start_dt = datetime.fromisoformat(start_iso)
    end_dt = datetime.fromisoformat(end_iso)

    event_body = {
        'summary': f"[{proj_code}] {summary}",
        'description': description or 'Organizado automáticamente por Antigravity.',
        'start': {'dateTime': start_dt.isoformat(), 'timeZone': 'Europe/Madrid'},
        'end':   {'dateTime': end_dt.isoformat(),   'timeZone': 'Europe/Madrid'},
    }

    event = organizer.calendar_service.events().insert(calendarId=cal_id, body=event_body).execute()
    print(f"📅 Evento creado: '[{proj_code}] {summary}' → {start_dt.strftime('%d/%m/%Y %H:%M')} - {end_dt.strftime('%H:%M')} (ID: {event['id']})")
    return event['id']


def main():
    print("🚀 Iniciando adición de tareas...")
    organizer = DailyOrganizer()
    organizer.authenticate()

    spreadsheet_id = get_spreadsheet_id(organizer)

    # Organizar tareas por proyecto
    new_tasks_by_project = {p["name"]: [] for p in PROJECTS}
    for proj_name, task_text, priority in NEW_TASKS:
        new_tasks_by_project[proj_name].append((task_text, priority))

    print("\n📋 Añadiendo tareas al Tablero Maestro...")
    append_tasks_to_board(organizer, spreadsheet_id, new_tasks_by_project)

    print("\n📅 Creando eventos de calendario con hora fija...")
    for proj_code, summary, start_iso, end_iso, description in CALENDAR_EVENTS:
        create_calendar_event(organizer, proj_code, summary, start_iso, end_iso, description)

    print("\n✅ Todo listo. Resumen:")
    for proj_name, tasks in new_tasks_by_project.items():
        if tasks:
            print(f"\n  {proj_name}:")
            for text, prio in tasks:
                emoji = {"RED": "🔴", "YELLOW": "🟡", "GREEN": "🟢", "PURPLE": "🟣"}.get(prio, "⚪")
                print(f"    {emoji} {text}")
    print(f"\n  Eventos de calendario fijos:")
    for proj_code, summary, start_iso, *_ in CALENDAR_EVENTS:
        dt = datetime.fromisoformat(start_iso)
        print(f"    📅 [{proj_code}] {summary} → {dt.strftime('%d/%m %H:%M')}")


if __name__ == '__main__':
    main()
