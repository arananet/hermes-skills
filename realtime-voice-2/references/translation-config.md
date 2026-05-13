# Translation Session Reference

Backing detail for `gpt-realtime-translate` inside Hermes.

## Endpoint

```
wss://api.openai.com/v1/realtime/translations?model=gpt-realtime-translate
```

Also reachable over WebRTC for browser media — POST SDP to
`/v1/realtime/calls` with `session.type = "translation"`.

## Session config (full shape)

```json
{
  "type": "session.update",
  "session": {
    "audio": {
      "input": {
        "transcription": {
          "model": "gpt-realtime-whisper",
          "language": "en"
        },
        "noise_reduction": { "type": "near_field" }
      },
      "output": {
        "language": "es"
      }
    }
  }
}
```

Translation sessions do NOT support:
- `instructions` / system prompts (interpretation-only model)
- `voice` selection (dynamic voice adaptation follows the source speaker)
- `tools` (no function calling — this means **no Hermes tool dispatch in translation mode**)
- `response.create` (no assistant lifecycle)

The Hermes bridge silently strips these fields if you accidentally pass
them in translation mode.

## Language support

- **Input**: 70+ auto-detected. You usually don't need to set
  `audio.input.transcription.language` — leave it for auto-detect unless you
  have noisy audio in a known source language.
- **Output**: 13 fixed languages. Use ISO 639-1 codes. Confirm the current
  list against the OpenAI docs before shipping — the list expands over time.

If source and target language match, the model may emit silence. The
Hermes bridge surfaces this in the UI as a "same language detected" hint
and offers original-audio passthrough.

## Event types (translation-specific)

| Event | Payload | Use |
|---|---|---|
| `session.input_transcript.delta` | `{ delta, elapsed_ms }` | Source-language transcript fragment (append-only) |
| `session.output_transcript.delta` | `{ delta, elapsed_ms }` | Translated transcript fragment |
| `session.output_audio.delta` | `{ delta (b64 PCM), elapsed_ms, sample_rate, channels, encoding }` | Translated audio frame |
| `session.closed` | — | Session ended |

`elapsed_ms` advances in 200ms increments and multiple deltas can share the
same value. Treat it as alignment metadata, not as a unique key.

## Audio I/O patterns

### Browser via WebRTC
Audio in: add a microphone track to the peer connection. Audio out: model
audio comes back as a remote track (`pc.ontrack`). The browser plays it
natively — no PCM resampling needed.

### Server via WebSocket (for Hermes gateway use)
Send audio in:
```python
ws.send(json.dumps({
    "type": "input_audio_buffer.append",
    "audio": base64_pcm16,  # 24kHz mono PCM16, base64-encoded
}))
```

Receive translated audio via `session.output_audio.delta` events. Decode
the base64 PCM16 frames and pipe them to your output device or back into
Hermes's voice-memo-out path.

## Hermes-specific patterns

### "Be my interpreter" mode (one-way)
User speaks English, Hermes speaks back the translation in Spanish.
Standard one-session-one-direction flow.

### Bridge two messaging platform users
A on Telegram (English), B on WhatsApp (Spanish). The gateway needs two
translation sessions:
- Session A→B: A's transcribed voice memo → translate to ES → TTS for B
- Session B→A: B's voice → translate to EN → TTS for A

This is heavier than the live-call case. For live calls between two
participants on the same physical call, open both sessions in parallel and
mux audio per direction.

### Meeting interpretation
One source speaker, multiple listeners in different languages: one session
per target language, all reading the same source audio stream.

## Saving translated transcripts to Hermes session history

The bridge captures both `input_transcript` and `output_transcript` deltas
and writes a structured record at session end:

```json
{
  "modality": "voice",
  "model": "gpt-realtime-translate",
  "source_language": "en",
  "target_language": "es",
  "source_transcript": "Full English transcript...",
  "target_transcript": "Full Spanish transcript...",
  "duration_seconds": 423.7
}
```

This goes through Hermes's normal session record path and becomes FTS5-
searchable — useful for "what did I say in Spanish to Mike last week?"

## Production checklist

- One session per output language
- Render both source and target transcripts when useful
- Expose controls: original audio toggle, translated audio toggle, captions,
  mute, volume
- Surface session states: connecting, delayed, reconnecting, unavailable
- Track latency separately from translation quality — they're independent
  failure modes
- Add original-audio passthrough for same-language segments
