"""Local faster-whisper dictation backend with graceful Windows SAPI fallback."""
import importlib.util
import tempfile
import wave
import time
from pathlib import Path


def whisper_available():
    return (
        importlib.util.find_spec("faster_whisper") is not None
        and importlib.util.find_spec("sounddevice") is not None
    )


def active_engine(options):
    choice = options.get("voice_engine", "Auto")
    if choice == "Windows SAPI":
        return "sapi"
    if choice == "Faster-Whisper":
        return "whisper" if whisper_available() else "sapi"
    return "whisper" if whisper_available() else "sapi"


def whisper_worker(options, stop, events):
    """Record audio via sounddevice and transcribe locally with faster-whisper."""
    tmp_path = None
    try:
        import sounddevice as sd
        from faster_whisper import WhisperModel

        sample_rate = 16000
        frames = []

        def callback(indata, frame_count, time_info, status):
            frames.append(indata.copy())

        deadline = time.monotonic() + 90
        with sd.InputStream(samplerate=sample_rate, channels=1, dtype="int16", callback=callback):
            while not stop.wait(0.05) and time.monotonic() < deadline:
                pass

        if not frames:
            events.put(("voice_done", ""))
            return

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            tmp_path = Path(tf.name)
        with wave.open(str(tmp_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            for chunk in frames:
                wf.writeframes(chunk.tobytes())

        model_name = options.get("whisper_model", "base") or "base"
        model = WhisperModel(model_name, device="cpu", compute_type="int8")
        language = options.get("language", "Automatic")
        lang_code = {
            "English": "en", "Hindi": "hi", "Kannada": "kn", "Tamil": "ta",
            "Telugu": "te", "Malayalam": "ml", "Spanish": "es", "French": "fr",
            "German": "de", "Japanese": "ja",
        }.get(language)
        segments, _ = model.transcribe(str(tmp_path), language=lang_code, vad_filter=True)
        text = " ".join(s.text.strip() for s in segments if s.text.strip()).strip()
        if text:
            events.put(("speech", text))
        events.put(("voice_done", ""))
    except Exception as e:
        events.put(("voice_done", str(e)[:230]))
    finally:
        if tmp_path and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
