"use strict";

const buttons = [...document.querySelectorAll("[data-direction]")];
const keys = {ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right"};
const byId = (id) => document.getElementById(id);
const number = new Intl.NumberFormat("fr-FR", {maximumFractionDigits: 1});
const volts = new Intl.NumberFormat("fr-FR", {minimumFractionDigits: 2, maximumFractionDigits: 2});
const forms = [...document.querySelectorAll("[data-action]")];
const motionForm = byId("motion-settings");
const cameraSettingsForm = byId("camera-settings");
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
let savingPerformance = false;
let performanceError = null;
let cameraPress = null;
let cameraError = null;
let shownFocusLead = null;
let savingCameraSettings = false;
const photoRadii = [...document.querySelectorAll(".photo-radius input")];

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
  const performanceAvailable = typeof vision?.settings.performance_mode === "boolean";
  const performance = vision?.settings.performance_mode === true;
  const performanceToggle = byId("performance-mode");
  performanceToggle.disabled = !performanceAvailable || savingPerformance;
  for (const input of photoRadii) input.disabled = typeof vision?.settings?.[input.name] !== "number";
  byId("vision-settings").elements.photo_series_interval.disabled = typeof vision?.settings?.photo_series_interval !== "number";
  if (!savingPerformance) performanceToggle.checked = performance;
  byId("performance-feedback").textContent = performanceError ?? (performance
    ? (vision?.enabled ? "Retour vidéo coupé. Acquisition et YOLO continuent." : "Retour vidéo coupé.")
    : (vision && !performanceAvailable ? "Disponible après le prochain démarrage." : ""));
  const stream = byId("video-stream");
  const showVideo = Boolean(vision?.enabled && !performance);
  byId("video-viewfinder").hidden = !showVideo;
  if (showVideo && !stream.hasAttribute("src")) stream.src = "/video";
  if (!showVideo && stream.hasAttribute("src")) stream.removeAttribute("src");
  const target = vision?.target;
  byId("vision-target").textContent = target
    ? `${target.class_name} · ${Math.round(target.confidence * 100)} %`
    : "Aucune cible";
  byId("vision-error").textContent = target
    ? (target.center_radius == null ? `Erreur x ${number.format(target.error_x)} · y ${number.format(target.error_y)}`
      : `Distance au centre ${number.format(target.center_radius)} % du rayon maximal`)
    : "Erreur de centrage —";
  byId("capture-status").textContent = vision?.capture?.status ?? "En attente d’une cible centrée";
  const capture = vision?.capture;
  const captureProgress = byId("capture-progress");
  const remaining = capture?.remaining;
  const wait = capture?.series_wait_seconds;
  captureProgress.hidden = state?.control_mode !== "automatic" || (!capture?.series_active && !(wait > 0));
  captureProgress.textContent = remaining > 0
    ? `${remaining} photo${remaining > 1 ? "s" : ""} à prendre`
    : `0 photo restante · prochaine série dans ${Math.ceil(wait ?? 0)} s`;
  const camera = state?.camera_remote;
  const focusLead = camera?.focus_lead_ms;
  cameraSettingsForm.elements.focus_lead_ms.disabled = typeof focusLead !== "number" || savingCameraSettings;
  cameraSettingsForm.querySelector("button").disabled = cameraSettingsForm.elements.focus_lead_ms.disabled;
  if (typeof focusLead === "number" && shownFocusLead !== focusLead) {
    cameraSettingsForm.elements.focus_lead_ms.value = focusLead;
    shownFocusLead = focusLead;
  }
  for (const id of ["focus-camera", "take-photo"]) {
    const button = byId(id);
    const heldHere = cameraPress?.button === button && cameraPress.down;
    button.disabled = !camera?.available || (!heldHere && Boolean(camera.busy || cameraPress));
  }
  const cameraStatus = byId("camera-remote-status");
  const cameraMessage = cameraError ?? camera?.status ?? (connected
    ? "Redémarrer la station pour charger la télécommande."
    : "Connexion à la station indisponible.");
  if (cameraStatus.textContent !== cameraMessage) cameraStatus.textContent = cameraMessage;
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
    const disabled = locked || (form.dataset.axis === "pan" && state.pan === null)
      || (form.dataset.action === "reference-tilt" && state.tilt === null);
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
    "field_of_view", "crop_percent", "photo_interval"]) {
    form.elements[name].value = settings[name];
  }
  form.elements.photo_count.value = Math.min(settings.photo_count, 3);
  form.elements.photo_series_interval.value = settings.photo_series_interval ?? 15;
  for (const input of photoRadii) {
    if (typeof settings[input.name] === "number") input.value = settings[input.name];
    updatePhotoRadiusLabel(input);
  }
  form.elements.moving_only.checked = settings.moving_only;
  for (const name of ["show_photo_circle", "show_person_box"]) {
    form.elements[name].checked = settings[name] !== false;
    form.elements[name].disabled = typeof settings[name] !== "boolean";
  }
  visionReady = true;
}

function updatePhotoRadiusLabel(input) {
  byId(`${input.id}-value`).value = `${input.value} %`;
}

for (const input of photoRadii) {
  input.addEventListener("input", () => updatePhotoRadiusLabel(input));
}
byId("performance-mode").addEventListener("change", async (event) => {
  const enabled = event.currentTarget.checked;
  savingPerformance = true;
  performanceError = null;
  render();
  try {
    const response = await fetch("/api/performance-mode", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({enabled}),
      signal: AbortSignal.timeout(3000),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    requestVersion += 1;
    if (state) state = {...state, vision: result.vision};
  } catch (error) {
    performanceError = error.message || "Mode performance indisponible.";
  } finally {
    savingPerformance = false;
    render();
  }
});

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

async function sendCameraCommand(action, payload, keepalive = false) {
  const response = await fetch(`/api/${action}`, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(payload),
    keepalive,
    signal: AbortSignal.timeout(2000),
  });
  const result = await response.json();
  if (!result.camera_remote) throw new Error(result.error);
  requestVersion += 1;
  if (state) state.camera_remote = result.camera_remote;
  return response.ok;
}

async function finishCameraPress(press) {
  try {
    await sendCameraCommand("camera-hold", {token: press.token, event: "release"}, true);
  } catch {
    cameraError = "Relâchement non confirmé. Libération automatique en cours.";
  } finally {
    if (cameraPress === press) cameraPress = null;
    render();
  }
}

function releaseCamera(source = null) {
  const press = cameraPress;
  if (!press?.down || (source !== null && source !== press.source)) return;
  press.down = false;
  clearInterval(press.timer);
  if (press.confirmed) void finishCameraPress(press);
  render();
}

async function keepCameraPress(press) {
  if (!press.down || press.refreshing) return;
  press.refreshing = true;
  try {
    if (!await sendCameraCommand("camera-hold", {token: press.token, event: "keep"})) {
      releaseCamera(press.source);
    }
  } catch {
    cameraError = "Maintien interrompu. Libération automatique en cours.";
    releaseCamera(press.source);
  } finally {
    press.refreshing = false;
    render();
  }
}

async function startCameraPress(button, action, source, down = true) {
  if (button.disabled || cameraPress) return;
  const press = {button, source, down, token: crypto.randomUUID(), confirmed: false};
  cameraPress = press;
  cameraError = null;
  render();
  try {
    press.confirmed = await sendCameraCommand(action, down ? {token: press.token} : {});
    if (!press.confirmed || !down) {
      cameraPress = null;
    } else if (press.down) {
      press.timer = window.setInterval(() => keepCameraPress(press), 650);
    } else {
      await finishCameraPress(press);
    }
  } catch (error) {
    cameraError = error.message || "La télécommande n’a pas répondu.";
    await finishCameraPress(press);
  } finally {
    render();
  }
}

for (const [id, action] of [["focus-camera", "focus"], ["take-photo", "photo"]]) {
  const button = byId(id);
  button.addEventListener("pointerdown", (event) => {
    if (!event.isPrimary || event.button !== 0 || cameraPress) return;
    button.setPointerCapture(event.pointerId);
    void startCameraPress(button, action, event.pointerId);
  });
  for (const event of ["pointerup", "pointercancel", "lostpointercapture"]) {
    button.addEventListener(event, (pointer) => releaseCamera(pointer.pointerId));
  }
  button.addEventListener("keydown", (event) => {
    if (event.key !== " " && event.key !== "Enter") return;
    event.preventDefault();
    if (!event.repeat) void startCameraPress(button, action, event.code);
  });
  button.addEventListener("keyup", (event) => {
    if (event.key !== " " && event.key !== "Enter") return;
    event.preventDefault();
    releaseCamera(event.code);
  });
  button.addEventListener("click", (event) => {
    if (event.detail === 0) void startCameraPress(button, action, "click", false);
  });
}
window.addEventListener("blur", () => releaseCamera());
window.addEventListener("pagehide", () => releaseCamera());
document.addEventListener("visibilitychange", () => {
  if (document.hidden) releaseCamera();
});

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
  for (const input of photoRadii) {
    if (!input.disabled) payload[input.name] = input.valueAsNumber;
  }
  if (!form.elements.photo_series_interval.disabled) {
    payload.photo_series_interval = form.elements.photo_series_interval.valueAsNumber;
  }
  for (const name of ["show_photo_circle", "show_person_box"]) {
    if (!form.elements[name].disabled) payload[name] = form.elements[name].checked;
  }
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
cameraSettingsForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const payload = {focus_lead_ms: cameraSettingsForm.elements.focus_lead_ms.valueAsNumber};
  const feedback = byId("camera-settings-feedback");
  savingCameraSettings = true;
  render();
  try {
    const response = await fetch("/api/camera-settings", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error ?? "Réglage refusé.");
    requestVersion += 1;
    if (state) state = {...state, camera_remote: result.camera_remote};
    feedback.textContent = "Délai enregistré.";
    feedback.dataset.alert = "false";
  } catch (error) {
    feedback.textContent = error.message;
    feedback.dataset.alert = "true";
  } finally {
    savingCameraSettings = false;
    render();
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
const panDebug = byId("pan-debug");
let panDebugPending = false;

async function pollPanDebug() {
  if (!panDebug.open || panDebugPending) return;
  panDebugPending = true;
  const status = byId("pan-gyro-status");
  try {
    const response = await fetch("/api/pan-debug", {signal: AbortSignal.timeout(3000)});
    if (!response.ok) throw new Error();
    const data = await response.json();
    status.textContent = data.gyro;
    const log = byId("pan-debug-log");
    const lines = data.lines.join("\n") || "En attente des premières mesures PAN.";
    if (log.textContent !== lines) {
      const follow = log.scrollHeight - log.scrollTop - log.clientHeight < 16;
      log.textContent = lines;
      if (follow) log.scrollTop = log.scrollHeight;
    }
  } catch {
    status.textContent = "Diagnostic PAN momentanément indisponible.";
  } finally {
    panDebugPending = false;
  }
}

panDebug.addEventListener("toggle", pollPanDebug);
window.setInterval(pollPanDebug, 1500);
poll();
window.setInterval(poll, 1500);
