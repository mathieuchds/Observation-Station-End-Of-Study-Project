"use strict";

const buttons = [...document.querySelectorAll("[data-direction]")];
const keys = {ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right"};
const byId = (id) => document.getElementById(id);
const number = new Intl.NumberFormat("fr-FR", {maximumFractionDigits: 1});
const volts = new Intl.NumberFormat("fr-FR", {minimumFractionDigits: 2, maximumFractionDigits: 2});
const forms = [...document.querySelectorAll("[data-action]")];
const motionForm = byId("motion-settings");
const motionFields = ["pan_speed", "tilt_speed"];
const maxBatch = 3;
const maxPending = 12;
let state = null;
let active = null;
let pollPending = false;
let requestVersion = 0;
let pending = [];
let held = null;
let feedbackError = null;
let visionReady = false;
let shownMotionSettings = null;
let savingMotion = false;

function angle(value) {
  if (value === null) return "—";
  return `${value > 0 ? "+" : ""}${number.format(value)}°`;
}

function canStep(direction) {
  if (!state || state.control_mode !== "manual" || state.fault || (active && active.action !== "move") || state.limits[direction]) return false;
  return (direction === "left" || direction === "right" ? state.pan : state.tilt) !== null;
}

function render() {
  const connected = state !== null;
  const connection = byId("connection");
  connection.dataset.state = connected ? "online" : "offline";
  connection.lastChild.textContent = connected ? " Connectée" : " Hors connexion";
  byId("mode").hidden = state?.mode !== "simulation";
  const vision = state?.vision;
  byId("vision-status").textContent = vision?.status ?? "Vision indisponible";
  const target = vision?.target;
  byId("vision-target").textContent = target
    ? `${target.class_name} · ${Math.round(target.confidence * 100)} %`
    : "Aucune cible";
  byId("vision-error").textContent = target
    ? `Erreur x ${number.format(target.error_x)} · y ${number.format(target.error_y)}`
    : "Erreur de centrage —";
  byId("capture-status").textContent = vision?.capture?.status ?? "En attente d’une cible centrée";
  for (const radio of document.querySelectorAll('[name="control-mode"]')) {
    radio.checked = radio.value === (state?.control_mode ?? "manual");
    radio.disabled = !connected || Boolean(active);
  }
  if (vision && !visionReady) initializeVision(vision);
  const motionSettings = state?.motion_settings;
  motionForm.querySelector("fieldset").disabled = !motionSettings || savingMotion;
  if (motionSettings && motionFields.some((name) => motionSettings[name] !== shownMotionSettings?.[name])) {
    for (const name of motionFields) motionForm.elements[name].value = motionSettings[name];
    shownMotionSettings = motionSettings;
  }
  const battery = state?.battery;
  const meter = byId("battery-meter");
  if (battery?.percent != null) meter.value = battery.percent;
  else meter.removeAttribute("value");
  byId("battery-percent").textContent = battery?.percent == null ? "—" : `${battery.percent} %`;
  byId("battery-voltage").textContent = battery?.voltage == null ? "— V" : `${volts.format(battery.voltage)} V`;
  const batteryLabel = byId("battery-status");
  const batteryStatus = {normal: "Disponible", low: "Seuil atteint", unavailable: "Indisponible"}[battery?.status] ?? "Indisponible";
  const protectionDisabled = battery?.protection === false;
  batteryLabel.textContent = protectionDisabled ? `${batteryStatus} · Protection désactivée` : batteryStatus;
  batteryLabel.dataset.alert = protectionDisabled || battery?.status !== "normal";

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
  const locked = !connected || state.control_mode !== "manual" || Boolean(active || state.busy || state.fault || pending.length);
  byId("reset").disabled = locked;
  byId("emergency-stop").disabled = !connected || Boolean(state?.fault);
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

function initializeVision(vision) {
  const common = new Set(vision.common_species.map(String));
  for (const [id, name] of Object.entries(vision.species)) {
    const container = byId(common.has(id) ? "species-common" : "species-other");
    const label = document.createElement("label");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.name = "class";
    input.value = id;
    label.append(input, document.createTextNode(name));
    container.append(label);
  }
  const settings = vision.settings;
  const selected = new Set(settings.classes.split(","));
  for (const input of document.querySelectorAll('[name="class"]')) input.checked = selected.has(input.value);
  const form = byId("vision-settings");
  for (const name of ["confidence", "priority", "yolo_fps", "image_size", "smooth", "switch_margin",
    "field_of_view", "crop_percent", "photo_count", "photo_interval"]) {
    form.elements[name].value = settings[name];
  }
  form.elements.moving_only.checked = settings.moving_only;
  visionReady = true;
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
byId("emergency-stop").addEventListener("click", async () => {
  clearMoves();
  feedbackError = null;
  requestVersion += 1;
  byId("emergency-stop").disabled = true;
  try {
    const response = await fetch("/api/emergency-stop", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: "{}",
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error ?? "Arrêt d’urgence non confirmé.");
    state = result;
  } catch (error) {
    feedbackError = `${error.message} Couper physiquement l’alimentation des moteurs.`;
  }
  render();
});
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
for (const radio of document.querySelectorAll('[name="control-mode"]')) {
  radio.addEventListener("change", () => {
    if (radio.checked) {
      clearMoves();
      command("mode", {mode: radio.value});
    }
  });
}
byId("vision-settings").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const classes = [...form.querySelectorAll('[name="class"]:checked')].map((input) => input.value).join(",");
  const feedback = byId("vision-feedback");
  if (!classes) {
    feedback.textContent = "Sélectionner au moins un sujet.";
    feedback.dataset.alert = "true";
    return;
  }
  const payload = {classes, priority: form.elements.priority.value,
    confidence: form.elements.confidence.valueAsNumber,
    yolo_fps: form.elements.yolo_fps.valueAsNumber,
    image_size: form.elements.image_size.valueAsNumber,
    smooth: form.elements.smooth.valueAsNumber,
    switch_margin: form.elements.switch_margin.valueAsNumber,
    field_of_view: form.elements.field_of_view.valueAsNumber,
    crop_percent: form.elements.crop_percent.valueAsNumber,
    photo_count: form.elements.photo_count.valueAsNumber,
    photo_interval: form.elements.photo_interval.valueAsNumber,
    moving_only: form.elements.moving_only.checked};
  try {
    const response = await fetch("/api/vision-settings", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error ?? "Réglages refusés.");
    state = result;
    feedback.textContent = "Paramètres de vision appliqués.";
    feedback.dataset.alert = "false";
    render();
  } catch (error) {
    feedback.textContent = error.message;
    feedback.dataset.alert = "true";
  }
});
motionForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const payload = Object.fromEntries(motionFields.map((name) => [name, motionForm.elements[name].valueAsNumber]));
  const feedback = byId("motion-feedback");
  savingMotion = true;
  render();
  try {
    const response = await fetch("/api/motion-settings", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error ?? "Réglages refusés.");
    requestVersion += 1;
    if (state) state = {...state, motion_settings: result.motion_settings};
    feedback.textContent = "Réglages de mouvement appliqués.";
  } catch (error) {
    feedback.textContent = error.message;
  } finally {
    savingMotion = false;
    render();
  }
});
poll();
window.setInterval(poll, 1500);
