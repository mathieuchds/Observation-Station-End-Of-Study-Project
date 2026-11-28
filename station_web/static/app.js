"use strict";

const buttons = [...document.querySelectorAll("[data-direction]")];
const keys = {ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right"};
const byId = (id) => document.getElementById(id);
const number = new Intl.NumberFormat("fr-FR", {maximumFractionDigits: 1});
const volts = new Intl.NumberFormat("fr-FR", {minimumFractionDigits: 2, maximumFractionDigits: 2});
const forms = [...document.querySelectorAll("[data-action]")];
const maxBatch = 3;
const maxPending = 12;
let state = null;
let active = null;
let pollPending = false;
let requestVersion = 0;
let pending = [];
let held = null;
let feedbackError = null;

function angle(value) {
  if (value === null) return "—";
  return `${value > 0 ? "+" : ""}${number.format(value)}°`;
}

function canStep(direction) {
  if (!state || state.fault || (active && active.action !== "move") || state.limits[direction]) return false;
  return (direction === "left" || direction === "right" ? state.pan : state.tilt) !== null;
}

function render() {
  const connected = state !== null;
  const connection = byId("connection");
  connection.dataset.state = connected ? "online" : "offline";
  connection.lastChild.textContent = connected ? " Connectée" : " Hors connexion";
  byId("mode").hidden = state?.mode !== "simulation";
  const battery = state?.battery;
  const meter = byId("battery-meter");
  if (battery?.percent != null) meter.value = battery.percent;
  else meter.removeAttribute("value");
  byId("battery-percent").textContent = battery?.percent == null ? "—" : `${battery.percent} %`;
  byId("battery-voltage").textContent = battery?.voltage == null ? "— V" : `${volts.format(battery.voltage)} V`;
  const batteryLabel = byId("battery-status");
  batteryLabel.textContent = {normal: "Disponible", low: "Seuil atteint", unavailable: "Indisponible"}[battery?.status] ?? "Indisponible";
  batteryLabel.dataset.alert = battery?.status !== "normal";

  byId("pan-angle").textContent = angle(state?.pan ?? null);
  byId("tilt-angle").textContent = angle(state?.tilt ?? null);
  byId("pan-caption").textContent = state?.pan_measured == null ? "Position inconnue" : `Mesuré ${angle(state.pan_measured)}`;
  byId("tilt-caption").textContent = state?.tilt_real == null ? "Consigne verticale" : `Servo ${number.format(state.tilt_real)}°`;
  byId("tilt-center").placeholder = connected ? String(state.tilt_center) : "";
  const limits = state?.limits ?? {};
  const list = byId("limits");
  const warnings = Object.values(limits);
  if (connected && state.pan === null) warnings.push("Renseigner l’angle actuel de PAN.");
  const warningText = warnings.join("\n");
  if (list.dataset.warnings !== warningText) {
    list.dataset.warnings = warningText;
    list.replaceChildren(...warnings.map((warning) => {
      const item = document.createElement("li");
      item.textContent = warning;
      return item;
    }));
  }
  list.hidden = warnings.length === 0;

  for (const button of buttons) {
    const direction = button.dataset.direction;
    button.disabled = !canStep(direction);
    button.toggleAttribute("data-limit", Boolean(limits[direction]));
    button.classList.toggle("active", active?.payload.direction === direction);
    button.title = limits[direction] ?? "";
  }
  const locked = !connected || Boolean(active || state.busy || state.fault || pending.length);
  byId("reset").disabled = locked;
  for (const form of forms) {
    const disabled = locked || (form.dataset.axis === "pan" && state.pan === null);
    form.querySelector("input").disabled = disabled;
    form.querySelector("button").disabled = disabled;
  }
  const feedback = byId("feedback");
  feedback.dataset.alert = Boolean(feedbackError || state?.fault || !connected);
  feedback.textContent = !connected ? "Connexion à la station indisponible."
    : state.fault ? `${state.fault} ${state.message}`
    : active?.action === "reference-pan" ? "Enregistrement de PAN…"
    : active || state.busy ? "Commande en cours…" : feedbackError ?? state.message;
}

async function poll() {
  if (active || pollPending) return;
  const version = requestVersion;
  pollPending = true;
  try {
    const response = await fetch("/api/state", {signal: AbortSignal.timeout(3000)});
    if (!response.ok) throw new Error();
    const next = await response.json();
    if (version === requestVersion) state = next;
  } catch {
    if (version === requestVersion) state = null;
  } finally {
    pollPending = false;
    if (!state || state.fault) clearMoves();
    render();
    drainMoves();
  }
}

async function command(action, payload, batch = []) {
  active = {action, payload};
  feedbackError = null;
  requestVersion += 1;
  render();
  try {
    const response = await fetch(`/api/${action}`, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload),
    });
    const result = await response.json();
    if (response.status === 400) {
      feedbackError = result.error;
    } else if (response.status === 409) {
      state = {...result, busy: true};
      pending.unshift(...batch.filter((move) => !move.repeat || move.repeat === held));
      window.setTimeout(poll, 100);
    } else if (response.ok) {
      state = result;
    } else {
      throw new Error();
    }
  } catch {
    state = null;
  } finally {
    active = null;
    if (!state || state.fault) clearMoves();
    render();
    drainMoves();
  }
}

function drainMoves() {
  if (!state || state.fault || state.busy || active) return;
  while (pending.length && !canStep(pending[0].direction)) pending.shift();
  if (!pending.length) {
    render();
    return;
  }
  const direction = pending[0].direction;
  const batch = [];
  while (batch.length < maxBatch && pending[0]?.direction === direction) batch.push(pending.shift());
  command("move", {direction, steps: batch.length}, batch);
}

function enqueue(direction, repeat = null) {
  if (pending.length >= maxPending || !canStep(direction)) return;
  pending.push({direction, repeat});
  drainMoves();
}

function endHold(source) {
  if (!held || held.source !== source) return;
  clearTimeout(held.delay);
  clearInterval(held.timer);
  pending = pending.filter((move) => move.repeat !== held);
  held = null;
}

function clearMoves() {
  if (held) endHold(held.source);
  pending = [];
}

function startHold(source, direction) {
  if (!canStep(direction) || held?.source === source) return;
  if (held) endHold(held.source);
  const press = {source};
  held = press;
  enqueue(direction);
  const repeat = () => {
    if (pending.filter((move) => move.repeat === press).length < maxBatch) enqueue(direction, press);
  };
  press.delay = window.setTimeout(() => {
    repeat();
    press.timer = window.setInterval(repeat, 150);
  }, 320);
}

for (const button of buttons) {
  const direction = button.dataset.direction;
  button.addEventListener("pointerdown", (event) => {
    if (event.button !== 0 || !event.isPrimary) return;
    button.setPointerCapture(event.pointerId);
    startHold(event.pointerId, direction);
  });
  for (const event of ["pointerup", "pointercancel", "lostpointercapture"]) {
    button.addEventListener(event, (pointer) => endHold(pointer.pointerId));
  }
  button.addEventListener("click", (event) => {
    if (event.detail === 0) enqueue(direction);
  });
}

byId("reset").addEventListener("click", () => command("reset", {}));
for (const form of forms) {
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const input = form.querySelector("input");
    if (!input.disabled && input.checkValidity()) {
      command(form.dataset.action, {angle: input.valueAsNumber, axis: form.dataset.axis});
    }
  });
}
document.addEventListener("keydown", (event) => {
  if (!Object.hasOwn(keys, event.key) || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  if (event.target instanceof Element && event.target.closest("input, textarea, select, [contenteditable]")) return;
  event.preventDefault();
  if (!event.repeat) startHold(event.key, keys[event.key]);
});
document.addEventListener("keyup", (event) => endHold(event.key));
window.addEventListener("blur", clearMoves);
poll();
window.setInterval(poll, 1500);
