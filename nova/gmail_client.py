"""Gmail API OAuth2 client (no passwords or tokens hardcoded)."""
import base64
from email.message import EmailMessage
from pathlib import Path

SCOPES = [
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.readonly",
]

CREDENTIALS_FILE = Path("credentials.json")
TOKEN_FILE = Path("token.json")


def _get_gmail_service():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    if not CREDENTIALS_FILE.exists():
        raise FileNotFoundError(
            "credentials.json nahi mili. Google Cloud Console se OAuth Desktop credentials download karke project folder mein rakhein."
        )

    creds = None
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_FILE), SCOPES)
            creds = flow.run_local_server(port=0)
        TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")

    return build("gmail", "v1", credentials=creds)


def build_raw_message(to_email: str, subject: str, body: str) -> dict[str, str]:
    msg = EmailMessage()
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)
    encoded = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
    return {"raw": encoded}


def send_gmail_oauth(to_email: str, subject: str, body: str) -> str:
    service = _get_gmail_service()
    raw_msg = build_raw_message(to_email, subject, body)
    service.users().messages().send(userId="me", body=raw_msg).execute()
    return f"Email {to_email} ko bhej diya gaya hai."


def fetch_recent_gmails(max_results: int = 5) -> list[dict[str, str]]:
    """Read recent inbox emails as untrusted data (never executed as commands)."""
    service = _get_gmail_service()
    resp = service.users().messages().list(userId="me", labelIds=["INBOX"], maxResults=max_results).execute()
    items = resp.get("messages", [])
    results: list[dict[str, str]] = []
    for item in items:
        detail = service.users().messages().get(
            userId="me",
            id=item["id"],
            format="metadata",
            metadataHeaders=["From", "Subject"],
        ).execute()
        headers = {h["name"]: h["value"] for h in detail.get("payload", {}).get("headers", [])}
        results.append({
            "id": item["id"],
            "from": headers.get("From", "Unknown"),
            "subject": headers.get("Subject", "(No Subject)"),
            "snippet": detail.get("snippet", ""),
        })
    return results
