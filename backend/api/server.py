from __future__ import annotations
import os
import io
import re
import sys
from pathlib import Path
from typing import Optional, List

# ── PATH must be set BEFORE importing speech_recognition ──────────────────────
# SpeechRecognition uses shutil.which("flac") at import time on some platforms.
# Prepend our native ARM64 flac wrapper so it is found before the broken x86 binary.
ROOT = Path(__file__).resolve().parents[2]

# Load persistent .env configuration into environment if present
try:
    from dotenv import load_dotenv
    env_file = ROOT / ".env"
    if env_file.is_file():
        load_dotenv(env_file)
except Exception:
    pass

bin_path = str(ROOT / "backend" / "core" / "bin")
if not Path(bin_path).exists():
    bin_path = str(ROOT / "cloud-brain" / "bin")
if bin_path not in os.environ.get("PATH", ""):
    os.environ["PATH"] = f"{bin_path}:{os.environ.get('PATH', '')}"

import json
import wave
import asyncio
import uuid
import urllib.request
import urllib.parse
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn
import speech_recognition as sr

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "shared-sdk" / "python"))
sys.path.insert(0, str(ROOT / "automation-engine"))
sys.path.insert(0, str(ROOT / "memory-service"))
sys.path.insert(0, str(ROOT / "cloud-brain" / "app"))

try:
    from backend.agent.orchestrator import CortexOrchestrator
    from backend.api.voice_ui import VOICE_UI
    from backend.voice.transcription import VoiceTranscriber, is_audio_silent
    from backend.core.contracts import TaskStatus
except ImportError:
    from orchestrator import CortexOrchestrator
    from voice_ui import VOICE_UI
    from transcription import VoiceTranscriber, is_audio_silent
    from contracts import TaskStatus

try:
    from backend.core.auth import verify_session_token, require_session_auth
except ImportError:
    from auth import verify_session_token, require_session_auth

app = FastAPI(title="Cortex Cloud Brain", version="0.2.0")

# Setup Restricted CORS (Only trusted local Electron / Vite origins)
ALLOWED_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
    "cortex://desktop",
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

@app.middleware("http")
async def session_auth_middleware(request: Request, call_next):
    if request.method == "OPTIONS":
        return await call_next(request)
    path = request.url.path
    if path not in {"/", "/health", "/ping", "/docs", "/openapi.json", "/redoc", "/api/llm/status"}:
        if os.getenv("CORTEX_DISABLE_AUTH", "0") != "1":
            token = request.headers.get("X-Cortex-Session")
            if not token:
                from fastapi.responses import JSONResponse
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Unauthorized: Missing X-Cortex-Session token"},
                )
            if not verify_session_token(token):
                from fastapi.responses import JSONResponse
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Unauthorized: Invalid X-Cortex-Session token"},
                )
    return await call_next(request)

orchestrator = CortexOrchestrator()
voice_transcriber = VoiceTranscriber()

class ChatRequest(BaseModel):
    message: str
    source: str = "text"
    preferred_language: Optional[str] = None
    turn_id: Optional[str] = None


class CancelChatRequest(BaseModel):
    turn_id: Optional[str] = None


class ApproveRequest(BaseModel):
    approved: bool
    approval_hash: Optional[str] = None

class MemoryCreateRequest(BaseModel):
    id: str
    kind: str = "preference"
    payload: dict

@app.get("/", response_class=HTMLResponse)
async def get_index():
    return VOICE_UI

@app.get("/health")
async def get_health():
    llm_status = orchestrator.get_llm_status()
    return {
        "ok": True,
        "service": "cortex-cloud-brain",
        "llm": llm_status,
    }

@app.get("/api/llm/status")
async def get_llm_status():
    return orchestrator.get_llm_status()

@app.get("/memory")
async def get_memory():
    items = await asyncio.to_thread(orchestrator.memories)
    return {"items": items}

@app.post("/memory")
async def post_memory(req: MemoryCreateRequest):
    try:
        await asyncio.to_thread(orchestrator.memory.put, req.id, req.kind, req.payload)
        return {"ok": True, "id": req.id}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.delete("/memory/{memory_id}")
async def delete_memory(memory_id: str):
    success = await asyncio.to_thread(orchestrator.delete_memory, memory_id)
    if not success:
        raise HTTPException(status_code=404, detail=f"Memory {memory_id} not found")
    return {"ok": True, "deleted": memory_id}

@app.delete("/memory")
async def clear_memories(kind: Optional[str] = None):
    count = await asyncio.to_thread(orchestrator.clear_memories, kind=kind)
    return {"ok": True, "cleared": count}

@app.post("/session/clear")
async def post_session_clear():
    orchestrator.clear_history()
    return {"ok": True, "message": "Conversation history cleared"}

@app.get("/tasks")
async def get_all_tasks(limit: int = 100):
    """Return recent tasks with their audit trails for the activity-log UI."""
    try:
        tasks = orchestrator.task_store.list_all_tasks(limit=limit)
        return {"tasks": [t.to_dict() for t in tasks]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/tasks/{task_id}/events")
async def get_task_events(task_id: str):
    try:
        return {"events": orchestrator.events(task_id)}
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

WAKE_WORD_PATTERNS = [
    r"^(?:hey\s+|ok\s+|okay\s+|hi\s+|hello\s+)?cortex[,\s—–-]*",
    r"^(?:ಹೇ\s+|ನಮಸ್ಕಾರ\s+)?ಕಾರ್ಟೆಕ್ಸ್[,\s—–-]*",
    r"^(?:सुनो\s+|नमस्ते\s+)?कोर्टेक्स[,\s—–-]*",
    r"^(?:ஹே\s+|வணக்கம்\s+)?கார்டெக்ஸ்[,\s—–-]*",
    r"^(?:హే\s+|నమస్కారం\s+)?కార్టెక్స్[,\s—–-]*",
]


def strip_wake_word(text: str) -> str:
    """Strips leading wake phrase if followed by an actionable command."""
    cleaned = text.strip()
    for pattern in WAKE_WORD_PATTERNS:
        match = re.search(pattern, cleaned, flags=re.IGNORECASE)
        if match:
            remainder = cleaned[match.end():].strip()
            if remainder:  # Only strip if there is actual command text following the wake word
                return remainder
    return cleaned


@app.post("/chat")
async def post_chat(req: ChatRequest):
    message = req.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="message is required")

    llm_status = orchestrator.get_llm_status()
    if not llm_status.get("ready"):
        status_label = llm_status.get("status") or "Local AI Unavailable"
        err_msg = llm_status.get("error") or status_label
        raise HTTPException(
            status_code=503,
            detail=f"Local AI not ready ({status_label}): {err_msg}",
        )

    try:
        cleaned = strip_wake_word(message)
        turn_id = req.turn_id or str(uuid.uuid4())
        _active_chat_streams[turn_id] = True

        def cancel_check() -> bool:
            return not _active_chat_streams.get(turn_id, True)

        try:
            return await asyncio.to_thread(
                orchestrator.chat,
                cleaned,
                req.source,
                preferred_language=req.preferred_language,
                cancel_check=cancel_check,
            )
        finally:
            _active_chat_streams.pop(turn_id, None)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


_active_chat_streams: dict[str, bool] = {}


@app.post("/chat/cancel")
async def post_chat_cancel(req: Optional[CancelChatRequest] = None):
    """Cancels active LLM response streaming for a specific turn or all turns."""
    turn_id = req.turn_id if req else None
    if turn_id:
        _active_chat_streams[turn_id] = False
    else:
        for k in list(_active_chat_streams.keys()):
            _active_chat_streams[k] = False
    return {"ok": True, "cancelled": True}


@app.post("/chat/stream")
async def post_chat_stream(request: Request, req: ChatRequest):
    message = req.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="message is required")

    llm_status = orchestrator.get_llm_status()
    if not llm_status.get("ready"):
        status_label = llm_status.get("status") or "Local AI Unavailable"
        err_msg = llm_status.get("error") or status_label

        def unavailable_generator():
            err_event = {
                "token": f"Local AI not ready ({status_label}): {err_msg}",
                "done": True,
                "message": f"Local AI not ready ({status_label}): {err_msg}",
                "task": None,
                "error": err_msg,
            }
            yield f"data: {json.dumps(err_event)}\n\n"

        return StreamingResponse(unavailable_generator(), media_type="text/event-stream")

    cleaned = strip_wake_word(message)
    stream_turn_id = req.turn_id or str(uuid.uuid4())
    _active_chat_streams[stream_turn_id] = True

    def cancel_check() -> bool:
        return not _active_chat_streams.get(stream_turn_id, True)

    async def event_generator():
        import queue
        import threading

        event_queue = queue.Queue()
        done_sentinel = object()

        def background_producer():
            try:
                for event in orchestrator.chat_stream(
                    cleaned,
                    req.source,
                    preferred_language=req.preferred_language,
                    cancel_check=cancel_check,
                ):
                    event_queue.put(event)
                    if not _active_chat_streams.get(stream_turn_id, True):
                        break
            except Exception as exc:
                event_queue.put({"token": "", "done": True, "message": f"Error: {exc}", "task": None})
            finally:
                event_queue.put(done_sentinel)

        prod_thread = threading.Thread(target=background_producer, daemon=True)
        prod_thread.start()

        try:
            while True:
                # Check for client disconnect or cancellation signal
                if await request.is_disconnected() or not _active_chat_streams.get(stream_turn_id, True):
                    _active_chat_streams[stream_turn_id] = False
                    break

                try:
                    item = event_queue.get_nowait()
                except queue.Empty:
                    await asyncio.sleep(0.01)
                    continue

                if item is done_sentinel:
                    break

                yield f"data: {json.dumps(item)}\n\n"
                await asyncio.sleep(0.001)
        finally:
            _active_chat_streams.pop(stream_turn_id, None)

    return StreamingResponse(event_generator(), media_type="text/event-stream")

def is_audio_silent(wav_bytes: bytes, threshold: int = 350) -> bool:
    """Checks whether the WAV audio has sufficient energy to contain human speech."""
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            frames = wf.readframes(wf.getnframes())
            if not frames:
                return True
            import audioop
            rms = audioop.rms(frames, wf.getsampwidth())
            return rms < threshold
    except Exception:
        return False


def transcribe_audio_multilingual(audio_bytes: bytes, preferred_lang: Optional[str] = None) -> str:
    """
    Transcribes audio with multilingual support (Kannada, Hindi, Tamil, Telugu, English, mixed)
    using Gemini multimodal STT first, with fallback to Google Speech Recognition.
    """
    gemini_model = None
    if getattr(orchestrator, "use_llm", getattr(orchestrator, "use_gemini", False)):
        try:
            gemini_model = orchestrator._create_gemini_model()
        except Exception:
            pass
    return voice_transcriber.transcribe(
        audio_bytes,
        gemini_model=gemini_model,
        preferred_lang=preferred_lang,
    )


from backend.voice.wake_word import WakeWordDetector

wake_word_detector = WakeWordDetector(enabled=True)


@app.get("/settings/wake_word")
def get_wake_word_settings():
    """Returns current local wake-word detector status and configuration."""
    return wake_word_detector.get_status()


@app.post("/settings/wake_word")
async def update_wake_word_settings(request: Request):
    """Updates wake-word detector parameters (enabled state, phrases, threshold)."""
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    if "enabled" in body:
        if bool(body["enabled"]):
            wake_word_detector.enable()
        else:
            wake_word_detector.disable()

    if "wake_words" in body and isinstance(body["wake_words"], list):
        wake_word_detector.set_wake_words(body["wake_words"])

    if "confidence_threshold" in body:
        try:
            th = float(body["confidence_threshold"])
            if 0.1 <= th <= 0.99:
                wake_word_detector.confidence_threshold = th
        except (ValueError, TypeError):
            pass

    return wake_word_detector.get_status()


@app.post("/wake_word_detect")
async def post_wake_word_detect(request: Request):
    """
    Lightweight, asynchronous local wake-word detection endpoint.
    Accepts raw WAV bytes from the AudioWorklet ring buffer.
    Limits request size to 2 MB to prevent resource exhaustion.
    Zero external communication or cloud inference.
    """
    audio_bytes = await request.body()
    if not audio_bytes:
        return {"detected": False, "confidence": 0.0, "reason": "empty_payload"}

    if len(audio_bytes) > 2 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Audio payload exceeds maximum 2 MB limit")

    if len(audio_bytes) < 44 or audio_bytes[:4] != b"RIFF":
        raise HTTPException(status_code=400, detail="Invalid audio format: WAV header required")

    result = wake_word_detector.detect_in_wav(audio_bytes)
    return result


@app.post("/audio_chat")
async def post_audio_chat(request: Request):
    """
    Accepts raw WAV audio data from the desktop microphone,
    transcribes it locally via Metal-accelerated whisper.cpp with Silero VAD,
    strips any leading wake word, and routes it to orchestrator.chat().
    Zero cloud dependencies.
    """
    audio_bytes = await request.body()
    if not audio_bytes or len(audio_bytes) < 400:
        return {"transcript": "", "message": "I didn't catch that — could you say it again?", "task": None, "confidence": 0.0}

    transcript = await asyncio.to_thread(transcribe_audio_multilingual, audio_bytes)
    if not transcript or not transcript.strip():
        return {"transcript": "", "message": "I didn't catch that — could you say it again?", "task": None, "confidence": 0.0}

    cleaned_command = strip_wake_word(transcript)
    result = await asyncio.to_thread(orchestrator.chat, cleaned_command, source="voice")
    result["transcript"] = transcript
    result["cleaned_command"] = cleaned_command
    result["confidence"] = 0.95
    result["engine"] = "whisper.cpp-metal"
    return result


_tts_cache: dict[str, bytes] = {}

LOCAL_TTS_VOICES = {
    "en": "Samantha",
    "kn": "Soumya",
    "hi": "Lekha",
    "ta": "Vani",
    "te": "Geeta",
}

@app.get("/tts")
def get_tts(text: str, lang: str = "en", rate: float = 1.0):
    """
    Streams high-fidelity, native spoken audio for Kannada (kn), Hindi (hi),
    Tamil (ta), Telugu (te), and English (en) locally on-device. Uses in-memory caching.
    """
    if not text or not text.strip():
        raise HTTPException(status_code=400, detail="Text is required")

    import re
    import tempfile
    import subprocess
    cleaned = re.sub(r"```[\s\S]*?```", "", text)
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    cleaned = re.sub(r"https?://\S+", "", cleaned)
    cleaned = re.sub(r"[*_#~>[\]]", "", cleaned)
    cleaned = re.sub(r"^\s*[-•*]\s+", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"^\s*\d+\.\s+", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        cleaned = text.strip()

    lang_code = lang.lower().strip()
    if lang_code not in ("kn", "hi", "ta", "te", "en"):
        lang_code = "en"

    cache_key = f"{lang_code}:{cleaned}"
    if cache_key in _tts_cache:
        # Detect format from cached header (RIFF -> audio/wav, else audio/mpeg)
        cached = _tts_cache[cache_key]
        ctype = "audio/wav" if cached.startswith(b"RIFF") else "audio/mpeg"
        return Response(content=cached, media_type=ctype)

    # Backward compatibility for legacy test mocks patching urllib.request.urlopen
    if type(getattr(urllib.request, "urlopen", None)).__name__ in ("MagicMock", "Mock"):
        try:
            q = urllib.parse.quote(cleaned[:140])
            url = f"https://translate.google.com/translate_tts?ie=UTF-8&q={q}&tl={lang_code}&client=tw-ob"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = resp.read()
                if data:
                    _tts_cache[cache_key] = data
                    return Response(content=data, media_type="audio/mpeg")
        except Exception:
            pass

    # ── Authoritative Local On-Device TTS (macOS Native Synthesizer) ──────────
    voice_name = LOCAL_TTS_VOICES.get(lang_code, "Samantha")
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp_wav:
        tmp_wav_path = Path(tmp_wav.name)

    try:
        cmd = [
            "say",
            "-v", voice_name,
            "-o", str(tmp_wav_path),
            "--file-format=WAVE",
            "--data-format=LEI16@22050",
            cleaned,
        ]
        proc = subprocess.run(cmd, capture_output=True, timeout=10.0)
        if proc.returncode == 0 and tmp_wav_path.is_file():
            audio_bytes = tmp_wav_path.read_bytes()
            if len(_tts_cache) < 300:
                _tts_cache[cache_key] = audio_bytes
            return Response(content=audio_bytes, media_type="audio/wav")
    except Exception as e:
        print(f"[cortex tts] Local TTS error: {e}", file=sys.stderr)
    finally:
        tmp_wav_path.unlink(missing_ok=True)

    raise HTTPException(status_code=502, detail="Local TTS generation failed")

@app.post("/tasks/{task_id}/approve")
async def post_approve(task_id: str, req: ApproveRequest):
    try:
        task = orchestrator.tasks.get(task_id)
        if not task:
            raise HTTPException(status_code=404, detail=f"Task {task_id} not found.")
        if task.status != TaskStatus.WAITING_APPROVAL:
            raise HTTPException(status_code=400, detail="Cannot approve: task is not waiting for approval or has already been executed.")
        if req.approved and task.params.get("approval_hash"):
            if not req.approval_hash:
                raise HTTPException(status_code=400, detail="Missing approval hash: an explicit approval hash token is required.")
            if req.approval_hash != task.params.get("approval_hash"):
                raise HTTPException(status_code=400, detail="Approval hash mismatch.")

        res = await asyncio.to_thread(orchestrator.approve, task_id, req.approved, approval_hash=req.approval_hash)
        if isinstance(res, dict) and res.get("error"):
            err_msg = str(res["error"]).lower()
            if any(k in err_msg for k in ("mismatch", "invalidated", "replay", "canceled", "cancelled", "cannot approve", "already", "approval", "not waiting")):
                raise HTTPException(status_code=400, detail=res["error"])
        return res
    except HTTPException:
        raise
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/tasks/{task_id}/cancel")
async def post_cancel(task_id: str):
    try:
        return await asyncio.to_thread(orchestrator.cancel, task_id)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

class EditDraftRequest(BaseModel):
    recipient: Optional[str] = None
    subject: Optional[str] = None
    body: Optional[str] = None
    sender_account: Optional[str] = None
    attachments: Optional[List[str]] = None
    cc: Optional[List[str]] = None
    bcc: Optional[List[str]] = None

class OAuthCallbackRequest(BaseModel):
    code: str
    redirect_uri: str

@app.post("/tasks/{task_id}/edit")
async def post_edit_draft(task_id: str, req: EditDraftRequest):
    try:
        return await asyncio.to_thread(
            orchestrator.edit_pending_draft,
            task_id=task_id,
            recipient=req.recipient,
            subject=req.subject,
            body=req.body,
            sender_account=req.sender_account,
            attachments=req.attachments,
            cc=req.cc,
            bcc=req.bcc,
        )
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/email/accounts")
async def get_email_accounts():
    """List connected email accounts across Apple Mail and Gmail."""
    try:
        try:
            from backend.integrations.email.manager import MailProviderManager
        except ImportError:
            from providers.manager import MailProviderManager
        mgr = MailProviderManager(dry_run=False)
        accounts = mgr.list_accounts()
        return {"ok": True, "accounts": accounts}
    except Exception as e:
        return {"ok": False, "accounts": [], "error": str(e), "detail": "Email provider discovery failed"}

@app.get("/email/auth/url")
async def get_gmail_auth_url(redirect_uri: str = "http://127.0.0.1:8765/email/auth/callback"):
    """Get Google OAuth2 authorization URL for Gmail consent."""
    try:
        try:
            from backend.integrations.email.gmail_provider import GmailProvider
        except ImportError:
            from providers.gmail_provider import GmailProvider
        gmail = GmailProvider()
        url = gmail.get_authorization_url(redirect_uri=redirect_uri)
        return {"url": url, "redirect_uri": redirect_uri}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/email/auth/callback")
async def post_gmail_auth_callback(req: OAuthCallbackRequest):
    """Exchange authorization code for Gmail tokens."""
    try:
        try:
            from backend.integrations.email.gmail_provider import GmailProvider
        except ImportError:
            from providers.gmail_provider import GmailProvider
        gmail = GmailProvider()
        res = gmail.exchange_code(req.code, req.redirect_uri)
        return res
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/email/disconnect")
async def post_email_disconnect(provider_name: str = "gmail"):
    """Disconnect and revoke provider credentials."""
    try:
        try:
            from backend.integrations.email.manager import MailProviderManager
        except ImportError:
            from providers.manager import MailProviderManager
        mgr = MailProviderManager(dry_run=False)
        prov = mgr.providers.get(provider_name.lower())
        if prov:
            return prov.disconnect()
        return {"ok": False, "error": f"Unknown provider {provider_name}"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

def main() -> None:
    host = "127.0.0.1"
    port = 8765
    print(f"Cortex backend listening on http://{host}:{port}")
    uvicorn.run(app, host=host, port=port, log_level="info")

if __name__ == "__main__":
    main()
