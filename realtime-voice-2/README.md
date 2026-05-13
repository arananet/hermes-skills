# realtime-voice-2 — Hermes Agent skill

Add OpenAI's Realtime API to [Hermes Agent](https://github.com/NousResearch/hermes-agent):

- **GPT-Realtime-2** — live voice agent with GPT-5-class reasoning, 128K context, full Hermes tool access
- **GPT-Realtime-Translate** — live speech translation, 70+ in / 13 out
- **GPT-Realtime-Whisper** — streaming transcription with controllable latency

## Install

```bash
# Direct URL (single-file install for testing):
hermes skills install https://raw.githubusercontent.com/arananet/hermes-skills/main/realtime-voice-2/SKILL.md

# From a tap (recommended for multi-file install with references):
hermes skills tap add arananet/hermes-skills
hermes skills install arananet/hermes-skills/realtime-voice-2
```

You'll be prompted for `OPENAI_API_KEY` on first load (must have Realtime
API access on the OpenAI org).

## Use

```
/realtime-voice-2 talk                   # voice conversation with Hermes
/realtime-voice-2 translate es           # be my Spanish interpreter
/realtime-voice-2 transcribe             # live captions
/realtime-voice-2 stop                   # tear down
```

Each mode starts a local bridge at `http://localhost:3737/` and opens the
web UI. Grant mic access, talk.

## What you get

| Feature | Voice agent | Translation | Transcription |
|---|---|---|---|
| Speech in | ✓ | ✓ | ✓ |
| Speech out | ✓ | ✓ | — |
| Hermes personality (SOUL.md) | ✓ | — | — |
| Hermes tool dispatch | ✓ | — | — |
| Saved to session history | ✓ | ✓ | ✓ |
| FTS5-searchable later | ✓ | ✓ | ✓ |

## See also

- `SKILL.md` — full skill spec
- `references/webrtc-flow.md` — SDP / multipart wire format
- `references/translation-config.md` — translation session details
- `references/transcription-config.md` — Whisper streaming knobs
- `references/tool-calling.md` — function tools, preambles, parallel calls
- `references/hermes-integration.md` — SOUL.md, tool gateway, session records

## License

MIT
