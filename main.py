from nova.actions import RISKY_ACTIONS, execute_action
from nova.brain import NovaBrain
from nova.voice import listen, speak

WAKE_WORDS = ("hello nova", "hello nov", "halo nova", "hlo nova", "hey nova")
SLEEP_WORDS = ("nova stop", "stop listening")
EXIT_WORDS = ("nova exit", "nova quit", "exit nova")
CONFIRM_WORDS = ("yes", "yeah", "haan", "ha", "confirm", "kar do", "sure", "ok")

SPEAK_RESULT_ACTIONS = {
    "get_time_date",
    "take_screenshot",
    "save_note",
    "get_notes",
    "save_reminder",
    "get_reminders",
    "write_code",
}


def extract_wake_command(text: str) -> tuple[bool, str]:
    lowered = text.lower().strip()
    for wake in WAKE_WORDS:
        if wake in lowered:
            after_wake = lowered.split(wake, 1)[1].strip(" ,.!?")
            return True, after_wake
    return False, ""


def ask_confirmation(action: str, params: dict) -> bool:
    target = params.get("name", "this item") if action == "delete_file" else "your PC"
    speak(f"Warning: Are you sure you want to {action.replace('_', ' ')} {target}? Say yes to confirm.")
    answer = listen(prompt="Waiting for confirmation (yes/no)...")
    lowered = answer.lower().strip()
    return any(word in lowered for word in CONFIRM_WORDS)


def main() -> None:
    try:
        brain = NovaBrain()
    except ValueError as e:
        print(f"Setup Error: {e}")
        return

    is_awake = False
    speak("Nova is ready. Say Hello Nova to wake me up.")

    try:
        while True:
            if not is_awake:
                text = listen(prompt="Sleeping... (Say 'Hello Nova')", silent_errors=True)
                if not text:
                    continue

                woke, command = extract_wake_command(text)
                if not woke:
                    continue

                is_awake = True
                if not command:
                    speak("Yes, I am listening.")
                    continue
            else:
                command = listen(prompt="Listening...")
                if not command:
                    continue

            lowered = command.lower().strip()

            if any(word in lowered for word in EXIT_WORDS):
                speak("Goodbye! Shutting down Nova.")
                break

            if any(word in lowered for word in SLEEP_WORDS):
                is_awake = False
                speak("Okay, going to sleep. Say Hey Nova when you need me.")
                continue

            decision = brain.think(command)
            action = decision["action"]
            params = decision["params"]
            reply = decision["reply"]

            if action in ("chat", "clarify"):
                speak(reply)
            elif action == "unsupported":
                print("Tip: Add a function in nova/actions.py and register it in ALLOWED_ACTIONS.")
                speak(reply)
            elif action in RISKY_ACTIONS:
                if ask_confirmation(action, params):
                    result = execute_action(action, params)
                    speak(result)
                else:
                    speak("Okay, action cancelled.")
            else:
                if action not in SPEAK_RESULT_ACTIONS:
                    speak(reply)
                result = execute_action(action, params)
                print(f"Action Result: {result}")
                if action in SPEAK_RESULT_ACTIONS:
                    speak(result)

    except KeyboardInterrupt:
        print("\nNova: Stopped by user (Ctrl+C). Goodbye!")


if __name__ == "__main__":
    main()