# Nova AI (Jarvis) — Multi-User Voice & Desktop Assistant

Nova AI works both **locally on your laptop** and **via a shared cloud web link** (Vercel + Render) with a **secure Local Companion Agent** so every user's actions run only on their own device.

## Architecture
- **Web UI (`frontend/index.html`)**: Hosted on Vercel or served locally by `server.py`. Supports multi-user Sign In / Create Account, Pair Laptop modal, Memory & Observability dashboard, Action Confirmation modal, Stop button, and continuous hands-free voice mode.
- **Cloud API (`cloud_server.py`)**: FastAPI backend for Render with per-user auth (`nova/auth.py`), isolated per-user DB memory (`nova/memory.py`), `edge-tts` Neerja voice synthesis, risky-action confirmation gating, action logs, and encrypted `/ws/companion` relay.
- **Local Companion Agent (`companion_agent.py`)**: Lightweight agent installed on any user's Windows/macOS/Linux laptop via `install_companion.bat` or `install_companion.sh`. No API keys or personal data are stored in the installer.
- **Brain & Plugins (`nova/brain.py`, `nova/plugins.py`, `nova/actions.py`)**: Uses Groq native tool calling (`tools=[...]`) with JSON-mode fallback, offline basic command fallback, hybrid BM25+cosine memory search, and modular tool registration.

## Setup Steps

### 1. Cloud Deployment (Vercel + Render)
1. **Render (Backend)**: Deploy `Dockerfile` (runs `cloud_server.py`). Set environment variables:
   - `GROQ_API_KEY`
   - `DATABASE_URL` (Neon Postgres URL)
   - `NOVA_AUTH_SECRET` (random secret string for signing user session tokens)
2. **Vercel (Frontend)**: Deploy the repo (`vercel.json` rewrites `/` to `/frontend/index.html`).

### 2. Local Desktop Mode (Full Voice + Wake Word)
1. Run `setup.bat` on Windows (creates `venv`, installs `requirements.txt`, creates `.env` and `contacts.json`).
2. Run `start_nova.bat` (or `install_autostart.bat` for background startup).

### 3. Second-Laptop Setup (via Shared Vercel Link)
1. Open the shared Vercel URL in Chrome/Edge and click **Create Account**.
2. Click **Pair Laptop** to generate a 6-character pairing code.
3. On the second laptop, run `install_companion.bat` (Windows) or `install_companion.sh` (macOS/Linux) and enter the 6-character code.
4. Once connected, the header badge turns **Laptop: Online**, and OS commands (`open chrome`, `find file`, `analyze screen`, `run workflow study_mode`) execute only on that user's own laptop.

## Second-Laptop Test Checklist
- [ ] User B creates a new account on the Vercel URL and sees empty notes/facts/chat (no data leaked from User A).
- [ ] User B pairs their laptop with a 6-character code; `Laptop: Online` appears.
- [ ] User B asks *"open notepad"* -> opens on User B's laptop, not User A's.
- [ ] User B asks *"find file resume"* -> searches User B's Desktop/Documents/Downloads.
- [ ] User B asks *"delete file test.txt"* -> Confirmation modal appears; clicking **Cancel** aborts, **Approve** executes.
- [ ] Voice reply plays original `en-IN-NeerjaExpressiveNeural` audio in English/Hinglish (never Arabic).
- [ ] Clicking **Stop** immediately halts speech and browser microphone.

## Running Automated Tests
```bash
.\venv\Scripts\python.exe tests/test_nova.py
.\venv\Scripts\python.exe -m nova.evals
```

## Suggestions for Next Level
- Add a standalone PyInstaller `.exe` / `.dmg` release for `companion_agent.py` so non-technical users don't need Python installed.
- Add OAuth2 ("Sign in with Google") so each user can connect their own Gmail & Google Calendar directly from the web UI.
- Add encrypted file upload in the UI for large PDF summarization.
