import asyncio
from io import BytesIO
import os
import threading
import time
from dotenv import load_dotenv
from nova.logger import log_event, nova_log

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
    "thank you for watching",
    "thank you for watching.",
    "thanks for watching",
    "thanks for watching.",
    "subtitles by",
    "you",
    "bye",
    "bye.",
    "okay.",
    ".",
    "...",
    "",
}

BARGE_IN_WORDS = ("stop", "ruko", "wait", "chup", "quiet", "nova stop", "band karo", "cancel")

if sr is not None:
    _recognizer = sr.Recognizer()
    _recognizer.energy_threshold = 260
    _recognizer.dynamic_energy_threshold = True
    _recognizer.dynamic_energy_damping = 0.15
    _recognizer.dynamic_energy_ratio = 1.45
    _recognizer.pause_threshold = 1.05
    _recognizer.non_speaking_duration = 0.45
    _recognizer.phrase_threshold = 0.2
else:
    _recognizer = None
_last_calibrated_at = 0.0
_RECALIBRATE_INTERVAL_SEC = 120.0
_mic_warned = False

_groq_key = os.getenv("GROQ_API_KEY")
_groq_client = Groq(api_key=_groq_key) if _groq_key else None
_speak_lock = threading.Lock()
_stop_speech_event = threading.Event()
_is_speaking_flag = threading.Event()
_last_spoke_at = 0.0
_whisper_cooldown_until = 0.0


def is_speaking() -> bool:
    """Return True if Nova is currently playing TTS audio."""
    return _is_speaking_flag.is_set()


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
    """Print Nova's reply and play it out loud clearly with retry + offline fallback."""
    if not text:
        return
    print(f"Nova: {text}")
    if edge_tts is None or pygame is None:
        _speak_offline(text)
        return
    with _speak_lock:
        _stop_speech_event.clear()
        _is_speaking_flag.set()
        try:
            last_err: Exception | None = None
            for attempt in range(2):
                try:
                    asyncio.run(_generate_speech(text, TEMP_AUDIO))
                    last_err = None
                    break
                except Exception as e:
                    last_err = e
                    if attempt == 0 and not _stop_speech_event.is_set():
                        time.sleep(0.15)
            if last_err is not None:
                raise last_err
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
                try:
                    pygame.mixer.music.unload()
                except Exception:
                    pass
                try:
                    pygame.mixer.quit()
                except Exception:
                    pass
                if os.path.exists(TEMP_AUDIO):
                    try:
                        os.remove(TEMP_AUDIO)
                    except OSError:
                        pass
        except Exception as e:
            nova_log.warning(f"edge-tts failed, switching to offline TTS: {e}")
            log_event("tts.fallback", engine="pyttsx3", error=str(e))
            print(f"(edge-tts failed: {e}. Switching to offline voice...)")
            if not _stop_speech_event.is_set():
                try:
                    _speak_offline(text)
                except Exception as off_err:
                    nova_log.error(f"offline TTS failed: {off_err}")
        finally:
            global _last_spoke_at
            _last_spoke_at = time.time()
            _is_speaking_flag.clear()


def speak_async(text: str) -> None:
    """Speak without blocking HTTP/WebSocket responses, interrupting previous speech."""
    if not text:
        return
    stop_speaking()
    threading.Thread(target=speak, args=(text,), daemon=True).start()


def _transcribe_audio(audio) -> tuple[str, str]:
    """Transcribe Hindi/Hinglish/English speech using Groq Whisper (auto language) with Google STT fallback."""
    global _whisper_cooldown_until
    if _groq_client is not None and time.time() >= _whisper_cooldown_until:
        try:
            wav_bytes = BytesIO(audio.get_wav_data())
            wav_bytes.name = "speech.wav"
            result = _groq_client.audio.transcriptions.create(
                file=wav_bytes,
                model="whisper-large-v3-turbo",
                prompt=(
                    "Voice commands in English, Hinglish, and Hindi: Hey Nova, Hello Nova, stop, ruko, "
                    "open Chrome, open WhatsApp, open YouTube, volume up, volume badhao, awaaz badhao, "
                    "volume kam karo, mute, screenshot lo, time kya hua, message bhejo, WhatsApp karo, "
                    "mail karo, haan, nahi, cancel, Rahul, Mummy, isko kholo, usse bhejo."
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
                if avg_no_speech > 0.65:
                    return "", "whisper_filtered"

            text = (getattr(result, "text", "") or "").strip()
            if text.lower().strip(" .!?") in _HALLUCINATIONS or len(text) < 2:
                return "", "whisper_filtered"
            return text, "groq_whisper"
        except Exception as e:
            if "429" in str(e) or "rate_limit" in str(e).lower():
                _whisper_cooldown_until = time.time() + 900
                nova_log.warning("Groq Whisper rate-limited (429); switching to Google STT for 15 minutes.")
                log_event("stt.fallback", reason="whisper_429")
            else:
                nova_log.warning(f"Groq Whisper failed, falling back to Google STT: {e}")
                log_event("stt.fallback", reason=str(e))

    # Fallback: Google STT (try en-IN first for English/Hinglish, then hi-IN for Hindi)
    try:
        text = _recognizer.recognize_google(audio, language="en-IN").strip()
        if text:
            return text, "google_en_in"
    except sr.UnknownValueError:
        pass
    text = _recognizer.recognize_google(audio, language="hi-IN").strip()
    return text, "google_hi_in"


def listen(
    prompt: str = "Listening...",
    silent_errors: bool = False,
    on_heard=None,
    phrase_time_limit: float = 18,
    timeout: float = 6,
) -> str:
    """Listen to the microphone and return recognized text without cutting off mid-sentence."""
    global _last_calibrated_at, _mic_warned
    if sr is None or _recognizer is None:
        time.sleep(5)
        return ""
    # Wait for Nova's own TTS playback to finish + short reverb cooldown so mic doesn't hear Nova
    wait_start = time.time()
    while _is_speaking_flag.is_set() and (time.time() - wait_start) < 12.0:
        time.sleep(0.05)
    since_spoke = time.time() - _last_spoke_at
    if 0 <= since_spoke < 0.4:
        time.sleep(0.4 - since_spoke)
    capture_started_at = time.time()
    try:
        with sr.Microphone(sample_rate=16000) as source:
            _mic_warned = False
            if prompt:
                print(f"\n{prompt}")
            now = time.time()
            if now - _last_calibrated_at >= _RECALIBRATE_INTERVAL_SEC:
                _recognizer.adjust_for_ambient_noise(source, duration=0.5)
                _last_calibrated_at = now
            try:
                audio = _recognizer.listen(source, timeout=timeout, phrase_time_limit=phrase_time_limit)
            except sr.WaitTimeoutError:
                return ""
    except (OSError, AttributeError) as e:
        if not _mic_warned:
            msg = "Microphone nahi mila ya disabled hai. Text chat se commands use karein."
            print(f"Nova: {msg}")
            nova_log.error(f"Microphone unavailable: {e}")
            log_event("voice.mic_error", error=str(e))
            _mic_warned = True
        time.sleep(5)
        return ""

    if _is_speaking_flag.is_set() or _last_spoke_at > capture_started_at:
        return ""
    try:
        text, engine = _transcribe_audio(audio)
        if text:
            print(f"Heard ({engine}): {text}")
            log_event("voice.heard", text=text, engine=engine)
            if callable(on_heard):
                try:
                    on_heard(text)
                except Exception:
                    pass
        return text
    except sr.UnknownValueError:
        if not silent_errors:
            print("Nova: (Could not understand audio)")
        return ""
    except sr.RequestError as e:
        nova_log.error(f"Speech recognition network error: {e}")
        log_event("voice.network_error", error=str(e))
        print("Nova: Internet connection missing hai ya speech service unavailable hai.")
        return ""
    except Exception as e:
        nova_log.error(f"Unexpected voice listen error: {e}")
        log_event("voice.error", error=str(e))
        return ""
