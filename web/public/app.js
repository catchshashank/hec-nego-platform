// Participant page. Vanilla JS on purpose: a contractor can replace it without touching
// the session service or the agent. Entry URL (from the Qualtrics end-of-survey redirect):
//   index.html?pid=<participant id>&ref=<Qualtrics ResponseID>
(() => {
  const api = window.NEGO_CONFIG.apiBase;
  const params = new URLSearchParams(location.search);
  const $ = (id) => document.getElementById(id);
  let session = null;
  let timer = null;
  let room = null; // LiveKit room while the call runs

  function show(name) {
    document.querySelectorAll("main > section").forEach((s) => (s.hidden = true));
    $(`screen-${name}`).hidden = false;
    logEvent("page_view", { screen: name });
  }

  function fail(msg) {
    $("error-text").textContent = msg;
    show("error");
  }

  async function call(method, path, body) {
    const r = await fetch(api + path, {
      method,
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
    if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
    return r.status === 204 ? null : r.json();
  }

  function logEvent(type, payload = {}) {
    if (!session) return;
    call("POST", `/v1/sessions/${session.id}/events`,
      { type, client_ts: new Date().toISOString(), payload }).catch(() => {});
  }

  function countdown(el, seconds, onDone) {
    clearInterval(timer);
    const end = Date.now() + seconds * 1000;
    const tick = () => {
      const left = Math.max(0, Math.round((end - Date.now()) / 1000));
      el.textContent = `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
      if (left === 0) { clearInterval(timer); onDone(); }
    };
    tick();
    timer = setInterval(tick, 500);
  }

  function elapsed(since) {
    return since ? (Date.now() - Date.parse(since)) / 1000 : 0;
  }

  function render() {
    const s = session;
    if (s.state === "created") return show("start");
    if (s.state === "briefing") {
      const b = s.brief;
      $("brief-role").textContent = b.role;
      $("brief-value").textContent = b.role === "buyer"
        ? `The most you can pay is ${b.private_value}. Try to buy for as little as possible.`
        : `The least you can accept is ${b.private_value}. Try to sell for as much as possible.`;
      $("brief-call-min").textContent = Math.round(b.call_seconds / 60);
      show("brief");
      return countdown($("prep-timer"), b.prep_seconds - elapsed(s.briefing_started_at), startCall);
    }
    if (s.state === "in_call") return startCall();
    if (s.state === "ended") return show("confirm");
    if (s.state === "completed") {
      show("done");
      if (s.completion_redirect_url) location.href = s.completion_redirect_url;
      return;
    }
    fail("This session has ended.");
  }

  async function startCall() {
    clearInterval(timer);
    const c = await call("POST", `/v1/sessions/${session.id}/call/start`);
    session = await call("GET", `/v1/sessions/${session.id}`);
    show("call");
    countdown($("call-timer"), c.call_seconds - elapsed(session.call_started_at), endCall);
    if (!c.media_token) {
      $("call-status").textContent = "Voice is not connected yet (development build).";
      return;
    }
    await joinRoom(c);
  }

  async function joinRoom(c) {
    const { Room, RoomEvent, Track } = window.LivekitClient;
    if (room) await room.disconnect();
    room = new Room({
      audioCaptureDefaults: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    room.on(RoomEvent.TrackSubscribed, (track) => {
      if (track.kind === Track.Kind.Audio) document.body.appendChild(track.attach());
    });
    room.on(RoomEvent.ActiveSpeakersChanged, (speakers) => {
      const me = room.localParticipant.identity;
      $("you-speaking").classList.toggle("speaking", speakers.some((p) => p.identity === me));
      $("agent-speaking").classList.toggle("speaking", speakers.some((p) => p.identity !== me));
    });
    room.on(RoomEvent.ParticipantConnected, () => {
      $("call-status").textContent = "Connected. Speak normally.";
      logEvent("agent_joined");
    });
    room.on(RoomEvent.Reconnecting, () => logEvent("media_reconnecting"));
    room.on(RoomEvent.Reconnected, () => logEvent("media_reconnected"));
    room.on(RoomEvent.Disconnected, (reason) => logEvent("media_disconnected", { reason }));
    $("call-status").textContent = "Connecting to the agent...";
    await room.connect(c.media_url, c.media_token);
    await room.localParticipant.setMicrophoneEnabled(true);
    await room.startAudio();
    logEvent("media_connected", { room: c.room_name });
    if (room.remoteParticipants.size > 0) $("call-status").textContent = "Connected. Speak normally.";
  }

  async function endCall() {
    clearInterval(timer);
    if (room) { await room.disconnect(); room = null; }
    session = await call("POST", `/v1/sessions/${session.id}/call/end`);
    render();
  }

  $("btn-begin").onclick = async () => {
    session = await call("POST", `/v1/sessions/${session.id}/begin`);
    render();
  };
  $("btn-call").onclick = () => startCall().catch((e) => fail(e.message));
  $("btn-mute").onclick = async () => {
    if (!room) return;
    const muted = room.localParticipant.isMicrophoneEnabled;
    await room.localParticipant.setMicrophoneEnabled(!muted);
    $("btn-mute").textContent = muted ? "Unmute" : "Mute";
    logEvent(muted ? "mute" : "unmute");
  };
  $("btn-end").onclick = () => endCall().catch((e) => fail(e.message));
  $("btn-confirm").onclick = async () => {
    const choice = document.querySelector("input[name=outcome]:checked");
    if (!choice) return;
    const body = { outcome: choice.value };
    if (choice.value === "deal") {
      body.price = Number($("confirm-price").value);
      if (!$("confirm-price").value) return;
    }
    session = await call("POST", `/v1/sessions/${session.id}/confirm`, body);
    render();
  };

  const pid = params.get("pid");
  if (!pid) return fail("This link is missing a participant ID. Please use the link from the survey.");
  call("POST", "/v1/sessions", { participant_id: pid, external_ref: params.get("ref") })
    .then((s) => { session = s; render(); })
    .catch((e) => fail(e.message));
})();
