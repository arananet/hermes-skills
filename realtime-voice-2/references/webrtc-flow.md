# WebRTC Flow Reference

Detail backing the voice-agent and translation WebRTC paths.

## The unified-interface endpoint

GA endpoint: `POST https://api.openai.com/v1/realtime/calls`

This single call:
1. Establishes the WebRTC session (returns answer SDP)
2. Initializes the Realtime session with the model and config you passed

In the beta API these were two separate steps (POST SDP, then `session.update`
over the data channel). In GA they're merged. You can still update the session
later over the data channel — initial config just doesn't require it.

## Multipart body — exact shape

The body MUST be `multipart/form-data` with two named text fields:

```
------BOUNDARY
Content-Disposition: form-data; name="sdp"
Content-Type: application/sdp

v=0
o=- ...
[full SDP offer here]
------BOUNDARY
Content-Disposition: form-data; name="session"
Content-Type: application/json

{"type":"realtime","model":"gpt-realtime-2","audio":{"output":{"voice":"marin"}}}
------BOUNDARY--
```

In Python use `aiohttp.FormData`:

```python
fd = aiohttp.FormData()
fd.add_field("sdp", sdp_offer, content_type="application/sdp")
fd.add_field("session", json.dumps(session_config), content_type="application/json")
```

Or with `requests`:

```python
files = {
    "sdp": (None, sdp_offer, "application/sdp"),
    "session": (None, json.dumps(session_config), "application/json"),
}
r = requests.post(url, files=files, headers={"Authorization": f"Bearer {key}"})
```

Do NOT hand-roll the boundary — user-supplied SDP can contain `\r\n` plus
the boundary string and corrupt the framing.

## Headers

```
Authorization: Bearer <OPENAI_API_KEY or ephemeral_token>
OpenAI-Safety-Identifier: <hashed-stable-user-id>
```

The `Content-Type` header is set automatically by `FormData` (with the
boundary parameter). Do not override it.

## Response

- Status 200 (or 201 in some paths)
- Body: answer SDP as `application/sdp`
- Header: `Location: /v1/realtime/calls/rtc_xxxxx` — extract the call ID if
  you want to attach a server-side WebSocket to the same session for tool
  injection or webhook fan-out

## Server-side WebSocket attachment

For agents that need server-side tool execution (instead of doing it in the
browser data channel), open a WebSocket to the same call ID:

```python
import websockets
call_id = sdp_response.headers["Location"].split("/")[-1]
async with websockets.connect(
    f"wss://api.openai.com/v1/realtime?call_id={call_id}",
    extra_headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
) as ws:
    ...
```

This lets the server see all events and inject tool results back into the
session while the browser keeps doing audio I/O over WebRTC. Use this
pattern when wiring into Hermes's tool gateway from outside the browser.

## Ephemeral tokens (when to use them)

Two options for browser auth:

| Approach | TTL | Where the key lives | When to use |
|---|---|---|---|
| Direct API key via Hermes bridge | 30 min session | Bridge process | Short interactions |
| Ephemeral token | 2 hr | Issued by bridge, sent to browser | Long calls |

Ephemeral token endpoint:
```
POST https://api.openai.com/v1/realtime/client_secrets
```

For most Hermes use cases the bridge-proxy pattern is simpler. Switch to
ephemeral mode with `bridge.py --auth-mode ephemeral` when you need long
sessions or are exposing the bridge over the internet.

## SDP details

The browser-generated SDP offer should include:
- One audio m-line (Opus at 48kHz/2ch — standard WebRTC default)
- One application m-line for the data channel (`oai-events`)

To add video input (so the model can "see"), call
`pc.addTrack(videoTrack, mediaStream)` before generating the offer. The server
will return an answer SDP that accepts H.264. The model can then receive
frames as part of the same session — useful for "show me what you're
looking at" workflows.

## Debugging

- `chrome://webrtc-internals` — see ICE candidates, DTLS state, codec choice
- If `pc.iceConnectionState` stalls at `checking`, the server's answer SDP
  ICE candidates probably failed. Check the SDP returned by the bridge.
- Empty 400 → `?model=` was appended to the URL. The model belongs in the
  `session` JSON.
- 401 → API key wrong or ephemeral token expired
- 403 → safety identifier rejected, or region/quota issue, or Realtime API
  not enabled on the org
