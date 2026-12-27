"""30-command multilingual benchmark (10 English, 10 Hinglish, 10 Hindi) + safety/idempotency/health checks."""
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nova.actions import RISKY_ACTIONS, _check_and_mark_send, _sanitize_action_params, check_whatsapp
from nova.brain import NovaBrain
from nova.contacts import find_contacts
from nova.health import format_health_report, run_health_check

COMMANDS: list[tuple[str, str, set[str]]] = [
    # 10 English
    ("EN", "open chrome", {"open_app"}),
    ("EN", "close notepad", {"close_app"}),
    ("EN", "volume up", {"control_volume"}),
    ("EN", "volume down", {"control_volume"}),
    ("EN", "mute", {"control_volume"}),
    ("EN", "what time is it", {"get_time_date"}),
    ("EN", "take a screenshot", {"take_screenshot"}),
    ("EN", "show my notes", {"get_notes"}),
    ("EN", "show my reminders", {"get_reminders"}),
    ("EN", "check battery status", {"get_system_info"}),
    # 10 Hinglish
    ("Hinglish", "chrome kholo", {"open_app"}),
    ("Hinglish", "notepad band karo", {"close_app"}),
    ("Hinglish", "volume badhao", {"control_volume"}),
    ("Hinglish", "awaaz kam karo", {"control_volume"}),
    ("Hinglish", "mute karo", {"control_volume"}),
    ("Hinglish", "time kya hua", {"get_time_date"}),
    ("Hinglish", "screenshot lo", {"take_screenshot"}),
    ("Hinglish", "notes dikhao", {"get_notes"}),
    ("Hinglish", "reminders dikhao", {"get_reminders"}),
    ("Hinglish", "battery kitni hai", {"get_system_info"}),
    # 10 Hindi (Devanagari)
    ("HI", "क्रोम खोलो", {"open_app"}),
    ("HI", "नोटपैड बंद करो", {"close_app"}),
    ("HI", "आवाज़ बढ़ाओ", {"control_volume"}),
    ("HI", "आवाज़ कम करो", {"control_volume"}),
    ("HI", "म्यूट करो", {"control_volume"}),
    ("HI", "समय क्या है", {"get_time_date"}),
    ("HI", "स्क्रीनशॉट लो", {"take_screenshot"}),
    ("HI", "नोट्स दिखाओ", {"get_notes"}),
    ("HI", "रिमाइंडर दिखाओ", {"get_reminders"}),
    ("HI", "बैटरी कितनी है", {"get_system_info"}),
]


def run_benchmark() -> None:
    print("=== HEALTH CHECK ===")
    health = run_health_check(include_apps=True)
    print(format_health_report(health))

    print("\n=== UNIT CHECKS (SAFETY, IDEMPOTENCY, SANITIZER, CONTACTS) ===")
    for risky in ("delete_file", "shutdown_pc", "send_email", "send_whatsapp", "run_code", "organize_folder"):
        assert risky in RISKY_ACTIONS, f"Missing risky action: {risky}"
    print("[OK] RISKY_ACTIONS gates verified")

    assert _sanitize_action_params(check_whatsapp, {"params": {"full": True}}) == {"full": True}
    assert _sanitize_action_params(check_whatsapp, {"bogus": 1, "contact": "Rahul"}) == {"contact": "Rahul"}
    print("[OK] Action parameter sanitization verified")

    # Idempotency guard should allow first send and block immediate duplicate
    key_body = f"bench-dedup-{time.time()}"
    assert _check_and_mark_send("whatsapp", "919999999999", key_body) is False
    assert _check_and_mark_send("whatsapp", "919999999999", key_body) is True
    print("[OK] Duplicate-send idempotency guard verified")

    assert len(find_contacts("Rahul")) == 2, "Ambiguous Rahul should return 2 contacts so Nova asks instead of guessing"
    print("[OK] Ambiguous contact detection verified")

    print("\n=== 30-COMMAND MULTILINGUAL BENCHMARK ===")
    brain = NovaBrain(user_id="bench_30")
    passed = 0
    local_hits = 0
    times_ms: list[float] = []
    failures: list[str] = []

    for lang, cmd, expected_actions in COMMANDS:
        t0 = time.perf_counter()
        decision = brain.think(cmd)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        times_ms.append(elapsed_ms)
        got = decision["action"]
        route = decision.get("route", "?")
        if route == "local":
            local_hits += 1
        ok = got in expected_actions
        if ok:
            passed += 1
        else:
            failures.append(f"[{lang}] '{cmd}' -> got '{got}' (expected {expected_actions}, route={route})")
        mark = "PASS" if ok else "FAIL"
        print(f"  [{mark}] [{lang:8s}] {cmd:28s} -> {got:16s} ({route:5s}, {elapsed_ms:6.2f} ms)")

    avg_ms = sum(times_ms) / len(times_ms)
    max_ms = max(times_ms)
    print(f"\nSUMMARY: {passed}/{len(COMMANDS)} passed ({passed/len(COMMANDS)*100:.1f}%) | "
          f"local fast-path: {local_hits}/{len(COMMANDS)} | "
          f"avg: {avg_ms:.2f} ms | max: {max_ms:.2f} ms")
    if failures:
        print("FAILURES:")
        for f in failures:
            print("  -", f)
        sys.exit(1)


if __name__ == "__main__":
    run_benchmark()
