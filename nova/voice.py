import asyncio
import os
import time
import edge_tts
import pygame
import pyttsx3
import speech_recognition as sr

VOICE = "en-IN-NeerjaExpressiveNeural"
TEMP_AUDIO = "nova_reply.mp3"

_recognizer = sr.Recognizer()
_recognizer.dynamic_energy_threshold = True
_recognizer.pause_threshold = 0.55
_recognizer.non_speaking_duration = 0.35
_is_calibrated = False


async def _generate_speech(text: str, output_file: str) -> None:
    """Convert text to an MP3 file using edge-tts."""
    communicate = edge_tts.Communicate(text, VOICE)
    await communicate.save(output_file)


def _speak_offline(text: str) -> None:
    """Fallback offline voice using Windows SAPI5."""
    engine = pyttsx3.init()
    engine.setProperty("rate", 170)
    engine.say(text)
    engine.runAndWait()


def speak(text: str) -> None:
    """Print Nova's reply and play it out loud."""
    print(f"Nova: {text}")

    for attempt in range(3):
        try:
            asyncio.run(_generate_speech(text, TEMP_AUDIO))
            pygame.mixer.init()
            try:
                pygame.mixer.music.load(TEMP_AUDIO)
                pygame.mixer.music.play()
                while pygame.mixer.music.get_busy():
                    time.sleep(0.1)
            finally:
                pygame.mixer.music.unload()
                pygame.mixer.quit()
                if os.path.exists(TEMP_AUDIO):
                    os.remove(TEMP_AUDIO)
            return
        except Exception as e:
            if attempt < 2:
                time.sleep(0.5)
            else:
                print(f"(edge-tts failed: {e}. Switching to offline voice...)")
                _speak_offline(text)


def listen(prompt: str = "Listening...", silent_errors: bool = False) -> str:
    """Listen to the microphone and return recognized text."""
    global _is_calibrated
    with sr.Microphone() as source:
        if prompt:
            print(f"\n{prompt}")
        # Room noise sirf pehli baar measure karo taaki har turn par delay na ho
        if not _is_calibrated:
            _recognizer.adjust_for_ambient_noise(source, duration=0.8)
            _is_calibrated = True
        try:
            audio = _recognizer.listen(source, timeout=5, phrase_time_limit=10)
        except sr.WaitTimeoutError:
            return ""

    try:
        text = _recognizer.recognize_google(audio, language="en-IN")
        print(f"You: {text}")
        return text
    except sr.UnknownValueError:
        if not silent_errors:
            print("Nova: (Could not understand audio)")
        return ""
    except sr.RequestError as e:
        print(f"Nova: Speech service error: {e}")
        return ""