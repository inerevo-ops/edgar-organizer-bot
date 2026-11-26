import os
import sys
import re
import json
import urllib.parse
import calendar
import zoneinfo
from datetime import datetime, timedelta, date as dt_date

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build

# ==============================================================================
# Configuration
# ==============================================================================

# File paths
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CLIENT_SECRETS_FILE = os.path.join(BASE_DIR, 'client_secret_inerevo.json')
TOKEN_FILE = os.path.join(BASE_DIR, 'token_inerevo.json')

# Scopes needed for Drive, Sheets, and Calendar
SCOPES = [
    'https://www.googleapis.com/auth/drive',
    'https://www.googleapis.com/auth/spreadsheets',
    'https://www.googleapis.com/auth/calendar'
]

# Timezone and Working Hours
TZ = zoneinfo.ZoneInfo("Europe/Madrid")
WORK_START_HOUR = 10
LUNCH_START_HOUR = 14
LUNCH_END_HOUR = 16
WORK_END_HOUR = 19

# Projects details
PROJECTS = [
    {"name": "Inerevo", "code": "LR", "col_idx": 0},             # Cols A-B (0 and 1)
    {"name": "Pramar Drinks", "code": "PD", "col_idx": 2},       # Cols C-D (2 and 3)
    {"name": "GHS Villas", "code": "GV", "col_idx": 4},          # Cols E-F (4 and 5)
    {"name": "Nova Solutions", "code": "NS", "col_idx": 6},      # Cols G-H (6 and 7)
    {"name": "Personal", "code": "PE", "col_idx": 8}             # Cols I-J (8 and 9)
]

# Google Palette Colors (RGB floats between 0 and 1)
COLORS = {
    "HEADER_DARK": {"red": 0.125, "green": 0.129, "blue": 0.141},  # #202124
    "HEADER_LIGHT": {"red": 0.945, "green": 0.953, "blue": 0.957}, # #F1F3F4
    "HEADER_PURPLE": {"red": 0.556, "green": 0.141, "blue": 0.666}, # #8E24AA (Morado backlog)
    "TEXT_WHITE": {"red": 1.0, "green": 1.0, "blue": 1.0},
    "TEXT_DARK": {"red": 0.125, "green": 0.129, "blue": 0.141},
    "TEXT_GRAY": {"red": 0.475, "green": 0.475, "blue": 0.475},
    "BORDER": {"red": 0.827, "green": 0.827, "blue": 0.827},        # #D3D3D3
    
    # Soft priority colors
    "RED": {"red": 0.988, "green": 0.910, "blue": 0.902},           # #FCE8E6 (Rojo)
    "YELLOW": {"red": 0.996, "green": 0.969, "blue": 0.878},        # #FEF7E0 (Amarillo)
    "GREEN": {"red": 0.902, "green": 0.957, "blue": 0.918},         # #E6F4EA (Verde)
    "PURPLE": {"red": 0.953, "green": 0.910, "blue": 0.992},        # #F3E8FD (Morado)
    "WHITE": {"red": 1.0, "green": 1.0, "blue": 1.0},
    
    # Calendar specials
    "TODAY_BG": {"red": 0.910, "green": 0.941, "blue": 0.996},      # #E8F0FE
    "WEEKEND_BG": {"red": 0.980, "green": 0.980, "blue": 0.980}     # #FAFAFA
}

PRIORITY_EMOJIS = {
    "RED": "🔴",
    "YELLOW": "🟡",
    "GREEN": "🟢",
    "PURPLE": "🟣"
}

# ==============================================================================
# Helper Functions for Formatting & Cell Creation
# ==============================================================================

def create_cell(value, bg_color=None, bold=False, text_color=None, font_size=10, align="LEFT", valign="TOP", wrap=False, is_bool=False):
    cell = {}
    if is_bool:
        cell["userEnteredValue"] = {"boolValue": bool(value)}
    elif isinstance(value, (int, float)):
        cell["userEnteredValue"] = {"numberValue": value}
    elif value is not None:
        cell["userEnteredValue"] = {"stringValue": str(value)}
    else:
        cell["userEnteredValue"] = {"stringValue": ""}

    cell_format = {}
    
    # Background color
    if bg_color:
        cell_format["backgroundColor"] = bg_color
        
    # Text format
    text_fmt = {"fontFamily": "Roboto", "fontSize": font_size}
    if bold:
        text_fmt["bold"] = True
    if text_color:
        text_fmt["foregroundColor"] = text_color
    cell_format["textFormat"] = text_fmt
    
    # Alignment
    cell_format["horizontalAlignment"] = align
    cell_format["verticalAlignment"] = valign
    
    # Wrapping
    if wrap:
        cell_format["wrapStrategy"] = "WRAP"
    else:
        cell_format["wrapStrategy"] = "CLIP"
        
    # Borders (thin light gray)
    border_side = {"style": "SOLID", "color": COLORS["BORDER"]}
    cell_format["borders"] = {
        "top": border_side,
        "bottom": border_side,
        "left": border_side,
        "right": border_side
    }
    
    cell["userEnteredFormat"] = cell_format
    return cell

def get_priority_from_color(color):
    if not color:
        return None
    r = color.get('red', 1.0)
    g = color.get('green', 1.0)
    b = color.get('blue', 1.0)
    
    # Distance helper
    targets = {
        "RED": (COLORS["RED"]["red"], COLORS["RED"]["green"], COLORS["RED"]["blue"]),
        "YELLOW": (COLORS["YELLOW"]["red"], COLORS["YELLOW"]["green"], COLORS["YELLOW"]["blue"]),
        "GREEN": (COLORS["GREEN"]["red"], COLORS["GREEN"]["green"], COLORS["GREEN"]["blue"]),
        "PURPLE": (COLORS["PURPLE"]["red"], COLORS["PURPLE"]["green"], COLORS["PURPLE"]["blue"]),
        "WHITE": (1.0, 1.0, 1.0)
    }
    
    min_dist = float('inf')
    matched_prio = None
    for prio, rgb in targets.items():
        dist = (r - rgb[0])**2 + (g - rgb[1])**2 + (b - rgb[2])**2
        if dist < min_dist:
            min_dist = dist
            matched_prio = prio
            
    if matched_prio == "WHITE" or min_dist > 0.05:
        return None
    return matched_prio

def parse_task_text(text):
    if not text:
        return None, None
    text = str(text).strip()
    
    patterns = [
        (r"(?i)^\[(rojo|r)\]\s*(.*)", "RED"),
        (r"(?i)^\((rojo|r)\)\s*(.*)", "RED"),
        (r"(?i)^\[(amarillo|a|y)\]\s*(.*)", "YELLOW"),
        (r"(?i)^\((amarillo|a|y)\)\s*(.*)", "YELLOW"),
        (r"(?i)^\[(verde|v|g)\]\s*(.*)", "GREEN"),
        (r"(?i)^\((verde|v|g)\)\s*(.*)", "GREEN"),
        (r"(?i)^\[(morado|m|p)\]\s*(.*)", "PURPLE"),
        (r"(?i)^\((morado|m|p)\)\s*(.*)", "PURPLE"),
    ]
    
    for pat, prio in patterns:
        m = re.match(pat, text)
        if m:
            return m.group(2).strip(), prio
            
    return text, None

# ==============================================================================
# DailyOrganizer Class
# ==============================================================================

class DailyOrganizer:
    def __init__(self):
        self.creds = None
        self.drive_service = None
        self.sheets_service = None
        self.calendar_service = None

    def authenticate(self, manual=False):
        """Authenticates with Google APIs using client secret and saves to token file."""
        if os.path.exists(TOKEN_FILE):
            try:
                self.creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
            except Exception as e:
                print(f"Error loading existing token file: {e}")
                self.creds = None

        if not self.creds or not self.creds.valid:
            if self.creds and self.creds.expired and self.creds.refresh_token:
                print("Refreshing expired credentials...")
                try:
                    self.creds.refresh(Request())
                    # Save refreshed token
                    with open(TOKEN_FILE, 'w') as f:
                        f.write(self.creds.to_json())
                    print("Refreshed credentials saved.")
                except Exception as e:
                    print(f"Failed to refresh credentials: {e}")
                    self.creds = None

            if not self.creds:
                print("No valid credentials found. Starting OAuth authorization flow...")
                if not os.path.exists(CLIENT_SECRETS_FILE):
                    print(f"Error: Client secrets file not found at '{CLIENT_SECRETS_FILE}'.")
                    sys.exit(1)

                flow = InstalledAppFlow.from_client_secrets_file(
                    CLIENT_SECRETS_FILE, 
                    scopes=SCOPES
                )
                
                # If manual or in a headless/terminal container, use redirect_uri method
                if manual or os.environ.get("HEADLESS_AUTH") == "true":
                    flow.redirect_uri = 'https://antigravity.google/oauth-callback'
                    auth_url, _ = flow.authorization_url(prompt='consent', access_type='offline')
                    print("\n" + "="*80)
                    print("Por favor, abre la siguiente URL en tu navegador web para autorizar la aplicación:")
                    print(auth_url)
                    print("="*80 + "\n")
                    print("Una vez autorizado, copia la URL completa del callback (empieza con https://antigravity.google/oauth-callback?code=...) y pégala aquí:")
                    redirect_url = input("URL de Redirección: ").strip()
                    
                    try:
                        parsed_url = urllib.parse.urlparse(redirect_url)
                        query_params = urllib.parse.parse_qs(parsed_url.query)
                        code = query_params.get('code', [None])[0]
                        if not code:
                            code = redirect_url
                    except Exception:
                        code = redirect_url
                        
                    flow.fetch_token(code=code)
                    self.creds = flow.credentials
                else:
                    # Run local server, which is easiest on user's local Mac
                    self.creds = flow.run_local_server(port=0)

                with open(TOKEN_FILE, 'w') as token:
                    token.write(self.creds.to_json())
                print(f"Credentials successfully saved to '{TOKEN_FILE}'!")

        self.drive_service = build('drive', 'v3', credentials=self.creds)
        self.sheets_service = build('sheets', 'v4', credentials=self.creds)
        self.calendar_service = build('calendar', 'v3', credentials=self.creds)

    def get_or_create_spreadsheet(self):
        """Finds or creates the organizational spreadsheet."""
        query = "name = 'Sistema de organización diaria' and mimeType = 'application/vnd.google-apps.spreadsheet' and trashed = false"
        results = self.drive_service.files().list(q=query, fields="files(id, name)").execute()
        files = results.get('files', [])
        
        if files:
            print(f"Spreadsheet found: {files[0]['name']} (ID: {files[0]['id']})")
            return files[0]['id']
        else:
            print("Creating new spreadsheet 'Sistema de organización diaria'...")
            body = {
                'name': 'Sistema de organización diaria',
                'mimeType': 'application/vnd.google-apps.spreadsheet'
            }
            file = self.drive_service.files().create(body=body, fields='id').execute()
            print(f"Spreadsheet created (ID: {file['id']})")
            return file['id']

    def setup_spreadsheet(self, spreadsheet_id):
        """Configures all sheets, headers, grids, and formatting rules."""
        # Get existing sheet names and IDs
        ss_metadata = self.sheets_service.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
        existing_sheets = {sheet['properties']['title']: sheet['properties']['sheetId'] for sheet in ss_metadata['sheets']}
        
        requests = []
        sheets_to_create = ["Tablero Maestro", "Calendario Mensual", "Backlog Morado"] + [f"{p['name']} - Historial" for p in PROJECTS]
        
        # 1. Create missing sheets
        for sheet_name in sheets_to_create:
            if sheet_name not in existing_sheets:
                requests.append({
                    "addSheet": {
                        "properties": {
                            "title": sheet_name,
                            "gridProperties": {"rowCount": 300, "columnCount": 10}
                        }
                    }
                })
        
        if requests:
            res = self.sheets_service.spreadsheets().batchUpdate(spreadsheetId=spreadsheet_id, body={"requests": requests}).execute()
            for reply in res.get('replies', []):
                if 'addSheet' in reply:
                    props = reply['addSheet']['properties']
                    existing_sheets[props['title']] = props['sheetId']
        
        # 2. Setup format for 'Tablero Maestro'
        tablero_id = existing_sheets["Tablero Maestro"]
        backlog_id = existing_sheets["Backlog Morado"]

        # Ensure sufficient columns exist on Tablero Maestro and Backlog Morado
        resize_reqs = [
            {
                "updateSheetProperties": {
                    "properties": {
                        "sheetId": tablero_id,
                        "gridProperties": {"columnCount": max(10, len(PROJECTS) * 2)}
                    },
                    "fields": "gridProperties.columnCount"
                }
            },
            {
                "updateSheetProperties": {
                    "properties": {
                        "sheetId": backlog_id,
                        "gridProperties": {"columnCount": max(5, len(PROJECTS))}
                    },
                    "fields": "gridProperties.columnCount"
                }
            }
        ]
        self.sheets_service.spreadsheets().batchUpdate(spreadsheetId=spreadsheet_id, body={"requests": resize_reqs}).execute()
        
        # Set column widths
        col_width_reqs = []
        for i in range(len(PROJECTS) * 2):
            width = 40 if i % 2 == 0 else 240 # Checkbox col = 40px, Task col = 240px
            col_width_reqs.append({
                "updateDimensionProperties": {
                    "range": {"sheetId": tablero_id, "dimension": "COLUMNS", "startIndex": i, "endIndex": i+1},
                    "properties": {"pixelSize": width},
                    "fields": "pixelSize"
                }
            })
            
        # Draw headers for Tablero Maestro
        headers_row1 = []
        headers_row2 = []
        merge_reqs = []
        
        for p in PROJECTS:
            col = p["col_idx"]
            merge_reqs.append({
                "mergeCells": {
                    "range": {"sheetId": tablero_id, "startRowIndex": 0, "endRowIndex": 1, "startColumnIndex": col, "endColumnIndex": col+2},
                    "mergeType": "MERGE_ALL"
                }
            })
            # Row 1 headers (Project Names)
            headers_row1.append(create_cell(p["name"], bg_color=COLORS["HEADER_DARK"], bold=True, text_color=COLORS["TEXT_WHITE"], font_size=11, align="CENTER", valign="MIDDLE"))
            headers_row1.append(create_cell("")) # empty cell for merged area
            
            # Row 2 headers (Checkbox + Task name)
            headers_row2.append(create_cell("✓", bg_color=COLORS["HEADER_LIGHT"], bold=True, text_color=COLORS["TEXT_DARK"], font_size=10, align="CENTER", valign="MIDDLE"))
            headers_row2.append(create_cell("Tareas Activas", bg_color=COLORS["HEADER_LIGHT"], bold=True, text_color=COLORS["TEXT_DARK"], font_size=10, align="LEFT", valign="MIDDLE"))
            
        rows_data = [
            {"values": headers_row1},
            {"values": headers_row2}
        ]
        
        # Setup checkboxes from Row 3 to 100
        checkbox_reqs = []
        for p in PROJECTS:
            col = p["col_idx"]
            checkbox_reqs.append({
                "repeatCell": {
                    "range": {"sheetId": tablero_id, "startRowIndex": 2, "endRowIndex": 100, "startColumnIndex": col, "endColumnIndex": col+1},
                    "cell": {
                        "dataValidation": {"condition": {"type": "BOOLEAN"}, "showCustomUi": True},
                        "userEnteredFormat": {
                            "horizontalAlignment": "CENTER",
                            "verticalAlignment": "MIDDLE",
                            "borders": {
                                "top": {"style": "SOLID", "color": COLORS["BORDER"]},
                                "bottom": {"style": "SOLID", "color": COLORS["BORDER"]},
                                "left": {"style": "SOLID", "color": COLORS["BORDER"]},
                                "right": {"style": "SOLID", "color": COLORS["BORDER"]}
                            }
                        }
                    },
                    "fields": "dataValidation,userEnteredFormat"
                }
            })

        # Save updates to Tablero Maestro
        setup_reqs = col_width_reqs + merge_reqs + checkbox_reqs
        setup_reqs.append({
            "updateCells": {
                "rows": rows_data,
                "fields": "userEnteredValue,userEnteredFormat",
                "range": {"sheetId": tablero_id, "startRowIndex": 0, "endRowIndex": 2, "startColumnIndex": 0, "endColumnIndex": len(PROJECTS) * 2}
            }
        })
        
        # 3. Setup format for 'Backlog Morado'
        backlog_id = existing_sheets["Backlog Morado"]
        backlog_headers = []
        backlog_col_widths = []
        
        for idx, p in enumerate(PROJECTS):
            backlog_headers.append(create_cell(p["name"], bg_color=COLORS["HEADER_PURPLE"], bold=True, text_color=COLORS["TEXT_WHITE"], font_size=10, align="CENTER", valign="MIDDLE"))
            backlog_col_widths.append({
                "updateDimensionProperties": {
                    "range": {"sheetId": backlog_id, "dimension": "COLUMNS", "startIndex": idx, "endIndex": idx+1},
                    "properties": {"pixelSize": 250}, "fields": "pixelSize"
                }
            })
            
        setup_reqs += backlog_col_widths
        setup_reqs.append({
            "updateCells": {
                "rows": [{"values": backlog_headers}],
                "fields": "userEnteredValue,userEnteredFormat",
                "range": {"sheetId": backlog_id, "startRowIndex": 0, "endRowIndex": 1, "startColumnIndex": 0, "endColumnIndex": len(PROJECTS)}
            }
        })
        
        # 4. Setup format for Historical sheets
        for p in PROJECTS:
            hist_id = existing_sheets[f"{p['name']} - Historial"]
            hist_headers = [
                create_cell("Tarea Completada", bg_color=COLORS["HEADER_DARK"], bold=True, text_color=COLORS["TEXT_WHITE"], font_size=10, align="LEFT"),
                create_cell("Fecha Completado", bg_color=COLORS["HEADER_DARK"], bold=True, text_color=COLORS["TEXT_WHITE"], font_size=10, align="CENTER")
            ]
            setup_reqs.append({
                "updateCells": {
                    "rows": [{"values": hist_headers}],
                    "fields": "userEnteredValue,userEnteredFormat",
                    "range": {"sheetId": hist_id, "startRowIndex": 0, "endRowIndex": 1, "startColumnIndex": 0, "endColumnIndex": 2}
                }
            })
            # Set col widths for historical sheets
            setup_reqs.append({
                "updateDimensionProperties": {
                    "range": {"sheetId": hist_id, "dimension": "COLUMNS", "startIndex": 0, "endIndex": 1},
                    "properties": {"pixelSize": 300}, "fields": "pixelSize"
                }
            })
            setup_reqs.append({
                "updateDimensionProperties": {
                    "range": {"sheetId": hist_id, "dimension": "COLUMNS", "startIndex": 1, "endIndex": 2},
                    "properties": {"pixelSize": 120}, "fields": "pixelSize"
                }
            })

        self.sheets_service.spreadsheets().batchUpdate(spreadsheetId=spreadsheet_id, body={"requests": setup_reqs}).execute()
        print("Setup spreadsheet layouts completed successfully!")

    def get_active_tasks(self, spreadsheet_id):
        """Reads all active tasks from Tablero Maestro along with their priority and completion status."""
        res = self.sheets_service.spreadsheets().get(
            spreadsheetId=spreadsheet_id,
            ranges=["'Tablero Maestro'!A3:J100"],
            includeGridData=True
        ).execute()
        
        sheet_data = res['sheets'][0]['data'][0]
        rows = sheet_data.get('rowData', [])
        
        active_tasks = {p["name"]: [] for p in PROJECTS}
        
        for row_idx, row in enumerate(rows):
            values = row.get('values', [])
            for p in PROJECTS:
                col = p["col_idx"]
                if col < len(values) and col+1 < len(values):
                    cb_cell = values[col]
                    task_cell = values[col+1]
                    
                    is_completed = cb_cell.get('effectiveValue', {}).get('boolValue', False)
                    task_text = task_cell.get('effectiveValue', {}).get('stringValue', '').strip()
                    if not task_text:
                        continue
                        
                    strikethrough = task_cell.get('effectiveFormat', {}).get('textFormat', {}).get('strikethrough', False)
                    if strikethrough:
                        is_completed = True
                        
                    bg_color = task_cell.get('effectiveFormat', {}).get('backgroundColor', {})
                    priority = get_priority_from_color(bg_color)
                    
                    cleaned_text, parsed_prio = parse_task_text(task_text)
                    if parsed_prio:
                        priority = parsed_prio
                        task_text = cleaned_text
                    
                    if task_text.lower().startswith("[x]"):
                        is_completed = True
                        task_text = task_text[3:].strip()
                        
                    active_tasks[p["name"]].append({
                        "task_name": task_text,
                        "priority": priority or "GREEN",
                        "is_completed": is_completed,
                        "row_index": row_idx + 3,
                        "project": p["name"],
                        "project_code": p["code"]
                    })
                    
        return active_tasks

    def get_or_create_project_calendars(self):
        """Finds or creates secondary calendars for each project/entrepreneurship."""
        if hasattr(self, 'project_calendar_ids') and self.project_calendar_ids:
            return self.project_calendar_ids
            
        self.project_calendar_ids = {}
        
        # 1. List existing calendars in user's account
        calendars_result = self.calendar_service.calendarList().list().execute()
        calendar_list = calendars_result.get('items', [])
        
        # Maps project code to their desired calendar names
        calendar_names = {
            "LR": "Inerevo (LR)",
            "PD": "Pramar Drinks (PD)",
            "GV": "GHS Villas (GV)",
            "NS": "Nova Solutions (NS)",
            "PE": "Personal (PE)"
        }
        
        for code, name in calendar_names.items():
            # Check if this calendar exists
            existing_cal = next((cal for cal in calendar_list if cal.get('summary') == name), None)
            if existing_cal:
                self.project_calendar_ids[code] = existing_cal['id']
                print(f"Calendar found: '{name}' (ID: {existing_cal['id']})")
            else:
                # Create it
                print(f"Creating secondary calendar: '{name}'...")
                body = {'summary': name}
                created_cal = self.calendar_service.calendars().insert(body=body).execute()
                self.project_calendar_ids[code] = created_cal['id']
                print(f"Created calendar: '{name}' (ID: {created_cal['id']})")
                
        return self.project_calendar_ids

    def get_calendar_busy_times(self, start_dt, end_dt):
        """Lists busy ranges across primary and all project calendars in Madrid timezone."""
        cal_ids = self.get_or_create_project_calendars()
        all_cals = ["primary"] + list(cal_ids.values())
        
        busy_ranges = []
        
        for cal_id in all_cals:
            try:
                events_result = self.calendar_service.events().list(
                    calendarId=cal_id,
                    timeMin=start_dt.isoformat(),
                    timeMax=end_dt.isoformat(),
                    singleEvents=True,
                    orderBy='startTime'
                ).execute()
                
                events = events_result.get('items', [])
                for event in events:
                    if event.get('transparency') == 'transparent':
                        continue
                        
                    start = event['start'].get('dateTime') or event['start'].get('date')
                    end = event['end'].get('dateTime') or event['end'].get('date')
                    
                    if 'date' in event['start']:
                        s_dt = datetime.strptime(start, "%Y-%m-%d").replace(tzinfo=TZ)
                        e_dt = datetime.strptime(end, "%Y-%m-%d").replace(tzinfo=TZ)
                    else:
                        s_dt = datetime.fromisoformat(start).astimezone(TZ)
                        e_dt = datetime.fromisoformat(end).astimezone(TZ)
                        
                    busy_ranges.append((s_dt, e_dt, event.get('summary', 'Ocupado')))
            except Exception as e:
                print(f"Error getting busy times for calendar {cal_id}: {e}")
                
        return busy_ranges

    def get_existing_scheduled_tasks(self, start_dt, end_dt):
        """Lists events in all project calendars that represent tasks already scheduled by this script."""
        cal_ids = self.get_or_create_project_calendars()
        
        scheduled_tasks = {}
        pattern = r"^\[(LR|PD|GV|NS|PE)\]\s*(.*)"
        
        # Query both primary (for legacy cleanup) and the 4 project calendars
        all_calendars = [("primary", "primary")] + list(cal_ids.items())
        
        for proj_code, cal_id in all_calendars:
            try:
                events_result = self.calendar_service.events().list(
                    calendarId=cal_id,
                    timeMin=start_dt.isoformat(),
                    timeMax=end_dt.isoformat(),
                    singleEvents=True,
                    orderBy='startTime'
                ).execute()
                
                events = events_result.get('items', [])
                for event in events:
                    summary = event.get('summary', '')
                    m = re.match(pattern, summary)
                    if m:
                        event_proj_code = m.group(1)
                        task_name = m.group(2).strip()
                        
                        start = event['start'].get('dateTime')
                        end = event['end'].get('dateTime')
                        if start and end:
                            start_time = datetime.fromisoformat(start).astimezone(TZ)
                            end_time = datetime.fromisoformat(end).astimezone(TZ)
                            key = (event_proj_code, task_name.lower())
                            scheduled_tasks[key] = {
                                "date": start_time.date(),
                                "datetime": start_time,
                                "end_datetime": end_time,
                                "event_id": event['id'],
                                "calendar_id": cal_id,
                                "summary": summary
                            }
            except Exception as e:
                print(f"Error listing events for calendar {proj_code} ({cal_id}): {e}")
                
        return scheduled_tasks

    def find_free_slots(self, start_dt, days_ahead=7):
        """Generates 30-minute slots matching work hours (10-14, 16-19) and filters out calendar busy blocks."""
        end_dt = start_dt + timedelta(days=days_ahead)
        busy_times = self.get_calendar_busy_times(start_dt, end_dt)
        
        free_slots = []
        
        for d in range(days_ahead + 1):
            day = start_dt.date() + timedelta(days=d)
            
            # Skip weekends
            if day.weekday() >= 5:
                continue
                
            # Slots structure: 10:00 to 14:00 and 16:00 to 19:00, 30 minutes slots
            hours = list(range(WORK_START_HOUR, LUNCH_START_HOUR)) + list(range(LUNCH_END_HOUR, WORK_END_HOUR))
            
            for h in hours:
                for mins in [0, 30]:
                    slot_start = datetime.combine(day, datetime.min.time().replace(hour=h, minute=mins)).replace(tzinfo=TZ)
                    slot_end = slot_start + timedelta(minutes=30)
                    
                    if slot_start < start_dt:
                        continue
                        
                    is_busy = False
                    for b_start, b_end, summary in busy_times:
                        if slot_start < b_end and slot_end > b_start:
                            is_busy = True
                            break
                            
                    if not is_busy:
                        free_slots.append(slot_start)
                        
        return free_slots

    def schedule_task_in_calendar(self, project_code, task_name, start_time, color_id=None):
        """Creates a calendar event for a scheduled task (30 minutes duration) with optional color ID."""
        cal_ids = self.get_or_create_project_calendars()
        cal_id = cal_ids.get(project_code, "primary")
        
        end_time = start_time + timedelta(minutes=30)
        summary = f"[{project_code}] {task_name}"
        
        event_body = {
            'summary': summary,
            'description': 'Organizado automáticamente por Antigravity.',
            'start': {
                'dateTime': start_time.isoformat(),
                'timeZone': 'Europe/Madrid',
            },
            'end': {
                'dateTime': end_time.isoformat(),
                'timeZone': 'Europe/Madrid',
            }
        }
        if color_id:
            event_body['colorId'] = str(color_id)
            
        event = self.calendar_service.events().insert(calendarId=cal_id, body=event_body).execute()
        print(f"Scheduled Calendar Event: '{summary}' in calendar {project_code} ({cal_id}) on {start_time.strftime('%Y-%m-%d %H:%M')} (ID: {event['id']})")
        return event['id']

    def get_backlog_morado_tasks(self, spreadsheet_id):
        """Reads all purple tasks currently saved on the Backlog Morado sheet."""
        res = self.sheets_service.spreadsheets().get(
            spreadsheetId=spreadsheet_id,
            ranges=["'Backlog Morado'!A2:E100"],
            includeGridData=True
        ).execute()
        
        sheet_data = res['sheets'][0]['data'][0]
        rows = sheet_data.get('rowData', [])
        
        backlog_tasks = {p["name"]: [] for p in PROJECTS}
        
        for row_idx, row in enumerate(rows):
            values = row.get('values', [])
            for proj_idx, p in enumerate(PROJECTS):
                if proj_idx < len(values):
                    task_cell = values[proj_idx]
                    task_text = task_cell.get('effectiveValue', {}).get('stringValue', '').strip()
                    if task_text:
                        backlog_tasks[p["name"]].append({
                            "task_name": task_text,
                            "priority": "PURPLE",
                            "is_completed": False,
                            "project": p["name"],
                            "project_code": p["code"]
                        })
        return backlog_tasks

    def reformat_backlog_morado(self, spreadsheet_id, backlog_tasks_by_proj):
        """Cleans and writes all purple tasks to the Backlog Morado sheet."""
        ss_metadata = self.sheets_service.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
        backlog_id = next(sheet['properties']['sheetId'] for sheet in ss_metadata['sheets'] if sheet['properties']['title'] == "Backlog Morado")
        
        requests = []
        rows_data = []
        
        # Determine max rows to write
        max_rows = max([len(backlog_tasks_by_proj[p["name"]]) for p in PROJECTS] + [0])
        
        # 1. Clear rows 1 to 100
        requests.append({
            "updateCells": {
                "range": {"sheetId": backlog_id, "startRowIndex": 1, "endRowIndex": 100, "startColumnIndex": 0, "endColumnIndex": len(PROJECTS)},
                "fields": "userEnteredValue,userEnteredFormat"
            }
        })
        
        # 2. Write cells row by row
        for r_idx in range(max_rows):
            row_cells = []
            for p in PROJECTS:
                tasks_list = backlog_tasks_by_proj[p["name"]]
                if r_idx < len(tasks_list):
                    t = tasks_list[r_idx]
                    row_cells.append(create_cell(t["task_name"], bg_color=COLORS["PURPLE"], bold=False, font_size=10, align="LEFT", valign="MIDDLE", wrap=True))
                else:
                    row_cells.append(create_cell(""))
            rows_data.append({"values": row_cells})
            
        if rows_data:
            requests.append({
                "updateCells": {
                    "rows": rows_data,
                    "fields": "userEnteredValue,userEnteredFormat",
                    "range": {"sheetId": backlog_id, "startRowIndex": 1, "endRowIndex": 1 + max_rows, "startColumnIndex": 0, "endColumnIndex": len(PROJECTS)}
                }
            })
            
        self.sheets_service.spreadsheets().batchUpdate(spreadsheetId=spreadsheet_id, body={"requests": requests}).execute()
        print("Backlog Morado updated successfully.")

    def update_monthly_calendar_sheet(self, spreadsheet_id, year, start_month, scheduled_tasks):
        """Draws beautiful monthly calendar grids stacked vertically for all months from start_month to December 2026."""
        ss_metadata = self.sheets_service.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
        cal_sheet_id = next(sheet['properties']['sheetId'] for sheet in ss_metadata['sheets'] if sheet['properties']['title'] == "Calendario Mensual")
        
        requests = []
        rows_data = []
        current_row = 0
        today = datetime.now(TZ).date()
        
        # 1. Clear existing content and styling in rows 0-600
        requests.append({
            "updateCells": {
                "range": {"sheetId": cal_sheet_id, "startRowIndex": 0, "endRowIndex": 600, "startColumnIndex": 0, "endColumnIndex": 7},
                "fields": "userEnteredValue,userEnteredFormat"
            }
        })
        
        # Set column widths to 130px
        for c in range(7):
            requests.append({
                "updateDimensionProperties": {
                    "range": {"sheetId": cal_sheet_id, "dimension": "COLUMNS", "startIndex": c, "endIndex": c+1},
                    "properties": {"pixelSize": 130}, "fields": "pixelSize"
                }
            })
            
        # 2. Render each month vertically
        for month in range(start_month, 13):
            cal = calendar.Calendar(firstweekday=0)
            month_weeks = cal.monthdayscalendar(year, month)
            
            # Header title
            month_name_es = ["ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO", "JUNIO", "JULIO", "AGOSTO", "SEPTIEMBRE", "OCTUBRE", "NOVIEMBRE", "DICIEMBRE"][month - 1]
            title_text = f"{month_name_es} {year}"
            
            # Month Name Header Row
            row1 = [create_cell(title_text, bg_color=COLORS["TODAY_BG"], bold=True, text_color=COLORS["TEXT_DARK"], font_size=14, align="CENTER", valign="MIDDLE")]
            for _ in range(6): row1.append(create_cell(""))
            rows_data.append({"values": row1})
            
            # Merge month header cell
            requests.append({
                "mergeCells": {
                    "range": {"sheetId": cal_sheet_id, "startRowIndex": current_row, "endRowIndex": current_row+1, "startColumnIndex": 0, "endColumnIndex": 7},
                    "mergeType": "MERGE_ALL"
                }
            })
            # Header Row Height
            requests.append({
                "updateDimensionProperties": {
                    "range": {"sheetId": cal_sheet_id, "dimension": "ROWS", "startIndex": current_row, "endIndex": current_row+1},
                    "properties": {"pixelSize": 45}, "fields": "pixelSize"
                }
            })
            
            # Weekday Headers Row
            day_names = ["LUNES", "MARTES", "MIÉRCOLES", "JUEVES", "VIERNES", "SÁBADO", "DOMINGO"]
            row2 = [create_cell(day, bg_color=COLORS["HEADER_LIGHT"], bold=True, text_color=COLORS["TEXT_DARK"], font_size=10, align="CENTER", valign="MIDDLE") for day in day_names]
            rows_data.append({"values": row2})
            # Day names Row Height
            requests.append({
                "updateDimensionProperties": {
                    "range": {"sheetId": cal_sheet_id, "dimension": "ROWS", "startIndex": current_row+1, "endIndex": current_row+2},
                    "properties": {"pixelSize": 25}, "fields": "pixelSize"
                }
            })
            
            # Week Grid Rows
            for w_idx, week in enumerate(month_weeks):
                date_row = []
                task_row = []
                
                date_row_idx = current_row + 2 + 2*w_idx
                task_row_idx = current_row + 3 + 2*w_idx
                
                # Height settings for week date row (20px) and task row (80px)
                requests.append({
                    "updateDimensionProperties": {
                        "range": {"sheetId": cal_sheet_id, "dimension": "ROWS", "startIndex": date_row_idx, "endIndex": date_row_idx+1},
                        "properties": {"pixelSize": 20}, "fields": "pixelSize"
                    }
                })
                requests.append({
                    "updateDimensionProperties": {
                        "range": {"sheetId": cal_sheet_id, "dimension": "ROWS", "startIndex": task_row_idx, "endIndex": task_row_idx+1},
                        "properties": {"pixelSize": 80}, "fields": "pixelSize"
                    }
                })
                
                for d_idx, day_num in enumerate(week):
                    is_weekend = d_idx >= 5
                    cell_bg = COLORS["WEEKEND_BG"] if is_weekend else COLORS["WHITE"]
                    
                    is_today = False
                    if day_num > 0:
                        cell_date = dt_date(year, month, day_num)
                        if cell_date == today:
                            is_today = True
                            cell_bg = COLORS["TODAY_BG"]
                            
                    # Date number cell
                    if day_num > 0:
                        date_row.append(create_cell(day_num, bg_color=cell_bg, bold=is_today, text_color=COLORS["TEXT_DARK"] if is_today else COLORS["TEXT_GRAY"], font_size=9, align="CENTER", valign="MIDDLE"))
                    else:
                        date_row.append(create_cell("", bg_color=COLORS["WEEKEND_BG"]))
                        
                    # Tasks list cell — background = highest priority color of the day
                    day_tasks_str = ""
                    task_cell_bg = cell_bg  # default: white / weekend / today
                    if day_num > 0:
                        cell_date = dt_date(year, month, day_num)
                        day_tasks = []
                        day_prios = []
                        for (p_code, t_name), info in scheduled_tasks.items():
                            if info["date"] == cell_date:
                                prio = info.get("priority", "GREEN")
                                emoji = PRIORITY_EMOJIS.get(prio, "🟢")
                                day_tasks.append(f"{emoji} [{p_code}] {t_name}")
                                day_prios.append(prio)
                        day_tasks_str = "\n".join(day_tasks)

                        # Use the dominant (highest) priority color as cell background
                        if day_prios:
                            priority_rank = {"RED": 0, "YELLOW": 1, "GREEN": 2, "PURPLE": 3}
                            dominant = min(day_prios, key=lambda p: priority_rank.get(p, 99))
                            if not is_weekend and not is_today:
                                task_cell_bg = COLORS.get(dominant, cell_bg)

                    task_row.append(create_cell(day_tasks_str, bg_color=task_cell_bg, bold=False, text_color=COLORS["TEXT_DARK"], font_size=9, align="LEFT", valign="TOP", wrap=True))
                    
                rows_data.append({"values": date_row})
                rows_data.append({"values": task_row})
                
            current_row += 2 + len(month_weeks) * 2
            
            # Spacer row between months
            if month < 12:
                empty_row = [create_cell("", bg_color=COLORS["WHITE"]) for _ in range(7)]
                rows_data.append({"values": empty_row})
                
                requests.append({
                    "updateDimensionProperties": {
                        "range": {"sheetId": cal_sheet_id, "dimension": "ROWS", "startIndex": current_row, "endIndex": current_row+1},
                        "properties": {"pixelSize": 20}, "fields": "pixelSize"
                    }
                })
                current_row += 1

        # Submit all formatting and writing
        requests.append({
            "updateCells": {
                "rows": rows_data,
                "fields": "userEnteredValue,userEnteredFormat",
                "range": {"sheetId": cal_sheet_id, "startRowIndex": 0, "endRowIndex": current_row, "startColumnIndex": 0, "endColumnIndex": 7}
            }
        })
        
        self.sheets_service.spreadsheets().batchUpdate(spreadsheetId=spreadsheet_id, body={"requests": requests}).execute()
        print("Calendario Mensual (multiple months) updated successfully.")

    def sync_morning(self):
        """Performs morning synchronization: schedules tasks into Calendar and updates the Sheets calendar."""
        spreadsheet_id = self.get_or_create_spreadsheet()
        self.setup_spreadsheet(spreadsheet_id)
        
        # Read active tasks from Tablero Maestro
        active_tasks_by_proj = self.get_active_tasks(spreadsheet_id)
        
        # Read existing Backlog Morado tasks
        backlog_morado = self.get_backlog_morado_tasks(spreadsheet_id)
        
        # Route purple tasks from Tablero Maestro to Backlog Morado
        routing_updated = False
        tablero_pending_tasks = []
        
        for proj, tasks in active_tasks_by_proj.items():
            for t in tasks:
                if t["priority"] == "PURPLE":
                    # Check if already in Backlog Morado
                    existing_names = {bt["task_name"].lower() for bt in backlog_morado[proj]}
                    if t["task_name"].lower() not in existing_names:
                        backlog_morado[proj].append(t)
                        routing_updated = True
                        print(f"Routing purple task '{t['task_name']}' from Tablero Maestro to Backlog Morado.")
                else:
                    if not t["is_completed"]:
                        tablero_pending_tasks.append(t)
                        
        if routing_updated:
            # Save updated Backlog Morado
            self.reformat_backlog_morado(spreadsheet_id, backlog_morado)
            
        # Re-filter active tasks to exclude purple tasks in the Tablero Maestro list
        clean_active_tasks = {p["name"]: [] for p in PROJECTS}
        for proj, tasks in active_tasks_by_proj.items():
            for t in tasks:
                if t["priority"] != "PURPLE":
                    clean_active_tasks[proj].append(t)
        active_tasks_by_proj = clean_active_tasks
        
        now = datetime.now(TZ)
        
        # Start scheduling from right now (to allow today's slots)
        start_scheduling_from = now
        print(f"Scheduling starts from today: {start_scheduling_from.strftime('%Y-%m-%d %H:%M')}")
            
        # Query calendar schedules from yesterday until the end of the current year (December 31st)
        end_of_year = datetime(now.year, 12, 31, 23, 59, 59, tzinfo=TZ)
        scheduled_tasks = self.get_existing_scheduled_tasks(now - timedelta(days=1), end_of_year)
        
        # Identify unscheduled tasks in Tablero Maestro, or tasks from previous days that need rescheduling
        unscheduled_tasks = []
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        
        for t in tablero_pending_tasks:
            key = (t["project_code"], t["task_name"].lower())
            if key in scheduled_tasks:
                event_datetime = scheduled_tasks[key]["datetime"]
                # If the task was scheduled for a previous day and is still pending, move it (reschedule)
                if event_datetime < today_start:
                    print(f"Task '{t['task_name']}' is from a previous day and not completed. Rescheduling.")
                    cal_id = scheduled_tasks[key]["calendar_id"]
                    event_id = scheduled_tasks[key]["event_id"]
                    try:
                        self.calendar_service.events().delete(calendarId=cal_id, eventId=event_id).execute()
                    except Exception as e:
                        print(f"Error deleting old event for '{t['task_name']}': {e}")
                    
                    # Remove from scheduled so it doesn't stay in the old slot
                    del scheduled_tasks[key]
                    unscheduled_tasks.append(t)
                else:
                    scheduled_tasks[key]["priority"] = t["priority"]
            else:
                unscheduled_tasks.append(t)
                
        # Sort unscheduled tasks by priority (Rojo -> Amarillo -> Verde)
        priority_order = {"RED": 0, "YELLOW": 1, "GREEN": 2}
        unscheduled_tasks.sort(key=lambda x: priority_order.get(x["priority"], 99))
        
        # Find free slots starting from start_scheduling_from
        free_slots = self.find_free_slots(start_scheduling_from, days_ahead=8)
        
        scheduled_count = 0
        for t in unscheduled_tasks:
            # Project constraint filter:
            # - GV (GHS Villas) is restricted strictly to 11:00 - 14:00 (Madrid time)
            # - Other projects can be scheduled in any slot (10:00 - 14:00, 16:00 - 19:00)
            project_slots = []
            for slot in free_slots:
                if t["project_code"] == "GV":
                    if 11 <= slot.hour < 14:
                        project_slots.append(slot)
                else:
                    project_slots.append(slot)
            
            # Set search ranges for slots based on priority
            start_search = start_scheduling_from
            end_search = start_scheduling_from + timedelta(days=8)
            
            if t["priority"] == "RED":
                end_search = start_scheduling_from + timedelta(days=2) # tomorrow or day after
            elif t["priority"] == "YELLOW":
                end_search = start_scheduling_from + timedelta(days=3) # 1 to 3 days from tomorrow
            elif t["priority"] == "GREEN":
                start_search = start_scheduling_from + timedelta(days=5) # strictly 5 to 7 days from tomorrow
                end_search = start_scheduling_from + timedelta(days=7)
                
            # Filter project slots by search range
            eligible_slots = [slot for slot in project_slots if start_search <= slot <= end_search]
            
            allocated_slot = None
            if eligible_slots:
                allocated_slot = eligible_slots[0]
                free_slots.remove(allocated_slot)
            else:
                # Fallback to the next available free slot for this project in the window
                fallback_slots = [slot for slot in project_slots if slot >= start_search]
                if fallback_slots:
                    allocated_slot = fallback_slots[0]
                    free_slots.remove(allocated_slot)
                    print(f"Strict slot range full for '{t['task_name']}' ({t['priority']}). Used fallback slot: {allocated_slot.strftime('%Y-%m-%d %H:%M')}")
                    
            if allocated_slot:
                # Color by task priority (matches spreadsheet cell color)
                priority_colors = {
                    "RED":    "11",  # Tomato (red)
                    "YELLOW": "5",   # Banana (yellow)
                    "GREEN":  "2",   # Sage (green)
                    "PURPLE": "3",   # Grape (purple)
                }
                color_id = priority_colors.get(t["priority"])
                
                event_id = self.schedule_task_in_calendar(t["project_code"], t["task_name"], allocated_slot, color_id=color_id)
                key = (t["project_code"], t["task_name"].lower())
                scheduled_tasks[key] = {
                    "date": allocated_slot.date(),
                    "datetime": allocated_slot,
                    "event_id": event_id,
                    "priority": t["priority"]
                }
                scheduled_count += 1
            else:
                print(f"Warning: No free slot found in window for task '{t['task_name']}' ({t['priority']})")
                
        print(f"Morning routine: Scheduled {scheduled_count} new tasks in Google Calendar.")
        
        # Write clean, sorted lists back to Tablero Maestro (excluding purple tasks)
        self.reformat_tablero_maestro(spreadsheet_id, active_tasks_by_proj)
        
        # Update monthly calendar grids in spreadsheet
        self.update_monthly_calendar_sheet(spreadsheet_id, now.year, now.month, scheduled_tasks)

    def reformat_tablero_maestro(self, spreadsheet_id, active_tasks_by_proj):
        """Cleans priority prefixes from task text and applies the corresponding cell background colors."""
        ss_metadata = self.sheets_service.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
        tablero_id = next(sheet['properties']['sheetId'] for sheet in ss_metadata['sheets'] if sheet['properties']['title'] == "Tablero Maestro")
        
        requests = []
        for p in PROJECTS:
            col = p["col_idx"]
            tasks = active_tasks_by_proj[p["name"]]
            
            # Sort active tasks by priority order: RED, YELLOW, GREEN
            priority_order = {"RED": 0, "YELLOW": 1, "GREEN": 2, "PURPLE": 3}
            tasks.sort(key=lambda x: priority_order.get(x["priority"], 99))
            
            for i in range(98):
                row_idx = i + 2
                
                if i < len(tasks):
                    t = tasks[i]
                    prio = t["priority"]
                    bg = COLORS.get(prio, COLORS["WHITE"])
                    
                    requests.append({
                        "updateCells": {
                            "rows": [{"values": [create_cell(t["is_completed"], is_bool=True, align="CENTER", valign="MIDDLE")]}],
                            "fields": "userEnteredValue,userEnteredFormat",
                            "range": {"sheetId": tablero_id, "startRowIndex": row_idx, "endRowIndex": row_idx+1, "startColumnIndex": col, "endColumnIndex": col+1}
                        }
                    })
                    
                    task_cell = create_cell(t["task_name"], bg_color=bg, bold=False, font_size=10, align="LEFT", valign="MIDDLE")
                    if t["is_completed"]:
                        task_cell["userEnteredFormat"]["textFormat"]["strikethrough"] = True
                        task_cell["userEnteredFormat"]["textFormat"]["foregroundColor"] = COLORS["TEXT_GRAY"]
                        
                    requests.append({
                        "updateCells": {
                            "rows": [{"values": [task_cell]}],
                            "fields": "userEnteredValue,userEnteredFormat",
                            "range": {"sheetId": tablero_id, "startRowIndex": row_idx, "endRowIndex": row_idx+1, "startColumnIndex": col+1, "endColumnIndex": col+2}
                        }
                    })
                else:
                    requests.append({
                        "updateCells": {
                            "rows": [{"values": [create_cell(False, is_bool=True, align="CENTER", valign="MIDDLE")]}],
                            "fields": "userEnteredValue,userEnteredFormat",
                            "range": {"sheetId": tablero_id, "startRowIndex": row_idx, "endRowIndex": row_idx+1, "startColumnIndex": col, "endColumnIndex": col+1}
                        }
                    })
                    requests.append({
                        "updateCells": {
                            "rows": [{"values": [create_cell("")]}],
                            "fields": "userEnteredValue,userEnteredFormat",
                            "range": {"sheetId": tablero_id, "startRowIndex": row_idx, "endRowIndex": row_idx+1, "startColumnIndex": col+1, "endColumnIndex": col+2}
                        }
                    })
                    
        if requests:
            self.sheets_service.spreadsheets().batchUpdate(spreadsheetId=spreadsheet_id, body={"requests": requests}).execute()

    def sync_evening(self):
        """Performs evening synchronization: archives completed tasks, cleans the board, and shifts tasks up."""
        spreadsheet_id = self.get_or_create_spreadsheet()
        
        active_tasks_by_proj = self.get_active_tasks(spreadsheet_id)
        
        today_str = datetime.now(TZ).strftime("%Y-%m-%d")
        
        requests = []
        ss_metadata = self.sheets_service.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
        
        moved_count = 0
        updated_tasks_by_proj = {p["name"]: [] for p in PROJECTS}
        
        for p in PROJECTS:
            proj_name = p["name"]
            hist_sheet_name = f"{proj_name} - Historial"
            hist_sheet_id = next(sheet['properties']['sheetId'] for sheet in ss_metadata['sheets'] if sheet['properties']['title'] == hist_sheet_name)
            
            tasks = active_tasks_by_proj[proj_name]
            completed_tasks = []
            uncompleted_tasks = []
            
            for t in tasks:
                if t["is_completed"]:
                    completed_tasks.append(t)
                else:
                    # Filter out purple tasks during shifting, as they should be in Backlog Morado already
                    if t["priority"] != "PURPLE":
                        uncompleted_tasks.append(t)
                    
            if completed_tasks:
                historical_rows = []
                for ct in completed_tasks:
                    row_cells = [
                        create_cell(ct["task_name"]),
                        create_cell(today_str, align="CENTER")
                    ]
                    historical_rows.append({"values": row_cells})
                    
                requests.append({
                    "appendCells": {
                        "sheetId": hist_sheet_id,
                        "rows": historical_rows,
                        "fields": "userEnteredValue,userEnteredFormat"
                    }
                })
                moved_count += len(completed_tasks)
                
                now = datetime.now(TZ)
                end_of_year = datetime(now.year, 12, 31, 23, 59, 59, tzinfo=TZ)
                existing_cal_tasks = self.get_existing_scheduled_tasks(now - timedelta(days=2), end_of_year)
                for ct in completed_tasks:
                    key = (ct["project_code"], ct["task_name"].lower())
                    if key in existing_cal_tasks:
                            # The user requested that events are never deleted from Google Calendar once scheduled,
                            # even when they are marked as completed. They remain as a historical record.
                            print(f"Task '{ct['task_name']}' archived. Calendar event left untouched per user request.")
            
            updated_tasks_by_proj[proj_name] = uncompleted_tasks

        print(f"Evening routine: Moved {moved_count} completed tasks to historical logs.")
        
        if requests:
            self.sheets_service.spreadsheets().batchUpdate(spreadsheetId=spreadsheet_id, body={"requests": requests}).execute()
        
        self.reformat_tablero_maestro(spreadsheet_id, updated_tasks_by_proj)
        
        now = datetime.now(TZ)
        end_of_year = datetime(now.year, 12, 31, 23, 59, 59, tzinfo=TZ)
        scheduled_tasks = self.get_existing_scheduled_tasks(now - timedelta(days=1), end_of_year)
        
        for proj, tasks in updated_tasks_by_proj.items():
            for t in tasks:
                key = (t["project_code"], t["task_name"].lower())
                if key in scheduled_tasks:
                    scheduled_tasks[key]["priority"] = t["priority"]
                    
        self.update_monthly_calendar_sheet(spreadsheet_id, now.year, now.month, scheduled_tasks)
        print("Evening routine complete.")

# ==============================================================================
# CLI Entry Point
# ==============================================================================

def main():
    if len(sys.argv) < 2:
        print("Usage: python3 daily_organizer.py [auth|setup|morning|evening] [--manual]")
        print("  auth: Authenticate with Google APIs")
        print("  setup: Setup spreadsheet structure")
        print("  morning: Run morning sync (schedule tasks in Calendar)")
        print("  evening: Run evening sync (archive completed tasks)")
        sys.exit(1)
        
    action = sys.argv[1]
    manual_auth = "--manual" in sys.argv
    
    organizer = DailyOrganizer()
    
    if action == "auth":
        organizer.authenticate(manual=manual_auth)
    elif action in ["setup", "morning", "evening"]:
        organizer.authenticate(manual=manual_auth)
        if action == "setup":
            spreadsheet_id = organizer.get_or_create_spreadsheet()
            organizer.setup_spreadsheet(spreadsheet_id)
        elif action == "morning":
            organizer.sync_morning()
        elif action == "evening":
            organizer.sync_evening()
    else:
        print(f"Unknown action: {action}")
        sys.exit(1)

if __name__ == '__main__':
    main()
