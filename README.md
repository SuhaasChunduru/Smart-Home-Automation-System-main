# NexusHome — Voice-Controlled Home Automation Dashboard

A real-time web dashboard for controlling **simulated** smart-home devices, by
click or by voice. Flask + Socket.IO on the server, vanilla JS on the client.
Every change is broadcast to all connected browsers, so two open tabs stay in
sync — and every change is persisted, so the house survives a restart.

[![CI](https://github.com/SuhaasChunduru/Smart-Home-Automation-System-main/actions/workflows/ci.yml/badge.svg)](https://github.com/SuhaasChunduru/Smart-Home-Automation-System-main/actions/workflows/ci.yml)

**69 tests · 93% coverage** on the Python modules.

> **This is a simulation.** There is no hardware, no hub and no cloud
> integration — the devices are database rows. See
> [Limitations](#limitations) before assuming otherwise.

![Dashboard](docs/screenshot.png)

![Activity feed](docs/activity.png)

## What it does

- **13 simulated devices across 3 rooms** — living room, bedroom, kitchen
  (lights, lamps, TV, fans, AC, refrigerator, microwave)
- **Click control** — a toggle per device, plus a temperature slider per room
- **Voice control** — the browser transcribes speech with the Web Speech API and
  sends the text to the server, which parses it and applies the change
- **Real-time sync** — Socket.IO broadcast; a change made in one tab, by voice,
  or by another client appears immediately everywhere else
- **Persistence** — devices and activity are stored via SQLAlchemy (SQLite
  locally, Postgres in production) and reloaded on boot
- **Authentication** — session login with pbkdf2-hashed passwords; anonymous
  socket handshakes are refused outright
- **Activity feed** — the last 50 changes, tagged `manual`, `voice` or `system`,
  with the account that caused each one

## Architecture

```
Browser                            Server
┌──────────────────────┐          ┌───────────────────────────────┐
│ room-control.js      │          │ app.py                        │
│  • DOM events        │ ───────▶ │  • Socket.IO + REST + auth    │
│  • renders state     │ ◀─────── │                               │
│                      │          │        ┌──────────┴────────┐  │
│ voice-control.js     │ ───────▶ │        ▼                   ▼  │
│  • Web Speech API    │          │ voice_assistant.py    store.py│
│  • sends transcript  │ ◀─────── │  • DEVICE_REGISTRY   • state  │
└──────────────────────┘          │  • process_command() • activity│
                                  │    (pure)            • models  │
                                  └───────────────────────────────┘
                                                  │
                                            SQLite / Postgres
```

| File | Responsibility |
|---|---|
| `app.py` | Transport and auth only — routes, socket handlers, broadcast |
| `voice_assistant.py` | Device catalogue and parsing. Pure: no I/O, no Flask |
| `store.py` | Every state mutation, backed by the database |
| `models.py` | SQLAlchemy models: `User`, `Device`, `Activity` |
| `wsgi.py` | Production entry point for gunicorn |

Two deliberate choices:

**The server is the single source of truth.** The browser never mutates device
state locally — it emits an intent and re-renders when the server broadcasts
back. That is why a second browser, a REST call and a voice command can never
disagree.

**Parsing produces intents, not side effects.** `process_command()` returns a
list like `[{'action': 'set_device', 'room': 'kitchen', ...}]` and `store.py`
applies them. The parser has no database and no Flask import, so the 30 parser
tests run in milliseconds.

## Setup

Requires Python 3.8+.

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Open <http://127.0.0.1:8080> and sign in with `demo` / `demo1234`.

| Variable | Default | Purpose |
|---|---|---|
| `SECRET_KEY` | dev fallback | Session signing. **Required** when `FLASK_ENV=production` |
| `DATABASE_URL` | `sqlite:///nexushome.db` | `postgres://` URLs are rewritten automatically |
| `DEMO_USERNAME` / `DEMO_PASSWORD` | `demo` / `demo1234` | Account seeded on first boot |
| `DEMO_MODE` | `1` | Shows the demo credentials on the login page; set `0` to hide |
| `PORT` | `8080` | Listen port |
| `FLASK_DEBUG` | `1` | Set `0` to disable the reloader |

See [.env.example](.env.example).

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

69 tests across four files: the parser (pure logic, including a check that every
device in the catalogue is reachable by voice), persistence (state written by one
app instance is readable by another), authentication (anonymous access, wrong
passwords, hashing) and the Socket.IO contract (payload keys, broadcast to a
second client, malformed payloads).

```bash
pytest --cov=app --cov=store --cov=models --cov=voice_assistant --cov-report=term-missing
```

## Deployment

The app needs a **long-lived process** — Socket.IO holds WebSocket connections
open, so serverless hosts will not work. Production runs under gunicorn with the
gevent-websocket worker:

```bash
gunicorn --worker-class geventwebsocket.gunicorn.workers.GeventWebSocketWorker \
  --workers 1 --bind 0.0.0.0:$PORT wsgi:app
```

**One worker only.** Device state is read from the database, but Socket.IO
session and connection registries live in-process; a second worker would only
broadcast to the clients it happens to hold. Scaling out requires a Redis message
queue (`SocketIO(message_queue='redis://...')`).

### Render

[render.yaml](render.yaml) declares the web service and a Postgres database.
In the Render dashboard: **New → Blueprint**, point it at this repo, and set
`DEMO_PASSWORD` when prompted (`SECRET_KEY` is generated for you).
`/healthz` is the health check endpoint.

Free-tier caveats worth knowing: the service sleeps after ~15 minutes of
inactivity, so the first request after a nap takes a few seconds, and Render's
free Postgres instances expire — the app falls back to SQLite if `DATABASE_URL`
is unset, but SQLite on a free instance is ephemeral and resets on redeploy.

### Docker

```bash
docker build -t nexushome .
docker run -p 8080:8080 -e SECRET_KEY=something-random nexushome
```

## Voice commands

Click **Voice Command → Start Listening** and speak. Recognition uses
`webkitSpeechRecognition`, so it **only works in Chrome or Edge over
`localhost`/HTTPS** — Firefox and Safari report that voice is unsupported. The
rest of the dashboard works everywhere.

| Command | Effect |
|---|---|
| "turn on the main light" | Toggles the device in the current room |
| "turn off the lights in the kitchen" | A named room overrides the current one |
| "turn on the exhaust fan" | Resolves to the fan that exists in that room |
| "set temperature to 24" | Sets the room's AC (clamped to 16–30 °C) |
| "switch to the bedroom" | Changes the visible room |
| "list devices" / "list rooms" | Reports what is available |

Parsing is keyword and regex matching over a device-alias table — not a language
model. Unrecognised input returns "I couldn't find that device" rather than
guessing.

## HTTP API

| Method | Path | Auth | Returns |
|---|---|---|---|
| `GET` | `/` | required | The dashboard |
| `GET`/`POST` | `/login` | — | Sign in |
| `POST` | `/logout` | required | Sign out |
| `GET` | `/api/devices` | required | Full device state, keyed by room |
| `GET` | `/api/activity` | required | The 20 most recent activity entries |
| `GET` | `/healthz` | — | Liveness probe |

## Socket.IO events

Client → server (all ignored unless the session is authenticated):

| Event | Payload |
|---|---|
| `device_control` | `{room, device_id, state}` |
| `temperature_control` | `{room, device_id, temperature}` |
| `voice_command` | `{command, room}` |
| `room_change` | `{room}` |

Server → client:

| Event | Payload |
|---|---|
| `device_states` | `{room: {device_id: {value, type, temperature?}}}` (on connect) |
| `device_registry` | The full device catalogue (on connect) |
| `device_update` | `{room, device, value, type: 'toggle', ...}` |
| `temperature_update` | `{room, device, temperature, type: 'temperature'}` |
| `activity_log` | `{message, source, actor, timestamp}` |
| `voice_response` | `{response, command}` |
| `room_changed` | `{room}` |
| `error_message` | `{message}` |

## Adding a device

Two places, and they must match:

1. Add an entry to `DEVICE_REGISTRY` in `voice_assistant.py`.
2. Add a `.device-card` in `templates/index.html` with matching `data-room` and
   `data-device-id` attributes.

Restart the server: `store.seed_devices()` inserts new catalogue entries on boot
without disturbing existing state. Optionally add a spoken alias to
`DEVICE_ALIASES` — `test_every_registry_device_is_reachable_by_voice` fails if a
device cannot be named out loud.

## Limitations

Stated plainly, because they are the difference between a demo and a product:

- **No real devices.** No MQTT, Zigbee, Z-Wave or GPIO — the devices are rows in
  a table. This is the next thing worth building.
- **Single process.** One gunicorn worker; horizontal scaling needs Redis.
- **Single home, single user account.** No registration, no roles, no per-user
  device permissions. Rooms added through the UI are client-side only and are
  lost on refresh.
- **Voice is Chrome/Edge only** (`webkitSpeechRecognition`), and the transcript
  round-trips through Google's speech service by way of the browser.
- **The demo account is public.** Anyone with the URL can control the demo
  house. Set `DEMO_MODE=0` and change `DEMO_PASSWORD` for anything else.
- **No rate limiting** on the login form.

## Roadmap

1. Replace the simulated fleet with MQTT device simulators publishing telemetry,
   so the server subscribes to real device state instead of owning it.
2. Energy-usage charts from the activity history, plus automation rules
   ("no motion for 30 minutes → lights off").
3. Benchmark an LLM intent parser against the current keyword parser on a fixed
   command set and publish the accuracy delta.
4. Redis message queue so the app can run more than one worker.

## License

MIT.
