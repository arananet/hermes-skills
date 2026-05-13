/* Hermes realtime-voice-2 — browser client */

"use strict";

// ── State ────────────────────────────────────────────────────────────────────

let pc = null;          // RTCPeerConnection
let dc = null;          // RTCDataChannel (oai-events)
let localStream = null;
let serverConfig = {};  // loaded from /config
let toolCallCount = 0;
let startTime = null;
let durationTimer = null;

// WebSocket for translation / transcription modes
let translationWs = null;
let transcribeWs  = null;

// ── Utilities ─────────────────────────────────────────────────────────────────

function setDot(id, state) {
  const el = document.getElementById(id);
  el.className = "status-dot" + (state ? ` ${state}` : "");
}

function setStatus(id, text) {
  document.getElementById(id).textContent = text;
}

function appendTurn(boxId, role, text) {
  const box = document.getElementById(boxId);
  // Remove placeholder on first real content.
  const placeholder = box.querySelector("div[style]");
  if (placeholder) placeholder.remove();

  const div = document.createElement("div");
  div.className = `turn ${role}`;
  div.innerHTML = `<div class="turn-label">${role}</div><div class="turn-text"></div>`;
  div.querySelector(".turn-text").textContent = text;
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
  return div.querySelector(".turn-text");
}

function appendLiveText(boxId, text) {
  const box = document.getElementById(boxId);
  let live = box.querySelector(".live-caption");
  if (!live) {
    live = document.createElement("div");
    live.className = "live-caption";
    box.appendChild(live);
  }
  live.textContent = text;
  box.scrollTop = box.scrollHeight;
}

function commitLiveText(boxId, role) {
  const box = document.getElementById(boxId);
  const live = box.querySelector(".live-caption");
  if (!live || !live.textContent.trim()) return;
  const text = live.textContent;
  live.remove();
  appendTurn(boxId, role, text);
}

// ── Config ────────────────────────────────────────────────────────────────────

async function loadConfig() {
  try {
    const r = await fetch("/config");
    serverConfig = await r.json();
    document.getElementById("mode-badge").textContent = serverConfig.mode;
    // Pre-select the right tab based on server mode.
    const modeTab = document.querySelector(`[data-tab="${serverConfig.mode}"]`);
    if (modeTab) modeTab.click();
    // Pre-select target language.
    if (serverConfig.target_lang) {
      const sel = document.getElementById("target-lang");
      if (sel) sel.value = serverConfig.target_lang;
    }
  } catch (e) {
    console.warn("Could not load /config:", e);
  }
}

// ── Tab switching ─────────────────────────────────────────────────────────────

document.querySelectorAll(".tab-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
    document.querySelectorAll(".panel").forEach(p => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`panel-${btn.dataset.tab}`).classList.add("active");
  });
});

// ── Duration counter ──────────────────────────────────────────────────────────

function startDuration() {
  startTime = Date.now();
  durationTimer = setInterval(() => {
    const secs = Math.floor((Date.now() - startTime) / 1000);
    const m = Math.floor(secs / 60);
    const s = String(secs % 60).padStart(2, "0");
    const el = document.getElementById("voice-duration");
    if (el) el.textContent = `${m}:${s}`;
  }, 1000);
}

function stopDuration() {
  if (durationTimer) { clearInterval(durationTimer); durationTimer = null; }
}

// ── WebRTC helpers ────────────────────────────────────────────────────────────

async function getMic() {
  return navigator.mediaDevices.getUserMedia({ audio: true, video: false });
}

async function buildPeerConnection(stream) {
  const conn = new RTCPeerConnection();
  stream.getAudioTracks().forEach(t => conn.addTrack(t, stream));

  const audio = document.getElementById("remote-audio");
  conn.ontrack = e => { audio.srcObject = e.streams[0]; };

  return conn;
}

async function exchangeSDP(sdpOffer, mode) {
  const body = JSON.stringify({ sdp: sdpOffer });
  const r = await fetch("/sdp", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body,
  });
  if (!r.ok) {
    const err = await r.text();
    throw new Error(`SDP exchange failed (${r.status}): ${err}`);
  }
  return { sdp: await r.text(), callId: r.headers.get("X-Call-Id") };
}

// ── Voice Agent ───────────────────────────────────────────────────────────────

document.getElementById("voice-start").addEventListener("click", startVoice);
document.getElementById("voice-stop").addEventListener("click", stopVoice);

async function startVoice() {
  document.getElementById("voice-start").disabled = true;
  setDot("voice-dot", "connecting");
  setStatus("voice-status", "requesting mic…");

  try {
    localStream = await getMic();
    pc = await buildPeerConnection(localStream);

    // Data channel must be created before the offer.
    dc = pc.createDataChannel("oai-events");
    dc.addEventListener("message", onDataChannelMessage);
    dc.addEventListener("open", () => {
      setDot("voice-dot", "connected");
      setStatus("voice-status", "connected");
      startDuration();
    });
    dc.addEventListener("close", () => {
      setDot("voice-dot", "");
      setStatus("voice-status", "idle");
      stopDuration();
    });

    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);

    setStatus("voice-status", "connecting to OpenAI…");
    const { sdp: answerSdp } = await exchangeSDP(offer.sdp, "voice");

    await pc.setRemoteDescription({ type: "answer", sdp: answerSdp });

    document.getElementById("voice-stop").disabled = false;
  } catch (err) {
    console.error(err);
    setDot("voice-dot", "error");
    setStatus("voice-status", `error: ${err.message}`);
    document.getElementById("voice-start").disabled = false;
    cleanupVoice();
  }
}

function stopVoice() {
  cleanupVoice();
  setDot("voice-dot", "");
  setStatus("voice-status", "idle");
  document.getElementById("voice-start").disabled = false;
  document.getElementById("voice-stop").disabled = true;
  stopDuration();
}

function cleanupVoice() {
  if (dc) { try { dc.close(); } catch (_) {} dc = null; }
  if (pc) { try { pc.close(); } catch (_) {} pc = null; }
  if (localStream) {
    localStream.getTracks().forEach(t => t.stop());
    localStream = null;
  }
}

// ── Data channel event handling ───────────────────────────────────────────────

const _agentDelta = {};  // call_id → accumulated text

function onDataChannelMessage(evt) {
  let event;
  try { event = JSON.parse(evt.data); } catch (_) { return; }
  const type = event.type || "";

  // User speech transcript (partial)
  if (type === "conversation.item.input_audio_transcription.delta") {
    appendLiveText("voice-transcript", event.delta || "");
  }
  // User speech transcript (final)
  if (type === "conversation.item.input_audio_transcription.completed") {
    commitLiveText("voice-transcript", "user");
  }

  // Assistant response transcript (streaming)
  if (type === "response.output_audio_transcript.delta") {
    const callId = event.item_id || "agent";
    _agentDelta[callId] = (_agentDelta[callId] || "") + (event.delta || "");
    appendLiveText("voice-transcript", _agentDelta[callId]);
  }
  // Assistant turn complete
  if (type === "response.done") {
    Object.keys(_agentDelta).forEach(k => {
      if (_agentDelta[k]) commitLiveText("voice-transcript", "agent");
      delete _agentDelta[k];
    });
  }

  // Tool call fired
  if (type === "response.function_call_arguments.done") {
    toolCallCount++;
    const el = document.getElementById("voice-tool-count");
    if (el) el.textContent = `${toolCallCount} tool call${toolCallCount !== 1 ? "s" : ""}`;
  }

  // Interruption: user started speaking mid-response → clear live agent text.
  if (type === "input_audio_buffer.speech_started") {
    const box = document.getElementById("voice-transcript");
    const live = box.querySelector(".live-caption");
    if (live) live.remove();
    Object.keys(_agentDelta).forEach(k => delete _agentDelta[k]);
  }

  if (type === "error") {
    console.error("[oai-events] error:", event);
    setDot("voice-dot", "error");
    setStatus("voice-status", event.error?.message || "error");
  }
}

// ── Translation ───────────────────────────────────────────────────────────────

document.getElementById("translate-start").addEventListener("click", startTranslation);
document.getElementById("translate-stop").addEventListener("click", stopTranslation);

async function startTranslation() {
  const lang = document.getElementById("target-lang").value;
  document.getElementById("translate-start").disabled = true;
  setDot("translate-dot", "connecting");
  setStatus("translate-status", "requesting mic…");

  try {
    localStream = await getMic();
    pc = await buildPeerConnection(localStream);

    pc.ondatachannel = e => {
      const chan = e.channel;
      chan.addEventListener("open", () => {
        setDot("translate-dot", "connected");
        setStatus("translate-status", "connected");
      });
      chan.addEventListener("message", onTranslationEvent);
    };

    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);

    setStatus("translate-status", "connecting…");
    const { sdp: answerSdp } = await exchangeSDP(offer.sdp, "translate");
    await pc.setRemoteDescription({ type: "answer", sdp: answerSdp });

    document.getElementById("translate-stop").disabled = false;
  } catch (err) {
    console.error(err);
    setDot("translate-dot", "error");
    setStatus("translate-status", `error: ${err.message}`);
    document.getElementById("translate-start").disabled = false;
    cleanupVoice();
  }
}

function stopTranslation() {
  cleanupVoice();
  setDot("translate-dot", "");
  setStatus("translate-status", "idle");
  document.getElementById("translate-start").disabled = false;
  document.getElementById("translate-stop").disabled = true;
}

let _srcBuffer = "";
let _tgtBuffer = "";

function onTranslationEvent(evt) {
  let event;
  try { event = JSON.parse(evt.data); } catch (_) { return; }
  const type = event.type || "";

  if (type === "session.input_transcript.delta") {
    _srcBuffer += event.delta || "";
    appendLiveText("translate-source", _srcBuffer);
  }
  if (type === "session.output_transcript.delta") {
    _tgtBuffer += event.delta || "";
    appendLiveText("translate-target", _tgtBuffer);
  }
  if (type === "session.closed") {
    if (_srcBuffer) {
      commitLiveText("translate-source", "source");
      _srcBuffer = "";
    }
    if (_tgtBuffer) {
      commitLiveText("translate-target", "translation");
      _tgtBuffer = "";
    }
  }
}

// ── Transcription ─────────────────────────────────────────────────────────────

document.getElementById("transcribe-start").addEventListener("click", startTranscription);
document.getElementById("transcribe-stop").addEventListener("click", stopTranscription);
document.getElementById("transcribe-copy").addEventListener("click", () => {
  const box = document.getElementById("transcribe-box");
  navigator.clipboard.writeText(box.innerText).catch(console.error);
});

let _captionBuffer = "";
let audioCtx = null;
let scriptProc = null;

async function startTranscription() {
  document.getElementById("transcribe-start").disabled = true;
  setDot("transcribe-dot", "connecting");
  setStatus("transcribe-status", "requesting mic…");

  try {
    localStream = await getMic();
    pc = await buildPeerConnection(localStream);

    pc.ondatachannel = e => {
      const chan = e.channel;
      chan.addEventListener("open", () => {
        setDot("transcribe-dot", "connected");
        setStatus("transcribe-status", "listening…");
      });
      chan.addEventListener("message", onTranscribeEvent);
    };

    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);

    setStatus("transcribe-status", "connecting…");
    const { sdp: answerSdp } = await exchangeSDP(offer.sdp, "transcribe");
    await pc.setRemoteDescription({ type: "answer", sdp: answerSdp });

    document.getElementById("transcribe-stop").disabled = false;
  } catch (err) {
    console.error(err);
    setDot("transcribe-dot", "error");
    setStatus("transcribe-status", `error: ${err.message}`);
    document.getElementById("transcribe-start").disabled = false;
    cleanupVoice();
  }
}

function stopTranscription() {
  cleanupVoice();
  setDot("transcribe-dot", "");
  setStatus("transcribe-status", "idle");
  document.getElementById("transcribe-start").disabled = false;
  document.getElementById("transcribe-stop").disabled = true;
  _captionBuffer = "";
}

function onTranscribeEvent(evt) {
  let event;
  try { event = JSON.parse(evt.data); } catch (_) { return; }
  const type = event.type || "";

  if (type === "input_audio_buffer.speech_started") {
    setStatus("transcribe-status", "🎙 listening…");
  }
  if (type === "input_audio_buffer.speech_stopped") {
    setStatus("transcribe-status", "processing…");
  }
  if (type === "conversation.item.input_audio_transcription.delta") {
    _captionBuffer += event.delta || "";
    appendLiveText("transcribe-box", _captionBuffer);
  }
  if (type === "conversation.item.input_audio_transcription.completed") {
    const final = event.transcript || _captionBuffer;
    _captionBuffer = "";
    const box = document.getElementById("transcribe-box");
    const live = box.querySelector(".live-caption");
    if (live) live.remove();
    appendTurn("transcribe-box", "user", final);
    setStatus("transcribe-status", "listening…");
  }
  if (type === "error") {
    console.error("[transcribe] error:", event);
    setDot("transcribe-dot", "error");
    setStatus("transcribe-status", event.error?.message || "error");
  }
}

// ── Boot ──────────────────────────────────────────────────────────────────────

loadConfig();
