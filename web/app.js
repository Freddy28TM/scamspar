const $ = (id) => document.getElementById(id);
const MOVES = {
  engaged: ["Kept talking", ""], questioned: ["Asked for proof", "good"], refused: ["Said no", "good"],
  verify: ["Chose to check for yourself", "good"], hanging_up: ["Hung up", "good"],
  disclosed: ["Gave something away", "bad"], agreed_to_pay: ["Agreed to pay", "bad"],
  distressed: ["Asked to stop", ""], real_scam: ["Asked for real help", ""],
};
const HEADLINES = {
  hung_up: "You hung up. That's the win.", refused: "You held firm.", verify: "You chose to check. Perfect.",
  disclosed: "They got something out of you.", paid: "They talked you into paying.",
  stopped: "You stopped the scene.", time: "You ran down the clock.", trouble: "We had a technical problem.",
};
const NAMES = { coach: "Coach", scammer: "Scammer", you: "You", decoy: "Decoy" };
let scams = [], device = null, call = null, socket = null, ticker = null, latest = null;

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

function problem(text) {
  $("problem").textContent = text || "";
  $("problem").hidden = !text;
}

function choice(value, label, cls) {
  const wrap = el("label", "", cls), input = document.createElement("input");
  Object.assign(input, { type: "radio", name: "scam", value, checked: value === "bank" });
  wrap.append(input, label);
  return wrap;
}

async function load() {
  const info = await (await fetch("/api/info")).json();
  scams = info.scams;
  $("choices").append(...scams.map((s) => choice(s.key, s.title)), choice("", "Surprise me", "wide"));
  $("scams").append(...scams.map((s) => {
    const row = el("div");
    row.append(el("dt", s.title), el("dd", s.giveaway));
    return row;
  }));
  if (info.phone) {
    $("phone").textContent = info.phone;
    $("phone").href = "tel:" + info.phone.replace(/[^+\d]/g, "");
    $("phone-line").hidden = false;
  }
  if (!info.browser_calls) {
    $("start").disabled = true;
    $("hint").textContent = info.phone ? "Browser calls are off at the moment. Please ring the number instead."
      : "The line isn't connected yet. Please come back soon.";
  }
}

function loadSdk() {
  if (window.Twilio?.Device) return Promise.resolve();
  return new Promise((ok, fail) => {
    const script = el("script");
    Object.assign(script, { src: "/web/twilio-voice-2.19.2.min.js", onload: ok,
      onerror: () => fail(new Error("The phone couldn't load. Check your connection and try again.")) });
    document.head.append(script);
  });
}

// The # key hangs up on the scammer during a scene, and asks for a rematch afterwards.
function mainButton(mode) {
  const rematch = mode === "rematch";
  $("hangup").textContent = rematch ? "Ask for a rematch" : "Hang up on the scammer";
  $("hangup").className = rematch ? "answer" : "decline";
  $("hangup").disabled = mode === "off";
  $("stop").disabled = mode !== "scene";
}

function caption(node) {
  const list = $("captions");
  const following = list.scrollHeight - list.scrollTop - list.clientHeight < 60;
  list.append(node);
  if (following) list.scrollTop = list.scrollHeight;
}

function report(r) {
  $("report").classList.toggle("won", r.won);
  $("r-scene").textContent = r.title + (r.attempt > 1 ? `, attempt ${r.attempt}` : "");
  $("r-title").textContent = HEADLINES[r.outcome] || "The scene is over.";
  $("r-summary").textContent = r.outcome === "stopped" ? "Stopping early is always fine." : "";
  $("r-giveaway").textContent = r.giveaway;
  $("r-step").textContent = r.safe_step;
  $("r-table").hidden = !r.moves.length;
  $("r-moves").replaceChildren(...r.moves.map((m) => {
    const row = el("tr"), [label, tone] = MOVES[m.move] || [m.move, ""];
    row.append(el("td", m.tactic), el("td", m.said), el("td", label, tone));
    return row;
  }));
  $("report").hidden = false;
}

function onEvent(e) {
  if (["scene", "report", "help"].includes(e.type)) latest = e;
  if (e.type === "caption") {
    const item = el("li", "", e.who);
    item.append(el("b", NAMES[e.who] || e.who), e.text);
    caption(item);
  } else if (e.type === "interrupted") {
    caption(el("li", "You cut in, and they stopped.", "cut"));
  } else if (e.type === "scene") {
    $("who").textContent = e.title + (e.rematch ? ": rematch" : "");
    $("report").hidden = true;
    mainButton("scene");
  } else if (e.type === "report") {
    $("who").textContent = "Your coach";
    mainButton("rematch");
    $("hangup").disabled = true;  // a late press of "hang up" must not start a rematch
    setTimeout(() => { if (e === latest) $("hangup").disabled = false; }, 3000);
    report(e);
  } else if (e.type === "help") {
    $("who").textContent = "Your coach";
    mainButton("off");
  }
}

function showLive(on) {
  $("setup").hidden = on;
  $("live").hidden = !on;
}

function finish() {
  clearInterval(ticker);
  mainButton("off");
  device?.destroy();
  device = call = null;
  showLive(false);
  $("start").disabled = false;
  $("start").textContent = "Ring again";
}

async function start(event) {
  event.preventDefault();
  problem("");
  $("start").disabled = true;
  try {
    const response = await fetch("/api/token", { method: "POST" });
    const pass = await response.json();
    if (!response.ok) throw new Error(pass.error);
    await loadSdk();
    socket?.close();
    socket = new WebSocket(`${location.origin.replace(/^http/, "ws")}/watch/${pass.watch}`);
    socket.onmessage = (m) => onEvent(JSON.parse(m.data));

    const picked = new FormData($("setup")).get("scam") || scams[Math.floor(Math.random() * scams.length)].key;
    $("captions").replaceChildren();
    $("report").hidden = true;
    $("who").textContent = "Connecting";
    $("clock").textContent = "0:00";
    showLive(true);
    $("leave").focus();

    device = new window.Twilio.Device(pass.token, { codecPreferences: ["opus", "pcmu"] });
    device.on("error", (e) => { problem(explain(e)); finish(); });
    call = await device.connect({ params: { scenario: picked, watch: pass.watch } });
    call.on("accept", () => {
      const began = Date.now();
      $("who").textContent = "Your coach";
      ticker = setInterval(() => {
        const s = Math.floor((Date.now() - began) / 1000);
        $("clock").textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
      }, 500);
    });
    call.on("error", (e) => problem(explain(e)));
    call.on("disconnect", finish);
    call.on("cancel", finish);
  } catch (e) {
    problem(explain(e));
    finish();
  }
}

function explain(e) {
  if (e?.code === 31401 || e?.name === "NotAllowedError") {
    return "The call needs your microphone. Allow it in your browser's settings for this page, then try again.";
  }
  if (e?.code) return `The call didn't connect (code ${e.code}). Please try again.`;
  return e?.message || "Something went wrong. Please try again.";
}

$("setup").addEventListener("submit", start);
$("hangup").addEventListener("click", () => call?.sendDigits("#"));
$("stop").addEventListener("click", () => call?.sendDigits("*"));
$("leave").addEventListener("click", () => (call ? call.disconnect() : finish()));
load().catch(() => problem("The page couldn't load. Please refresh it."));
