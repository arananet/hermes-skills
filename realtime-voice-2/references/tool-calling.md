# Tool Calling, Preambles, and Event Taxonomy

Backing detail for `gpt-realtime-2` agent behavior in Hermes.

## Hermes tool dispatch — the wrapper pattern

Hermes has 40+ tools. Registering every one in `session.tools` would burn
significant token budget on the session config. Instead, register one
dispatcher function:

```python
session_config["tools"] = [{
    "type": "function",
    "name": "hermes_dispatch",
    "description": (
        "Call any Hermes tool by name. The available tools are: "
        + ", ".join(available_tool_names) +
        ". Use this for any action that requires accessing files, web, "
        "memory, scheduling, or external services."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "tool_name": {
                "type": "string",
                "enum": available_tool_names,
            },
            "tool_arguments": {
                "type": "object",
                "description": "Arguments object for the tool",
            },
        },
        "required": ["tool_name", "tool_arguments"],
    },
}]
```

Inside the bridge, when this dispatcher fires, route to Hermes's tool
gateway HTTP API at `http://localhost:$HERMES_TOOL_GATEWAY_PORT/dispatch`.

If a specific tool is high-frequency and benefits from a typed schema (the
model sometimes hallucinates argument shapes for the generic dispatcher),
register that one explicitly **in addition to** the dispatcher.

## Handling a tool call

The model emits these events when calling a tool:

1. `response.function_call_arguments.delta` — streaming arguments (usually ignore)
2. `response.function_call_arguments.done` — full call ready

Payload of `.done`:
```json
{
  "type": "response.function_call_arguments.done",
  "call_id": "call_abc",
  "name": "hermes_dispatch",
  "arguments": "{\"tool_name\":\"web_search\",\"tool_arguments\":{\"query\":\"weather Barcelona\"}}"
}
```

Parse `arguments` as JSON, dispatch to Hermes's tool gateway, then submit
the result:

```python
result = await dispatch_to_hermes(args["tool_name"], args["tool_arguments"])

await dc_send(json.dumps({
    "type": "conversation.item.create",
    "item": {
        "type": "function_call_output",
        "call_id": event["call_id"],
        "output": json.dumps(result),
    },
}))
await dc_send(json.dumps({"type": "response.create"}))
```

The second event triggers the model to continue speaking with the tool
result incorporated.

## Preambles

Preambles are short phrases the model says BEFORE the real response, so
users know something's happening during reasoning or tool calls: "let me
check that," "one moment," "looking that up now."

Enable via session instructions:

```
You are speaking to the user via live voice. Keep responses concise.
Before calling tools or doing multi-step reasoning, say a short preamble
like "let me check that" or "one moment". Keep preambles under 5 words.
When narrating parallel tool calls, say what you're checking — e.g.
"checking your calendar and your email".
```

Preambles matter because gpt-realtime-2 with `reasoning.effort: "medium"`
or higher takes 1-3s before the first audio frame. Without a preamble the
user thinks the agent froze.

## Reasoning effort

```json
{ "reasoning": { "effort": "low" } }
```

Options: `minimal` | `low` | `medium` | `high` | `xhigh`

| Effort | Latency | When to use |
|---|---|---|
| minimal | fastest | trivial Q&A, simple commands |
| low | ~1-2s TTFA | default for production voice agents |
| medium | ~2-3s TTFA | multi-step reasoning, ambiguous requests |
| high | ~3-5s TTFA | complex analysis, requires planning |
| xhigh | ~5-10s TTFA | benchmark/eval scenarios, not production voice |

Start at `low`. Raise only when you see specific reasoning failures, and
add preambles before doing so. Don't ship a voice agent at `high` without
preambles — it sounds broken even when working.

In Hermes config: `realtime_voice_2.reasoning_effort` defaults to `low`.
The user can adjust via `hermes config set realtime_voice_2.reasoning_effort medium`.

## Parallel tool calls

The model can call multiple tools at once. Handle this:

```python
pending_calls = {}

async def handle_event(event):
    if event["type"] == "response.function_call_arguments.done":
        call_id = event["call_id"]
        pending_calls[call_id] = True
        # Dispatch immediately — don't wait for siblings
        asyncio.create_task(dispatch_tool(call_id, event))

async def dispatch_tool(call_id, event):
    args = json.loads(event["arguments"])
    result = await dispatch_to_hermes(args["tool_name"], args["tool_arguments"])
    await dc_send(json.dumps({
        "type": "conversation.item.create",
        "item": {
            "type": "function_call_output",
            "call_id": call_id,
            "output": json.dumps(result),
        },
    }))
    del pending_calls[call_id]
    # Only after all pending calls return:
    if not pending_calls:
        await dc_send(json.dumps({"type": "response.create"}))
```

Encourage parallel calls in the instructions when relevant: "When checking
multiple things at once, fire the calls in parallel and say what you're
doing — e.g. 'checking your calendar and your inbox.'"

## Useful event taxonomy

| Event | What it means |
|---|---|
| `session.created` | Session is up; config confirmed |
| `session.updated` | Your `session.update` was accepted |
| `input_audio_buffer.speech_started` | VAD detected user speech |
| `input_audio_buffer.speech_stopped` | VAD detected end of speech |
| `conversation.item.input_audio_transcription.delta` | Streaming transcript of user speech |
| `response.created` | Model started generating |
| `response.output_audio.delta` | Audio frame (base64 PCM if WebSocket) |
| `response.output_audio_transcript.delta` | What the model is saying (streaming text) |
| `response.function_call_arguments.delta` | Tool call args streaming in |
| `response.function_call_arguments.done` | Tool call ready to dispatch |
| `response.done` | Turn complete |
| `error` | Always handle, always log |

For WebRTC, audio frames are handled by the peer connection, not the data
channel — you'll mostly see transcript, tool, and lifecycle events on the
data channel.

## Interruption handling

If the user speaks while the model is talking, the model receives the
interruption automatically via the peer connection. To handle gracefully:

- The model's `response.done` will arrive with truncation info
- You'll see fresh `input_audio_buffer.speech_started`
- The next `response.created` is the model's response to the interruption

In the UI, stop displaying the old model transcript when speech_started
fires mid-response.

## Image input

`gpt-realtime-2` supports image input. Send via:

```python
await dc_send(json.dumps({
    "type": "conversation.item.create",
    "item": {
        "type": "message",
        "role": "user",
        "content": [
            {"type": "input_image", "image_url": "data:image/jpeg;base64,..."},
            {"type": "input_text", "text": "What's in this image?"},
        ],
    },
}))
await dc_send(json.dumps({"type": "response.create"}))
```

Useful for Hermes "show me what's on screen" workflows — paired with screen
capture or webcam streams from the UI.
