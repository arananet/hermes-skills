#!/usr/bin/env python3
"""
realtime-voice-2 bridge server
Proxies WebRTC SDP to OpenAI Realtime API, serves the web UI, and routes
function-tool calls back into Hermes's tool gateway.

Usage:
  python bridge.py --mode voice [--voice marin] [--reasoning low] [--port 3737]
  python bridge.py --mode translate --target-lang es [--port 3737]
  python bridge.py --mode transcribe [--port 3737]
  python bridge.py --mode voice --auth-mode ephemeral --port 3737
  python bridge.py --mode voice --no-tools --port 3737
"""

import argparse
import asyncio
import json
import os
import sys
import time
import uuid
from pathlib import Path

import aiohttp
from aiohttp import web

# ── Constants ────────────────────────────────────────────────────────────────

OPENAI_BASE = "https://api.openai.com"
REALTIME_CALLS_ENDPOINT = f"{OPENAI_BASE}/v1/realtime/calls"
REALTIME_SECRETS_ENDPOINT = f"{OPENAI_BASE}/v1/realtime/client_secrets"
REALTIME_WS_VOICE = "wss://api.openai.com/v1/realtime"
REALTIME_WS_TRANSLATE = "wss://api.openai.com/v1/realtime/translations?model=gpt-realtime-translate"
REALTIME_WS_TRANSCRIBE = f"{REALTIME_WS_VOICE}?intent=transcription"

WEB_DIR = Path(__file__).parent / "web"

# ── CLI args ─────────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Hermes realtime-voice-2 bridge")
    p.add_argument("--mode", choices=["voice", "translate", "transcribe"], default="voice")
    p.add_argument("--voice", default="marin", help="Output voice (voice mode only)")
    p.add_argument("--reasoning", default="low",
                   choices=["minimal", "low", "medium", "high", "xhigh"],
                   help="Reasoning effort (voice mode only)")
    p.add_argument("--target-lang", default="es", dest="target_lang",
                   help="ISO 639-1 output language code (translate mode only)")
    p.add_argument("--port", type=int, default=3737)
    p.add_argument("--auth-mode", choices=["direct", "ephemeral"], default="direct",
                   dest="auth_mode",
                   help="direct=use API key server-side; ephemeral=mint a short-lived token for browser")
    p.add_argument("--no-tools", action="store_true", dest="no_tools",
                   help="Disable Hermes tool gateway integration")
    return p.parse_args()


# ── Hermes personality ────────────────────────────────────────────────────────

def load_hermes_personality() -> str:
    hermes_home = Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes"))
    soul_path = hermes_home / "SOUL.md"
    soul = soul_path.read_text() if soul_path.exists() else ""
    voice_addenda = (
        "\n\n# Voice mode addenda\n"
        "You are speaking to the user via live voice. Keep responses concise — "
        "voice responses that would be normal length as text feel too long when "
        "spoken. Use short preambles like 'let me check' or 'one moment' before "
        "tool calls so the user knows you're working. When calling tools in "
        "parallel, narrate what you're checking. If the user interrupts, stop "
        "mid-sentence and respond to the new input."
    )
    return soul + voice_addenda


# ── Session config builders ───────────────────────────────────────────────────

def _available_tool_names() -> list[str]:
    gateway_url = os.environ.get("HERMES_TOOL_GATEWAY_URL", "http://127.0.0.1:8765")
    # Best-effort: if we can't reach the gateway, return an empty list.
    # The bridge still works; hermes_dispatch just won't have typed enum hints.
    try:
        import urllib.request
        with urllib.request.urlopen(f"{gateway_url}/tools", timeout=1) as r:
            return json.loads(r.read()).get("tools", [])
    except Exception:
        return []


def build_voice_session(voice: str, reasoning: str, no_tools: bool) -> dict:
    tool_names = [] if no_tools else _available_tool_names()
    tools = []
    if tool_names:
        tools = [{
            "type": "function",
            "name": "hermes_dispatch",
            "description": (
                "Call any Hermes tool by name. Available tools: "
                + ", ".join(tool_names)
                + ". Use for file access, web search, memory, scheduling, or external services."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "tool_name": {"type": "string", "enum": tool_names},
                    "tool_arguments": {"type": "object", "description": "Arguments for the tool"},
                },
                "required": ["tool_name", "tool_arguments"],
            },
        }]
    config: dict = {
        "type": "realtime",
        "model": "gpt-realtime-2",
        "audio": {"output": {"voice": voice}},
        "reasoning": {"effort": reasoning},
        "instructions": load_hermes_personality(),
    }
    if tools:
        config["tools"] = tools
    return config


def build_translate_session(target_lang: str) -> dict:
    # Translation: no tools, no instructions, no voice selection.
    return {
        "type": "session.update",
        "session": {
            "audio": {
                "input": {
                    "transcription": {"model": "gpt-realtime-whisper"},
                    "noise_reduction": {"type": "near_field"},
                },
                "output": {"language": target_lang},
            }
        },
    }


def build_transcribe_session() -> dict:
    return {
        "type": "transcription_session.update",
        "session": {
            "input_audio_format": "pcm16",
            "input_audio_transcription": {
                "model": "gpt-realtime-whisper",
                "language": "en",
                "prompt": "",
            },
            "turn_detection": {
                "type": "server_vad",
                "threshold": 0.5,
                "prefix_padding_ms": 300,
                "silence_duration_ms": 500,
            },
            "input_audio_noise_reduction": {"type": "near_field"},
        },
    }


# ── Ephemeral token minting ───────────────────────────────────────────────────

async def mint_ephemeral_token(api_key: str) -> str:
    async with aiohttp.ClientSession() as session:
        async with session.post(
            REALTIME_SECRETS_ENDPOINT,
            headers={"Authorization": f"Bearer {api_key}"},
            json={},
        ) as r:
            r.raise_for_status()
            data = await r.json()
            return data["client_secret"]["value"]


# ── SDP proxy ────────────────────────────────────────────────────────────────

async def proxy_sdp(request: web.Request) -> web.Response:
    args: argparse.Namespace = request.app["args"]
    api_key: str = request.app["api_key"]

    body = await request.json()
    sdp_offer: str = body.get("sdp", "")
    if not sdp_offer:
        return web.Response(status=400, text="missing sdp")

    if args.mode == "voice":
        session_config = build_voice_session(args.voice, args.reasoning, args.no_tools)
    elif args.mode == "translate":
        session_config = build_translate_session(args.target_lang)
    else:
        session_config = build_transcribe_session()

    auth_header = f"Bearer {api_key}"
    fd = aiohttp.FormData()
    fd.add_field("sdp", sdp_offer, content_type="application/sdp")
    fd.add_field("session", json.dumps(session_config), content_type="application/json")

    async with aiohttp.ClientSession() as session:
        async with session.post(
            REALTIME_CALLS_ENDPOINT,
            data=fd,
            headers={
                "Authorization": auth_header,
                "OpenAI-Safety-Identifier": request.app["safety_id"],
            },
        ) as r:
            if r.status not in (200, 201):
                err = await r.text()
                print(f"[bridge] OpenAI error {r.status}: {err}", file=sys.stderr)
                return web.Response(status=r.status, text=err)
            answer_sdp = await r.text()
            call_id = r.headers.get("Location", "").split("/")[-1]
            request.app["call_id"] = call_id

    return web.Response(
        status=200,
        text=answer_sdp,
        content_type="application/sdp",
        headers={"X-Call-Id": call_id},
    )


# ── Ephemeral token endpoint (browser requests this, never the raw API key) ──

async def get_ephemeral_token(request: web.Request) -> web.Response:
    api_key: str = request.app["api_key"]
    try:
        token = await mint_ephemeral_token(api_key)
        return web.json_response({"token": token})
    except Exception as exc:
        return web.Response(status=500, text=str(exc))


# ── Hermes tool gateway dispatch ─────────────────────────────────────────────

async def dispatch_to_hermes(tool_name: str, tool_arguments: dict) -> dict:
    gateway_url = os.environ.get("HERMES_TOOL_GATEWAY_URL", "http://127.0.0.1:8765")
    session_id = os.environ.get("HERMES_SESSION_ID", "")
    gateway_token = os.environ.get("HERMES_GATEWAY_TOKEN", "")
    headers = {}
    if gateway_token:
        headers["Authorization"] = f"Bearer {gateway_token}"
    async with aiohttp.ClientSession() as session:
        async with session.post(
            f"{gateway_url}/dispatch",
            json={"tool": tool_name, "arguments": tool_arguments, "session_id": session_id},
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=30),
        ) as r:
            return await r.json()


# ── Tool call relay (server-side WebSocket to the live call) ─────────────────

async def run_tool_relay(app: web.Application) -> None:
    """
    Opens a server-side WebSocket to the live call and relays function-tool
    calls back through Hermes's tool gateway. Runs only in voice mode when
    tools are enabled.
    """
    args: argparse.Namespace = app["args"]
    if args.mode != "voice" or args.no_tools:
        return

    api_key: str = app["api_key"]
    # Wait for the SDP exchange to complete and a call_id to be stored.
    for _ in range(60):
        if app.get("call_id"):
            break
        await asyncio.sleep(0.5)

    call_id = app.get("call_id")
    if not call_id:
        print("[bridge] no call_id after 30s — skipping tool relay", file=sys.stderr)
        return

    ws_url = f"wss://api.openai.com/v1/realtime?call_id={call_id}"
    pending_calls: dict[str, bool] = {}

    try:
        async with aiohttp.ClientSession() as http:
            async with http.ws_connect(
                ws_url,
                headers={"Authorization": f"Bearer {api_key}"},
            ) as ws:
                app["tool_ws"] = ws
                print(f"[bridge] tool relay connected for call {call_id}", file=sys.stderr)
                async for msg in ws:
                    if msg.type == aiohttp.WSMsgType.TEXT:
                        event = json.loads(msg.data)
                        etype = event.get("type", "")

                        if etype == "response.function_call_arguments.done":
                            call_id_ev = event["call_id"]
                            pending_calls[call_id_ev] = True
                            asyncio.create_task(
                                _handle_tool_call(ws, event, pending_calls)
                            )

                    elif msg.type in (aiohttp.WSMsgType.ERROR, aiohttp.WSMsgType.CLOSED):
                        break
    except Exception as exc:
        print(f"[bridge] tool relay error: {exc}", file=sys.stderr)


async def _handle_tool_call(
    ws: aiohttp.ClientWebSocketResponse,
    event: dict,
    pending_calls: dict,
) -> None:
    call_id = event["call_id"]
    try:
        args = json.loads(event["arguments"])
        result = await dispatch_to_hermes(args["tool_name"], args["tool_arguments"])
    except Exception as exc:
        result = {"error": str(exc)}

    await ws.send_str(json.dumps({
        "type": "conversation.item.create",
        "item": {
            "type": "function_call_output",
            "call_id": call_id,
            "output": json.dumps(result),
        },
    }))

    del pending_calls[call_id]
    # Fire response.create only after ALL pending calls return.
    if not pending_calls:
        await ws.send_str(json.dumps({"type": "response.create"}))


# ── Session transcript capture ────────────────────────────────────────────────

class SessionRecorder:
    def __init__(self, mode: str, target_lang: str | None = None):
        self.session_id = str(uuid.uuid4())
        self.mode = mode
        self.target_lang = target_lang
        self.started_at = time.time()
        self.transcript: list[dict] = []
        self.tool_calls: list[dict] = []
        self._model_map = {
            "voice": "gpt-realtime-2",
            "translate": "gpt-realtime-translate",
            "transcribe": "gpt-realtime-whisper",
        }

    def add_turn(self, role: str, text: str, audio_seconds: float = 0.0) -> None:
        self.transcript.append({"role": role, "text": text, "audio_seconds": audio_seconds})

    def add_tool_call(self, name: str, args: dict, result_summary: str) -> None:
        self.tool_calls.append({"name": name, "args": args, "result_summary": result_summary})

    def emit(self) -> None:
        elapsed = time.time() - self.started_at
        record = {
            "hermes_session_record": {
                "session_id": self.session_id,
                "modality": "voice",
                "model": self._model_map.get(self.mode, self.mode),
                "started_at": time.strftime(
                    "%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.started_at)
                ),
                "ended_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "duration_seconds": round(elapsed, 2),
                "transcript": self.transcript,
                "tool_calls": self.tool_calls,
            }
        }
        if self.target_lang:
            record["hermes_session_record"]["target_language"] = self.target_lang
        print(json.dumps(record), flush=True)


# ── Web routes ────────────────────────────────────────────────────────────────

async def serve_index(request: web.Request) -> web.FileResponse:
    return web.FileResponse(WEB_DIR / "index.html")


async def serve_config(request: web.Request) -> web.Response:
    args: argparse.Namespace = request.app["args"]
    return web.json_response({
        "mode": args.mode,
        "voice": args.voice,
        "reasoning": args.reasoning,
        "target_lang": args.target_lang,
        "auth_mode": args.auth_mode,
        "no_tools": args.no_tools,
    })


# ── App factory ───────────────────────────────────────────────────────────────

def make_app(args: argparse.Namespace, api_key: str) -> web.Application:
    app = web.Application()
    app["args"] = args
    app["api_key"] = api_key
    app["call_id"] = None
    app["recorder"] = SessionRecorder(args.mode, args.target_lang if args.mode == "translate" else None)
    # Stable hashed identifier — use session UUID as a proxy.
    app["safety_id"] = str(uuid.uuid5(uuid.NAMESPACE_DNS, api_key[:16]))

    app.router.add_get("/", serve_index)
    app.router.add_get("/config", serve_config)
    app.router.add_post("/sdp", proxy_sdp)
    app.router.add_get("/token", get_ephemeral_token)
    app.router.add_static("/static", WEB_DIR, show_index=False)
    return app


# ── Main ──────────────────────────────────────────────────────────────────────

async def main() -> None:
    args = parse_args()

    api_key = os.environ.get("OPENAI_API_KEY", "")
    if not api_key:
        print("[bridge] OPENAI_API_KEY not set — exiting.", file=sys.stderr)
        sys.exit(1)

    app = make_app(args, api_key)
    recorder: SessionRecorder = app["recorder"]

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", args.port)
    await site.start()
    print(f"[bridge] listening on http://localhost:{args.port}", flush=True)
    print(f"[bridge] mode={args.mode} auth={args.auth_mode}", file=sys.stderr)

    # Start the server-side tool relay in the background (voice mode only).
    relay_task = asyncio.create_task(run_tool_relay(app))

    try:
        # Run until interrupted.
        await asyncio.Event().wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        relay_task.cancel()
        await runner.cleanup()
        recorder.emit()
        print("[bridge] session ended", file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(main())
