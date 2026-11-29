"""
Puente entre el bot de Telegram y el Sistema de Organización Diaria
(Google Sheets + Google Calendar en daily_organizer.py / add_tasks.py).
"""

import os
import sys
from datetime import datetime, timedelta
from typing import Dict, List, Optional

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
ANTIGRAVITY_DIR = os.path.dirname(CURRENT_DIR)
for _d in (CURRENT_DIR, ANTIGRAVITY_DIR):
    if _d not in sys.path:
        sys.path.insert(0, _d)

from daily_organizer import DailyOrganizer, PROJECTS, TZ
from add_tasks import append_tasks_to_board

PROJECT_ALIASES = {
    "inerevo": "Inerevo",
    "innerevo": "Inerevo",
    "@innerevo": "Inerevo",
    "kit-innerevo": "Inerevo",
    "rrss": "Inerevo",
    "lr": "Inerevo",
    "language revolution": "Inerevo",
    "pramar": "Pramar Drinks",
    "pramar drinks": "Pramar Drinks",
    "pd": "Pramar Drinks",
    "ghs": "GHS Villas",
    "ghs villas": "GHS Villas",
    "gv": "GHS Villas",
    "nova": "Nova Solutions",
    "nova solutions": "Nova Solutions",
    "ns": "Nova Solutions",
    "personal": "Personal",
    "pe": "Personal",
    "casa": "Personal",
    "gym": "Personal",
    "entreno": "Personal",
}

PROJECT_NAME_TO_CODE = {p["name"]: p["code"] for p in PROJECTS}


def normalize_project_name(project: str) -> str:
    key = (project or "Personal").strip().lower()
    return PROJECT_ALIASES.get(key, "Personal")


def normalize_priority(priority: str) -> str:
    p = (priority or "YELLOW").strip().upper()
    mapping = {
        "RED": "RED",
        "ROJO": "RED",
        "ROJA": "RED",
        "ALTA": "RED",
        "URGENTE": "RED",
        "YELLOW": "YELLOW",
        "AMARILLO": "YELLOW",
        "AMARILLA": "YELLOW",
        "MEDIA": "YELLOW",
        "GREEN": "GREEN",
        "VERDE": "GREEN",
        "BAJA": "GREEN",
        "PURPLE": "PURPLE",
        "MORADO": "PURPLE",
        "MORADA": "PURPLE",
    }
    return mapping.get(p, "YELLOW")


class OrganizerBridge:
    def _get_organizer(self) -> DailyOrganizer:
        org = DailyOrganizer()
        org.authenticate()
        return org

    def add_task(self, project: str, task_name: str, priority: str = "YELLOW") -> Dict:
        proj_name = normalize_project_name(project)
        prio = normalize_priority(priority)
        org = self._get_organizer()
        spreadsheet_id = org.get_or_create_spreadsheet()
        payload = {p["name"]: [] for p in PROJECTS}
        payload[proj_name].append((task_name.strip(), prio))
        append_tasks_to_board(org, spreadsheet_id, payload)
        return {
            "ok": True,
            "project": proj_name,
            "code": PROJECT_NAME_TO_CODE[proj_name],
            "task_name": task_name.strip(),
            "priority": prio,
        }

    def list_active_tasks(self, project: Optional[str] = None) -> Dict[str, List[Dict]]:
        org = self._get_organizer()
        spreadsheet_id = org.get_or_create_spreadsheet()
        active = org.get_active_tasks(spreadsheet_id)
        if project:
            proj_name = normalize_project_name(project)
            return {proj_name: [t for t in active.get(proj_name, []) if not t["is_completed"]]}
        return {
            p_name: [t for t in tasks if not t["is_completed"]]
            for p_name, tasks in active.items()
        }

    def schedule_event(
        self,
        title: str,
        date_str: str,
        start_time: str,
        duration_minutes: int = 30,
        project: str = "Personal",
        description: str = "",
    ) -> Dict:
        """Crea un evento en el calendario del proyecto indicado (date_str: YYYY-MM-DD, start_time: HH:MM)."""
        proj_name = normalize_project_name(project)
        proj_code = PROJECT_NAME_TO_CODE[proj_name]

        org = self._get_organizer()
        cal_ids = org.get_or_create_project_calendars()
        cal_id = cal_ids.get(proj_code, "primary")

        start_dt = datetime.strptime(f"{date_str} {start_time}", "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
        end_dt = start_dt + timedelta(minutes=int(duration_minutes or 30))

        summary = title.strip()
        if not summary.startswith(f"[{proj_code}]"):
            summary = f"[{proj_code}] {summary}"

        body = {
            "summary": summary,
            "description": description or f"Agendado desde Telegram ({proj_name})",
            "start": {"dateTime": start_dt.isoformat(), "timeZone": "Europe/Madrid"},
            "end": {"dateTime": end_dt.isoformat(), "timeZone": "Europe/Madrid"},
        }
        created = org.calendar_service.events().insert(calendarId=cal_id, body=body).execute()
        return {
            "ok": True,
            "event_id": created.get("id"),
            "summary": summary,
            "project": proj_name,
            "start": start_dt.strftime("%Y-%m-%d %H:%M"),
            "end": end_dt.strftime("%Y-%m-%d %H:%M"),
        }

    def list_schedule(self, date_str: Optional[str] = None) -> List[Dict]:
        """Lista los eventos del día indicado (YYYY-MM-DD, por defecto hoy) en TODOS los calendarios de la cuenta (incluyendo compartidos)."""
        org = self._get_organizer()
        if date_str:
            day = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=TZ)
        else:
            day = datetime.now(TZ)

        start_dt = day.replace(hour=0, minute=0, second=0, microsecond=0)
        end_dt = day.replace(hour=23, minute=59, second=59, microsecond=0)

        cals = org.calendar_service.calendarList().list().execute().get("items", [])
        events_out = []
        seen = set()

        for cal in cals:
            if cal.get("hidden"):
                continue
            cal_id = cal["id"]
            cal_name = cal.get("summary", "")
            try:
                items = (
                    org.calendar_service.events()
                    .list(
                        calendarId=cal_id,
                        timeMin=start_dt.isoformat(),
                        timeMax=end_dt.isoformat(),
                        singleEvents=True,
                        orderBy="startTime",
                    )
                    .execute()
                    .get("items", [])
                )
            except Exception:
                continue

            for ev in items:
                s_raw = ev.get("start", {}).get("dateTime") or ev.get("start", {}).get("date")
                e_raw = ev.get("end", {}).get("dateTime") or ev.get("end", {}).get("date")
                if not s_raw:
                    continue
                if "T" in s_raw:
                    s_dt = datetime.fromisoformat(s_raw).astimezone(TZ)
                    e_dt = datetime.fromisoformat(e_raw).astimezone(TZ) if e_raw else s_dt
                    start_label = s_dt.strftime("%H:%M")
                    end_label = e_dt.strftime("%H:%M")
                else:
                    s_dt = start_dt
                    start_label = "Todo el día"
                    end_label = ""

                summary = ev.get("summary", "(Sin título)")
                key = (start_label, end_label, summary)
                if key in seen:
                    continue
                seen.add(key)
                events_out.append(
                    (
                        s_dt,
                        {
                            "start": start_label,
                            "end": end_label,
                            "summary": summary,
                            "calendar": cal_name,
                        },
                    )
                )

        events_out.sort(key=lambda x: x[0])
        return [item for _, item in events_out]

    def run_morning_sync(self) -> str:
        org = self._get_organizer()
        org.sync_morning()
        return "Sincronización de tareas y calendario completada."

    def toggle_task_completed(self, project_code: str, row_index: int, completed: bool = True) -> Dict:
        """Marca o desmarca la casilla de una tarea en el Tablero Maestro (Google Sheets)."""
        org = self._get_organizer()
        spreadsheet_id = org.get_or_create_spreadsheet()
        proj = next((p for p in PROJECTS if p["code"] == project_code), None)
        if not proj:
            return {"ok": False, "error": f"Proyecto desconocido: {project_code}"}

        ss_meta = org.sheets_service.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
        tablero_id = next(
            s["properties"]["sheetId"]
            for s in ss_meta["sheets"]
            if s["properties"]["title"] == "Tablero Maestro"
        )
        col = proj["col_idx"]
        r0 = int(row_index) - 1  # 0-based row index
        requests = [
            {
                "updateCells": {
                    "rows": [{"values": [{"userEnteredValue": {"boolValue": bool(completed)}}]}],
                    "fields": "userEnteredValue",
                    "range": {
                        "sheetId": tablero_id,
                        "startRowIndex": r0,
                        "endRowIndex": r0 + 1,
                        "startColumnIndex": col,
                        "endColumnIndex": col + 1,
                    },
                }
            }
        ]
        org.sheets_service.spreadsheets().batchUpdate(
            spreadsheetId=spreadsheet_id, body={"requests": requests}
        ).execute()
        return {"ok": True, "project_code": project_code, "row_index": row_index, "completed": completed}
