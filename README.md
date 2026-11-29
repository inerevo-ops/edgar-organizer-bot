# Asistente Personal y de Proyectos en Telegram

Bot privado de Telegram conectado a tu sistema de organización diaria (`daily_organizer.py`), Google Calendar, memoria personal en SQLite, recordatorios y buscador de ofertas en tiempo real.

## Qué puede hacer
- **Texto y notas de voz**: háblale natural sobre tu día, rayadas, entrenos, recados de casa o proyectos.
- **Google Sheets y Google Calendar**: añade tareas al **Tablero Maestro** (`Personal`, `Inerevo`, `Pramar Drinks`, `GHS Villas`, `Nova Solutions`) y agenda eventos con hora exacta.
- **Recordatorios en Telegram**: avisos automáticos ("recuérdame sacar la lavadora en 1 hora").
- **Lista de compras y deseos**: gestiona compras del día a día, deseos y productos en seguimiento (`/compras`).
- **Buscador de ofertas**: busca precios y chollos actuales en España usando Google Search (`/ofertas`).

## Puesta en marcha (3 pasos)

1. **Crea tu bot en Telegram**:
   - Abre **`@BotFather`** en Telegram y envía `/newbot`.
   - Elige nombre y username, y copia el **token**.

2. **Configura tus claves**:
   ```bash
   cd "/Users/edgarespinosa/Library/Mobile Documents/com~apple~CloudDocs/Antigravity/telegram_assistant"
   cp .env.example .env
   ```
   Edita `.env` y pega tu `TELEGRAM_BOT_TOKEN` y tu `GEMINI_API_KEY` (desde [aistudio.google.com/apikey](https://aistudio.google.com/apikey)).

3. **Arranca el bot**:
   ```bash
   python3 bot.py
   ```
   Envía `/start` a tu bot en Telegram; te dirá tu `User ID` para ponerlo en `ALLOWED_TELEGRAM_USER_ID` y dejarlo 100 % privado.

## Regla de despliegue (Render + Git)
Siempre que se haga cualquier cambio en el bot, hay que subirlo a Git (`git commit` + `git push origin main`) para que **Render** (`edgar-organizer-bot`) redespliegue automáticamente la última versión, además de reiniciar el proceso local si está corriendo.
