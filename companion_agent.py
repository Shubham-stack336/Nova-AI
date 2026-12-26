"""Local Companion Agent for Nova AI.

Runs on any user's laptop (Windows/macOS/Linux), pairs securely with the user's
cloud account via a one-time pairing code, and executes OS actions locally
over an encrypted WebSocket (wss://) without storing API keys in the installer.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import platform
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request

import websockets

from nova.actions import execute_action

CONFIG_DIR = Path.home() / ".nova_companion"
CONFIG_FILE = CONFIG_DIR / "config.json"
DEFAULT_CLOUD_URL = "https://nova-ai-9hz3.onrender.com"
COMPANION_VERSION = "1.1.0"
VERSION_URL = "https://raw.githubusercontent.com/Shubham-stack336/Nova-AI/main/VERSION"


def check_for_updates() -> None:
    """Non-blocking version check against GitHub main branch."""
    try:
        req = urllib.request.Request(VERSION_URL, headers={"User-Agent": "NovaCompanion/1.1"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            latest = resp.read().decode("utf-8", errors="ignore").strip()
        if latest and latest != COMPANION_VERSION:
            print(f"[Update available] Local v{COMPANION_VERSION} -> Latest v{latest}. Run 'git pull' to update.")
    except Exception:
        pass


def load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def save_config(cfg: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def pair_device(cloud_url: str, code: str) -> dict:
    url = cloud_url.rstrip("/") + "/api/pair/claim"
    payload = {
        "code": code.strip().upper(),
        "device_name": socket.gethostname() or "My Laptop",
        "os_name": f"{platform.system()} {platform.release()}",
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"Pairing failed ({e.code}): {detail}") from e

    cfg = {
        "cloud_url": cloud_url.rstrip("/"),
        "device_id": data["device_id"],
        "device_token": data["device_token"],
        "device_name": data.get("device_name", "My Laptop"),
    }
    save_config(cfg)
    print(f"Paired successfully as '{cfg['device_name']}' ({cfg['device_id']}).")
    return cfg


async def run_loop(cfg: dict) -> None:
    cloud_url = cfg["cloud_url"].rstrip("/")
    ws_base = cloud_url.replace("https://", "wss://").replace("http://", "ws://")
    qs = urllib.parse.urlencode(
        {"device_id": cfg["device_id"], "device_token": cfg["device_token"]}
    )
    ws_url = f"{ws_base}/ws/companion?{qs}"

    while True:
        try:
            print(f"Connecting to {cloud_url} ...")
            async with websockets.connect(ws_url, ping_interval=20, ping_timeout=20) as ws:
                print(f"Connected! Nova can now run actions on '{cfg.get('device_name', 'this laptop')}'.")
                async for raw in ws:
                    msg = json.loads(raw)
                    mtype = msg.get("type")
                    if mtype == "exec":
                        req_id = msg.get("request_id", "")
                        action = msg.get("action", "")
                        params = msg.get("params") or {}
                        result = await asyncio.to_thread(execute_action, action, params)
                        await ws.send(
                            json.dumps(
                                {"type": "result", "request_id": req_id, "result": str(result)}
                            )
                        )
        except websockets.exceptions.InvalidStatusCode as e:
            if getattr(e, "status_code", None) in (403, 4001):
                print("Device token rejected. Please re-pair with: python companion_agent.py --pair <CODE>")
                return
            print(f"Connection error: {e}. Retrying in 5s...")
            await asyncio.sleep(5)
        except Exception as e:
            print(f"Disconnected ({e}). Reconnecting in 5s...")
            await asyncio.sleep(5)


def main() -> None:
    parser = argparse.ArgumentParser(description="Nova AI Local Companion Agent")
    parser.add_argument("--cloud-url", default=os.getenv("NOVA_CLOUD_URL", DEFAULT_CLOUD_URL))
    parser.add_argument("--pair", default="", help="6-character pairing code from Nova web UI")
    args = parser.parse_args()
    check_for_updates()

    cfg = load_config()
    if args.pair:
        cfg = pair_device(args.cloud_url, args.pair)
    elif not cfg.get("device_id") or not cfg.get("device_token"):
        print("=== Nova AI Companion Pairing ===")
        print("1. Open the Nova web link and sign in.")
        print("2. Click 'Pair My Laptop' to get a 6-character code.")
        code = input("Enter pairing code: ").strip()
        if not code:
            print("No pairing code entered. Exiting.")
            sys.exit(1)
        cfg = pair_device(args.cloud_url, code)

    try:
        asyncio.run(run_loop(cfg))
    except KeyboardInterrupt:
        print("\nNova Companion stopped.")


if __name__ == "__main__":
    main()
