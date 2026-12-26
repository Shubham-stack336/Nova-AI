"""Google Calendar OAuth2 client for Nova AI."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/calendar"]
CREDENTIALS_FILE = Path("credentials.json")
CALENDAR_TOKEN_FILE = Path("calendar_token.json")


def _get_calendar_service():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    if not CREDENTIALS_FILE.exists():
        raise FileNotFoundError(
            "credentials.json nahi mili. Google Calendar use karne ke liye Google Cloud Console se OAuth credentials.json project folder mein rakhein."
        )

    creds = None
    if CALENDAR_TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(CALENDAR_TOKEN_FILE), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_FILE), SCOPES)
            creds = flow.run_local_server(port=0)
        CALENDAR_TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")

    return build("calendar", "v3", credentials=creds)


def list_upcoming_events(max_results: int = 5) -> str:
    """Fetch upcoming events from the user's primary Google Calendar."""
    try:
        service = _get_calendar_service()
        now = datetime.now(timezone.utc).isoformat()
        events_result = (
            service.events()
            .list(
                calendarId="primary",
                timeMin=now,
                maxResults=max_results,
                singleEvents=True,
                orderBy="startTime",
            )
            .execute()
        )
        events = events_result.get("items", [])
        if not events:
            return "Aapke Google Calendar mein koi upcoming event nahi hai."
        lines = []
        for ev in events:
            start = ev["start"].get("dateTime", ev["start"].get("date", ""))
            lines.append(f"{ev.get('summary', '(No Title)')} ({start})")
        return "Upcoming calendar events: " + "; ".join(lines)
    except Exception as e:
        return f"Calendar check karne mein error aaya: {e}"


def create_calendar_event(
    summary: str = "",
    start_iso: str = "",
    duration_minutes: int = 30,
    description: str = "",
) -> str:
    """Create a Google Calendar event. start_iso should be ISO 8601 (e.g. 2026-12-26T15:00:00+05:30)."""
    title = (summary or "").strip()
    if not title:
        return "Event ka title batayein."
    try:
        if start_iso.strip():
            start_dt = datetime.fromisoformat(start_iso.strip())
            if start_dt.tzinfo is None:
                start_dt = start_dt.astimezone()
        else:
            start_dt = datetime.now().astimezone() + timedelta(hours=1)
        end_dt = start_dt + timedelta(minutes=max(5, int(duration_minutes or 30)))

        service = _get_calendar_service()
        event_body = {
            "summary": title,
            "description": description.strip(),
            "start": {"dateTime": start_dt.isoformat()},
            "end": {"dateTime": end_dt.isoformat()},
        }
        created = service.events().insert(calendarId="primary", body=event_body).execute()
        return f"Calendar event '{title}' schedule ho gaya hai ({created.get('start', {}).get('dateTime', '')})."
    except Exception as e:
        return f"Calendar event banane mein error aaya: {e}"
