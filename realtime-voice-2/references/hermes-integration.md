# Hermes Integration Reference

How this skill plugs into Hermes Agent's architecture.

## Skill placement

This is a community/optional skill, not a bundled one. Install via:

```bash
# Direct from a GitHub repo (if you publish it):
hermes skills install arananet/hermes-skills/realtime-voice-2

# Or from a tap you've added:
hermes skills tap add arananet/hermes-skills
hermes skills install arananet/hermes-skills/realtime-voice-2

# Or directly from a URL during development:
hermes skills install https://your-host/realtime-voice-2/SKILL.md
```

After install it lives at `~/.hermes/skills/realtime-voice-2/` and is
invokable via the `/realtime-voice-2` slash command in CLI and on any
gateway platform that runs slash commands.

## Environment variable flow

The skill declares `OPENAI_API_KEY` in `required_environment_variables`.
What happens on first load:

1. **Local CLI**: Hermes prompts the user for the key the first time the
   skill loads, stores it in `~/.hermes/.env`, and passes it through to
   the skill's script sandboxes automatically.
2. **Messaging gateway**: Hermes does NOT prompt for secrets in chat. It
   tells the user to run `hermes setup` or edit `~/.hermes/.env` locally,
   then retry. This is the security model from Hermes's docs — secrets
   never enter the message stream.
3. **Skill scripts**: When the skill runs `bridge.py`, the env var is
   passed through to the subprocess automatically because the skill
   declared it.

If you've already migrated from OpenClaw via `hermes claw migrate`, the
key may already be in the allowlisted migrated secrets (OpenAI is on
Hermes's import allowlist). Check with:

```bash
hermes doctor   # surfaces missing keys
```

## SOUL.md injection (voice agent personality)

Hermes's personality lives in `~/.hermes/SOUL.md` (per-profile, so for
`hermes -p coder` it's a different file). For voice mode this gets injected
as `session.instructions`:

```python
import os
from pathlib import Path

def load_hermes_personality() -> str:
    profile = os.environ.get("HERMES_PROFILE", "default")
    hermes_home = Path(
        os.environ.get("HERMES_HOME", Path.home() / ".hermes")
    )
    soul_path = hermes_home / "SOUL.md"
    if not soul_path.exists():
        return ""

    soul = soul_path.read_text()

    # Add voice-specific addenda
    voice_addenda = """

# Voice mode addenda
You are speaking to the user via live voice. Keep responses concise —
voice responses that would be normal length as text feel too long when
spoken. Use short preambles like "let me check" or "one moment" before
tool calls so the user knows you're working. When calling tools in
parallel, narrate what you're checking. If the user interrupts, stop
mid-sentence and respond to the new input.
"""
    return soul + voice_addenda
```

The user's profile / Honcho user model can also be appended here for
personalization. Pull it from the same place text Hermes does:

```python
from hermes.memory import get_user_profile  # hypothetical; check actual import
profile_summary = get_user_profile(user_id)
instructions = soul + voice_addenda + f"\n\nUser context:\n{profile_summary}"
```

Keep total instructions under ~4K tokens. The 128K context will hold more,
but instructions weight every turn — long ones get expensive.

## Tool gateway dispatch

Hermes runs a local tool gateway (the `gateway/` package). When a Hermes
session is active, the gateway exposes a local HTTP API. The bridge can
call it directly:

```python
import os
import aiohttp

HERMES_TOOL_GATEWAY = os.environ.get(
    "HERMES_TOOL_GATEWAY_URL",
    "http://127.0.0.1:8765",  # default; check actual default
)

async def dispatch_to_hermes(tool_name: str, tool_arguments: dict) -> dict:
    async with aiohttp.ClientSession() as session:
        async with session.post(
            f"{HERMES_TOOL_GATEWAY}/dispatch",
            json={
                "tool": tool_name,
                "arguments": tool_arguments,
                "session_id": os.environ["HERMES_SESSION_ID"],
            },
            headers={"Authorization": f"Bearer {os.environ['HERMES_GATEWAY_TOKEN']}"},
        ) as r:
            return await r.json()
```

NOTE: the exact gateway URL, port, and auth scheme depend on the Hermes
version. Check `hermes gateway --help` or the gateway docs for the current
endpoint. The skill script should fall back gracefully if the gateway is
unavailable (`--no-tools` mode) — the voice agent still works without
tools, just with reduced capability.

## Session record persistence

When the call ends, emit a structured JSON record to stdout. Hermes
captures stdout from skill scripts and routes records starting with
`hermes_session_record` into the FTS5 session store:

```python
print(json.dumps({
    "hermes_session_record": {
        "session_id": session_id,
        "modality": "voice",
        "model": "gpt-realtime-2",
        "started_at": start_iso,
        "ended_at": end_iso,
        "duration_seconds": elapsed,
        "transcript": [
            {"role": "user", "text": "...", "audio_seconds": 3.2},
            {"role": "assistant", "text": "...", "audio_seconds": 5.1, "preamble": "let me check"},
        ],
        "tool_calls": [
            {"name": "web_search", "args": {...}, "result_summary": "..."},
        ],
        "estimated_cost_usd": 0.42,
    }
}))
```

This becomes searchable via `/insights`, `/recall`, and the normal session
search Hermes provides. The user can later ask text Hermes "what did I
discuss on the call yesterday?" and Hermes will find it.

## Cron integration

The voice agent can schedule reminders by calling `hermes_dispatch` with
the cron tool. Example user utterance: "remind me tomorrow at 9am to
call Mike."

Expected dispatch:
```json
{
  "tool_name": "cron_schedule",
  "tool_arguments": {
    "when": "2026-05-14T09:00:00+02:00",
    "message": "Call Mike",
    "platform": "telegram"
  }
}
```

The model's instructions should hint that scheduling lives behind the cron
tool. Or rely on the description of `hermes_dispatch` to enumerate tools
and let the model find it.

## Multi-platform launch surfaces

The skill assumes a browser for WebRTC audio I/O. For other launch
surfaces:

| Surface | How the skill behaves |
|---|---|
| CLI (local terminal) | Bridge starts, prints `http://localhost:<port>`, user opens browser manually |
| Telegram/Discord/etc. | Skill responds with the URL and a brief instruction; user opens it on their phone or laptop |
| Daytona / Modal serverless backend | Bridge runs on the backend, tunnels its port via Daytona's HTTPS proxy, returns the tunnel URL to the user |
| Android Termux | Bridge runs; user opens browser on the same phone. Note Termux skipped the `[all]` voice extras — verify deps |

## Conflicts with existing voice features

Hermes already has:
- **Voice memo transcription** (turn-based, for WhatsApp/Telegram audio messages)
- **TTS** (likely ElevenLabs, since the key is on the OpenClaw migration allowlist)

This skill is additive. It does NOT replace those. Specifically:

- Voice memos arriving via messaging platforms continue to use the existing
  pipeline. Don't reroute them through `gpt-realtime-whisper` unless the user
  explicitly wants live-streaming behavior.
- TTS for text responses on messaging platforms continues to use whatever
  Hermes has configured (ElevenLabs etc.). This skill's TTS is the model's
  native speech output, which is fundamentally different (streaming, not
  utterance-based).

If the user wants to replace ElevenLabs TTS for messaging platforms with
GPT-Realtime-2 speech, that's a separate change in Hermes's voice config
— not in this skill.

## Sandbox passthrough

Because `OPENAI_API_KEY` is declared in `required_environment_variables`,
it's passed automatically to:
- `execute_code` Python sandboxes
- `terminal` shell invocations

This is what makes the `bridge.py` script work — Hermes injects the env
var before launching the script.

## Profile isolation

If the user runs multiple Hermes profiles (`hermes -p coder`,
`hermes -p personal`), each has its own `HERMES_HOME` and therefore its
own SOUL.md, config, and skill bundle manifest. The voice agent will use
the active profile's SOUL.md automatically.

## Security considerations

- The bridge binds to `127.0.0.1` only by default. Do not bind to `0.0.0.0`
  unless you understand the implications — the bridge has the API key.
- For exposing the bridge over the internet (e.g. to use voice from a
  phone over LTE), use a tunnel that adds auth (Cloudflare Tunnel + Access,
  Tailscale Funnel with auth, etc.). Never expose the raw port.
- Ephemeral tokens minted for the browser have 2-hour TTL. Mint them
  fresh per session — don't reuse.
- The `OpenAI-Safety-Identifier` should be a stable hashed user ID, set
  per Hermes user/profile. Don't use raw user identifiers.
