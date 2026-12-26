import asyncio
from io import BytesIO
import os
import threading
import time
from dotenv import load_dotenv
from nova.logger import nova_log

try:
    import edge_tts
except Exception:
    edge_tts = None

from groq import Groq

try:
    import pygame
except Exception:
    pygame = None

try:
    import pyttsx3
except Exception:
    pyttsx3 = None

try:
    import speech_recognition as sr
except Exception:
    sr = None

load_dotenv()

VOICE = "en-IN-NeerjaExpressiveNeural"
TEMP_AUDIO = "nova_reply.mp3"

_HALLUCINATIONS = {
    "i'm not sure",
    "i'm not sure.",
    "thank you",
    "thank you.",
    "thanks for watching",
    "thanks for watching.",
    "you",
    "bye.",
    ".",
}

if sr is not None:
    _recognizer = sr.Recognizer()
    _recognizer.energy_threshold = 220
    _recognizer.dynamic_energy_threshold = True
    _recognizer.pause_threshold = 0.45
    _recognizer.non_speaking_duration = 0.25
    _recognizer.phrase_threshold = 0.15
else:
    _recognizer = None
_is_calibrated = False
_mic_warned = False

_groq_key = os.getenv("GROQ_API_KEY")
_groq_client = Groq(api_key=_groq_key) if _groq_key else None
_speak_lock = threading.Lock()
_stop_speech_event = threading.Event()
_whisper_cooldown_until = 0.0


def stop_speaking() -> None:
    """Interrupt ongoing TTS playback immediately (barge-in support)."""
    _stop_speech_event.set()
    if pygame is not None:
        try:
            if pygame.mixer.get_init():
                pygame.mixer.music.stop()
        except Exception:
            pass


async def _generate_speech(text: str, output_file: str) -> None:
    """Convert text to an MP3 file using edge-tts."""
    communicate = edge_tts.Communicate(text, VOICE, rate="+12%")
    await communicate.save(output_file)


def _speak_offline(text: str) -> None:
    """Fallback offline voice using Windows SAPI5."""
    if pyttsx3 is None:
        return
    engine = pyttsx3.init()
    engine.setProperty("rate", 185)
    engine.say(text)
    engine.runAndWait()


def speak(text: str) -> None:
    """Print Nova's reply and play it out loud clearly."""
    if not text:
        return
    print(f"Nova: {text}")
    if edge_tts is None or pygame is None:
        return
    with _speak_lock:
        _stop_speech_event.clear()
        try:
            asyncio.run(_generate_speech(text, TEMP_AUDIO))
            if _stop_speech_event.is_set():
                return
            pygame.mixer.init(frequency=24000)
            try:
                pygame.mixer.music.load(TEMP_AUDIO)
                pygame.mixer.music.play()
                while pygame.mixer.music.get_busy() and not _stop_speech_event.is_set():
                    time.sleep(0.03)
                if _stop_speech_event.is_set():
                    pygame.mixer.music.stop()
            finally:
                pygame.mixer.music.unload()
                pygame.mixer.quit()
                if os.path.exists(TEMP_AUDIO):
                    os.remove(TEMP_AUDIO)
        except Exception as e:
            nova_log.warning(f"edge-tts failed, switching to offline TTS: {e}")
            print(f"(edge-tts failed: {e}. Switching to offline voice...)")
            _speak_offline(text)


def speak_async(text: str) -> None:
    """Speak without blocking HTTP/WebSocket responses, interrupting previous speech."""
    if not text:
        return
    stop_speaking()
    threading.Thread(target=speak, args=(text,), daemon=True).start()


def _transcribe_audio(audio) -> str:
    """Transcribe English/Hinglish speech using Groq Whisper (forced English/Romanized script) with Google STT fallback."""
    global _whisper_cooldown_until
    if _groq_client is not None and time.time() >= _whisper_cooldown_until:
        try:
            wav_bytes = BytesIO(audio.get_wav_data())
            wav_bytes.name = "speech.wav"
            result = _groq_client.audio.transcriptions.create(
                file=wav_bytes,
                model="whisper-large-v3-turbo",
                language="en",
                prompt=(
                    "Indian English and Hinglish voice commands: Hello Nova, Start, Nova exit, "
                    "Open WhatsApp, Open Chrome, Open YouTube, message karo, WhatsApp karo, mail karo, "
                    "haan, naa, Rahul, Mummy, volume badhao, screenshot lo."
                ),
                response_format="verbose_json",
                temperature=0.0,
            )
            segments = getattr(result, "segments", None) or []
            if segments:
                avg_no_speech = sum(
                    s.get("no_speech_prob", 0.0) if isinstance(s, dict) else getattr(s, "no_speech_prob", 0.0)
                    for s in segments
                ) / len(segments)
                if avg_no_speech > 0.7:
                    return ""

            text = (getattr(result, "text", "") or "").strip()
            if text.lower() in _HALLUCINATIONS or len(text) < 2:
                return ""
            return text
        except Exception as e:
            if "429" in str(e) or "rate_limit" in str(e).lower():
                _whisper_cooldown_until = time.time() + 900
                nova_log.warning("Groq Whisper rate-limited (429); switching to Google STT for 15 minutes.")
            else:
                nova_log.warning(f"Groq Whisper failed, falling back to Google STT: {e}")

    return _recognizer.recognize_google(audio, language="en-IN")


def listen(prompt: str = "Listening...", silent_errors: bool = False) -> str:
    """Listen to the microphone and return recognized text without crashing if mic/net is missing."""
    global _is_calibrated, _mic_warned
    if sr is None or _recognizer is None:
        time.sleep(5)
        return ""
    try:
        with sr.Microphone(sample_rate=16000) as source:
            _mic_warned = False
            if prompt:
                print(f"\n{prompt}")
            if not _is_calibrated:
                _recognizer.adjust_for_ambient_noise(source, duration=0.3)
                _is_calibrated = True
            try:
                audio = _recognizer.listen(source, timeout=4, phrase_time_limit=8)
            except sr.WaitTimeoutError:
                return ""
    except (OSError, AttributeError) as e:
        if not _mic_warned:
            msg = "Microphone nahi mila ya disabled hai. Text chat se commands use karein."
            print(f"Nova: {msg}")
            nova_log.error(f"Microphone unavailable: {e}")
            _mic_warned = True
        time.sleep(5)
        return ""

    try:
        text = _transcribe_audio(audio)
        if text:
            print(f"You: {text}")
        return text
    except sr.UnknownValueError:
        if not silent_errors:
            print("Nova: (Could not understand audio)")
        return ""
    except sr.RequestError as e:
        nova_log.error(f"Speech recognition network error: {e}")
        print("Nova: Internet connection missing hai ya speech service unavailable hai.")
        return ""
    except Exception as e:
        nova_log.error(f"Unexpected voice listen error: {e}")
        return ""
