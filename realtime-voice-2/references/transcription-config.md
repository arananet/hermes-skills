# Streaming Transcription Reference

Backing detail for `gpt-realtime-whisper` inside Hermes.

## When to use Whisper streaming vs alternatives

| Need | Use |
|---|---|
| Live captions / live notes as user talks | `gpt-realtime-whisper` (this) |
| Voice memos on messaging platforms (turn-based) | Hermes's existing voice-memo pipeline |
| Full-file transcription of an uploaded recording | `whisper-1` via `/v1/audio/transcriptions` |
| Voice agent that also stores transcripts | `gpt-realtime-2` with `audio.input.transcription.model: "gpt-realtime-whisper"` |
| Live translation with optional source transcript | `gpt-realtime-translate` (embeds Whisper for source transcripts) |

Don't use `gpt-realtime-whisper` for batch transcription or for voice memos
that arrive complete from WhatsApp/Telegram. Hermes's existing pipeline is
the right tool there — this skill is for **live** streaming only.

## Endpoint

The transcription session lives on the standard Realtime endpoint, configured
as a transcription-only session (no model response, no audio out):

```
wss://api.openai.com/v1/realtime?intent=transcription
```

## Session config

```json
{
  "type": "transcription_session.update",
  "session": {
    "input_audio_format": "pcm16",
    "input_audio_transcription": {
      "model": "gpt-realtime-whisper",
      "language": "en",
      "prompt": ""
    },
    "turn_detection": {
      "type": "server_vad",
      "threshold": 0.5,
      "prefix_padding_ms": 300,
      "silence_duration_ms": 500
    },
    "input_audio_noise_reduction": {
      "type": "near_field"
    }
  }
}
```

Notes:
- `language` is optional but helps accuracy when the source language is
  known and stable. Use ISO 639-1.
- `prompt` is a short hint about domain vocabulary, names, or jargon. Don't
  paste a transcript here — keep it under a sentence or two.
- `turn_detection.server_vad` is voice-activity detection; the values shown
  are reasonable defaults.
- `input_audio_noise_reduction`: `near_field` for headsets/laptops,
  `far_field` for room mics.

## Latency / quality tradeoff

`gpt-realtime-whisper` exposes a controllable latency knob via VAD timing.
Lower delay gives earlier partial deltas; higher delay gives better-
stabilized text.

Tune for your real conditions, not synthetic clips. For Hermes users this
means: test with whatever device the user actually uses (laptop mic, phone,
headset), in their actual environment (home office, café, car). A transcript
that's 95% fluent but mangles every account number or product name is
operationally unusable.

## Event types

| Event | Use |
|---|---|
| `input_audio_buffer.speech_started` | VAD detected speech (UI cue: "listening") |
| `input_audio_buffer.speech_stopped` | VAD detected end of speech |
| `conversation.item.input_audio_transcription.delta` | Partial transcript text (append-only) |
| `conversation.item.input_audio_transcription.completed` | Final transcript for a committed segment |
| `error` | Surface to UI and log |

The `.delta` events stream while the speaker is still talking. The
`.completed` event fires after VAD-detected end-of-utterance.

Concatenate deltas as-is — do not insert spaces.

## Sending audio (server side)

PCM16 mono at 24kHz, base64-encoded, appended to the buffer:

```python
ws.send(json.dumps({
    "type": "input_audio_buffer.append",
    "audio": base64_pcm16,
}))
```

If you have a continuous stream, append frames as they arrive. Don't batch
them — that destroys the latency benefit.

To force a commit without waiting for VAD:
```python
ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
```

## Hermes-specific patterns

### Live captions on a call
Run the transcribe mode alongside voice-agent mode. The bridge supports
this — open one session for the agent, a parallel one for captions. The
captions session gets the same mic input fanned out.

### Continuous listening for keyword triggers
Run transcribe mode with no UI, route deltas into a regex/keyword matcher,
trigger Hermes actions when the keyword fires. Pattern: "Hermes, schedule
a meeting at 3pm" → keyword "Hermes," triggers, full utterance dispatched
to text Hermes via the tool gateway.

### Meeting note generation
Transcribe a meeting live, dump deltas to a markdown file, run Hermes's
summarization tool over it at the end. Saves the model from re-listening
to the full audio.

## Cost

$0.017 per minute. Cheapest of the three Realtime models. Use this anywhere
you don't actually need reasoning or translation.
