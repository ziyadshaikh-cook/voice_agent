"""Local web server for the voice agent.

Run with `python server.py`, then open http://127.0.0.1:5000 in a browser.
Everything happens on your machine: the browser only talks to this process,
and this process only talks to Ollama (localhost:11434) and Piper, both of
which also run locally. Nothing goes over the internet after the one-time
model downloads.

This is the new entry point for the chat/voice UI. The original terminal
loop (src/agent.py, launched by main.py) is untouched and still works.
"""
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

import ollama
from flask import Flask, jsonify, request, send_from_directory

from src.conversation import ConversationManager, store_attachment
from src.file_ingest import UnsupportedFileError, extract_text
from src.speak import PIPER_MODEL, synthesize_speech
from src.transcribe import load_whisper_model, transcribe_audio

BASE_DIR = Path(__file__).parent
UPLOAD_DIR = BASE_DIR / "tmp" / "uploads"
AUDIO_DIR = BASE_DIR / "tmp" / "audio"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
AUDIO_DIR.mkdir(parents=True, exist_ok=True)

# Only these are accepted as a voice recording upload; MediaRecorder in
# Chrome/Edge/Firefox produces webm, Safari produces mp4.
ALLOWED_VOICE_EXTENSIONS = {".webm", ".ogg", ".mp4", ".wav", ".m4a"}

# Generated audio-reply filenames are always "<uuid hex>.wav" (see
# _synthesize_reply_audio below), so this is what /api/audio/<name> accepts.
_SAFE_AUDIO_NAME = re.compile(r"^[0-9a-f]{32}\.wav$")

app = Flask(__name__, static_folder="static", static_url_path="")
conversation = ConversationManager()

# Mutable state the background loader thread and the request handlers both
# touch. A plain dict is enough here: this is a single-process, single-user
# local server, not something under concurrent write pressure.
_state = {
    "whisper_model": None,
    "whisper_status": "loading",  # loading | ready | error
    "whisper_error": None,
    "piper_available": shutil.which("piper") is not None,
}


def _load_whisper_in_background():
    try:
        print("Loading Whisper model (first run downloads it, one time only)...")
        _state["whisper_model"] = load_whisper_model()
        _state["whisper_status"] = "ready"
        print("Whisper model ready.")
    except Exception as exc:  # noqa: BLE001 - surfaced to the UI, not swallowed
        _state["whisper_status"] = "error"
        _state["whisper_error"] = str(exc)
        print(f"Whisper model failed to load: {exc}")


def _ollama_is_reachable():
    try:
        ollama.list()
        return True
    except Exception:  # noqa: BLE001 - any failure here just means "not reachable"
        return False


def _ollama_unreachable_response():
    """Shared by /api/chat and /api/voice: same check, same message, so the
    person gets consistent, actionable guidance wherever it hits.
    """
    return jsonify(
        {
            "error": (
                "Can't reach Ollama at localhost:11434. "
                "Open a terminal, run `ollama serve`, and try again."
            )
        }
    ), 503


def _synthesize_reply_audio(text):
    """Returns a URL path for the browser to play, or None if Piper isn't
    installed or synthesis failed. Never raises: a missing voice reply
    should not break the text reply the person already has.
    """
    if not _state["piper_available"] or not text.strip():
        return None

    filename = f"{uuid.uuid4().hex}.wav"
    output_path = AUDIO_DIR / filename
    try:
        synthesize_speech(text, output_file=str(output_path), model=PIPER_MODEL)
    except FileNotFoundError:
        _state["piper_available"] = False
        return None

    if not output_path.exists() or output_path.stat().st_size == 0:
        return None
    return f"/api/audio/{filename}"


@app.get("/")
def index():
    return app.send_static_file("index.html")


@app.get("/api/health")
def health():
    return jsonify(
        {
            "ollama_connected": _ollama_is_reachable(),
            "whisper_status": _state["whisper_status"],
            "whisper_error": _state["whisper_error"],
            "piper_available": _state["piper_available"],
        }
    )


@app.get("/api/history")
def history():
    return jsonify(
        [
            {
                "role": m["role"],
                "text": m["display_text"],
                "attachments": m.get("attachments", []),
                "tool": m.get("tool"),
                "timestamp": m.get("timestamp"),
            }
            for m in conversation.messages
        ]
    )


@app.post("/api/reset")
def reset():
    conversation.reset()
    return jsonify({"ok": True})


@app.post("/api/upload")
def upload():
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        return jsonify({"error": "No file received."}), 400

    temp_path = UPLOAD_DIR / f"{uuid.uuid4().hex}_{uploaded.filename}"
    uploaded.save(temp_path)

    try:
        text, truncated = extract_text(temp_path, uploaded.filename)
    except UnsupportedFileError as exc:
        return jsonify({"error": str(exc)}), 400
    finally:
        temp_path.unlink(missing_ok=True)

    if not text:
        return jsonify({"error": "That file doesn't contain any readable text."}), 400

    attachment_id = store_attachment(uploaded.filename, text, truncated)
    return jsonify(
        {
            "attachment_id": attachment_id,
            "filename": uploaded.filename,
            "char_count": len(text),
            "truncated": truncated,
        }
    )


@app.post("/api/chat")
def chat():
    payload = request.get_json(silent=True) or {}
    typed_text = (payload.get("message") or "").strip()
    attachment_ids = payload.get("attachment_ids") or []
    speak_reply = bool(payload.get("speak_reply"))

    if not typed_text and not attachment_ids:
        return jsonify({"error": "Message is empty."}), 400

    if not _ollama_is_reachable():
        return _ollama_unreachable_response()

    try:
        reply = conversation.handle_turn(typed_text, attachment_ids)
    except Exception as exc:  # noqa: BLE001 - report it, don't crash the server
        return jsonify({"error": f"The model call failed: {exc}"}), 500

    audio_url = _synthesize_reply_audio(reply["content"]) if speak_reply else None
    return jsonify(
        {
            "role": "assistant",
            "text": reply["display_text"],
            "tool": reply.get("tool"),
            "audio_url": audio_url,
        }
    )


@app.post("/api/voice")
def voice():
    audio_file = request.files.get("audio")
    if audio_file is None:
        return jsonify({"error": "No audio received."}), 400

    extension = Path(audio_file.filename or "").suffix.lower() or ".webm"
    if extension not in ALLOWED_VOICE_EXTENSIONS:
        return jsonify({"error": f"Unsupported audio format: {extension}"}), 400

    if _state["whisper_status"] != "ready":
        if _state["whisper_status"] == "error":
            return jsonify(
                {"error": f"Speech-to-text failed to load: {_state['whisper_error']}"}
            ), 503
        return jsonify({"error": "Speech-to-text is still loading, try again in a moment."}), 503

    if not _ollama_is_reachable():
        return _ollama_unreachable_response()

    temp_path = UPLOAD_DIR / f"{uuid.uuid4().hex}{extension}"
    audio_file.save(temp_path)
    try:
        transcribed_text = transcribe_audio(_state["whisper_model"], str(temp_path))
    except Exception as exc:  # noqa: BLE001 - report it, don't crash the server
        return jsonify({"error": f"Transcription failed: {exc}"}), 500
    finally:
        temp_path.unlink(missing_ok=True)

    if not transcribed_text:
        return jsonify({"error": "Didn't catch that, nothing was transcribed."}), 422

    try:
        reply = conversation.handle_turn(transcribed_text, attachment_ids=[])
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"The model call failed: {exc}"}), 500

    audio_url = _synthesize_reply_audio(reply["content"])
    return jsonify(
        {
            "transcribed_text": transcribed_text,
            "role": "assistant",
            "text": reply["display_text"],
            "tool": reply.get("tool"),
            "audio_url": audio_url,
        }
    )


@app.get("/api/audio/<name>")
def serve_audio(name):
    if not _SAFE_AUDIO_NAME.match(name):
        return jsonify({"error": "Not found."}), 404
    return send_from_directory(AUDIO_DIR, name)


if __name__ == "__main__":
    threading.Thread(target=_load_whisper_in_background, daemon=True).start()
    time.sleep(0.1)  # let the thread's first print land before Flask's own banner
    print("Voice Agent running at http://127.0.0.1:5000")
    app.run(host="127.0.0.1", port=5000, threaded=True)
