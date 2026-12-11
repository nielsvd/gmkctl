import {
  DEFAULT_MAX_FRAMES,
  DEFAULT_PRODUCT_ID,
  DEFAULT_VENDOR_ID,
  DISPLAY_HEIGHT,
  DISPLAY_WIDTH,
  FACTORY_DEFAULT_CONFIG,
  GMKKeyboard,
  LED_COLORS,
  LED_MODES,
  MockTransport,
  PRESETS,
  UNDERGLOW_EFFECTS,
  VENDOR_USAGE_PAGE,
  WebHIDTransport,
  applyConfigChanges,
  encodeRgbaToRgb565,
  truncateSlotFrames,
} from "./protocol.js";

const HUE_SWATCHES = [
  ["#ff0000", [255, 0, 0]],
  ["#ff8000", [255, 128, 0]],
  ["#ffff00", [255, 255, 0]],
  ["#00ff00", [0, 255, 0]],
  ["#00ffff", [0, 255, 255]],
  ["#0000ff", [0, 0, 255]],
  ["#8000ff", [128, 0, 255]],
  ["#ffffff", [255, 255, 255]],
];

const LED_SWATCH_HEX = [
  "#e53935",
  "#fb8c00",
  "#fdd835",
  "#43a047",
  "#00acc1",
  "#1e88e5",
  "#8e24aa",
  "#eeeeee",
  "#22262f",
];

let mode = "webhid"; // "webhid" | "bridge" | "demo"
let transport = null;
let keyboard = null;
let bridgeDevice = null;
let currentConfig = null;
let ledColor = 0;
let ugRgb = { red: 255, green: 255, blue: 255 };
let opChain = Promise.resolve();
const files = { 0: null, 1: null };

let toastTimer = null;
function toast(msg, kind = "ok") {
  const el = document.getElementById("status-bar");
  el.textContent = msg;
  el.className = kind;
  el.style.display = "block";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    el.style.display = "none";
  }, 3500);
}

function serialize(fn) {
  const run = opChain.then(fn, fn);
  opChain = run.catch(() => {});
  return run;
}

function rgbToHex(r, g, b) {
  return (
    "#" +
    [r, g, b]
      .map((v) => Math.max(0, Math.min(255, v)).toString(16).padStart(2, "0"))
      .join("")
  );
}

function hexToRgb(hex) {
  const m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex);
  return m
    ? { red: parseInt(m[1], 16), green: parseInt(m[2], 16), blue: parseInt(m[3], 16) }
    : { red: 255, green: 255, blue: 255 };
}

function bytesToBase64(bytes) {
  let binary = "";
  const chunk = 8192;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

async function fileToBase64(file) {
  return bytesToBase64(new Uint8Array(await file.arrayBuffer()));
}

function renderFrameToCanvas(source, width, height, fit) {
  const canvas = document.createElement("canvas");
  canvas.width = DISPLAY_WIDTH;
  canvas.height = DISPLAY_HEIGHT;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  ctx.fillStyle = "#000000";
  ctx.fillRect(0, 0, DISPLAY_WIDTH, DISPLAY_HEIGHT);

  if (fit === "stretch") {
    ctx.drawImage(source, 0, 0, DISPLAY_WIDTH, DISPLAY_HEIGHT);
  } else {
    const scale =
      fit === "contain"
        ? Math.min(DISPLAY_WIDTH / width, DISPLAY_HEIGHT / height)
        : Math.max(DISPLAY_WIDTH / width, DISPLAY_HEIGHT / height);
    const drawW = width * scale;
    const drawH = height * scale;
    const dx = (DISPLAY_WIDTH - drawW) / 2;
    const dy = (DISPLAY_HEIGHT - drawH) / 2;
    ctx.drawImage(source, dx, dy, drawW, drawH);
  }
  return ctx.getImageData(0, 0, DISPLAY_WIDTH, DISPLAY_HEIGHT).data;
}

function isAnimatedFile(file) {
  return (
    file.type === "image/gif" ||
    file.type === "image/webp" ||
    file.name.toLowerCase().endsWith(".gif")
  );
}

async function decodeFileToFrames(file, fit) {
  if (isAnimatedFile(file) && typeof window.ImageDecoder === "function") {
    try {
      const buf = await file.arrayBuffer();
      const type = file.type || "image/gif";
      const decoder = new window.ImageDecoder({ data: buf, type });
      await decoder.tracks.ready;
      const count = decoder.tracks.selectedTrack?.frameCount || 1;
      const frames = [];
      for (let i = 0; i < count; i++) {
        const { image } = await decoder.decode({ frameIndex: i });
        try {
          const rgba = renderFrameToCanvas(image, image.displayWidth, image.displayHeight, fit);
          frames.push(encodeRgbaToRgb565(rgba));
        } finally {
          image.close();
        }
      }
      decoder.close();
      if (frames.length > 0) return frames;
    } catch {
      // Fall through to single-frame createImageBitmap below
    }
  }

  const bitmap = await createImageBitmap(file);
  try {
    const rgba = renderFrameToCanvas(bitmap, bitmap.width, bitmap.height, fit);
    return [encodeRgbaToRgb565(rgba)];
  } finally {
    bitmap.close();
  }
}

// ---------------------------------------------------------------------------
// Local HTTP bridge client (used when served by `gmkctl.py web` in Firefox,
// Safari, Chrome, or Edge)
// ---------------------------------------------------------------------------

function getVidPidStrings() {
  const vid = (document.getElementById("filter-vid").value || "320f").trim();
  const pid = (document.getElementById("filter-pid").value || "5055").trim();
  return { vid, pid };
}

async function bridgeApi(path, body = null) {
  const opts =
    body === null
      ? { method: "GET", cache: "no-store" }
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ...getVidPidStrings(), ...body }),
        };
  const res = await fetch(path, opts);
  const data = await res.json();
  if (!res.ok || data.error) {
    throw new Error(data.error || `HTTP ${res.status}`);
  }
  return data;
}

class LocalBridgeClient {
  async status() {
    const { vid, pid } = getVidPidStrings();
    const qs = new URLSearchParams({ vid, pid });
    return bridgeApi(`/api/status?${qs}`);
  }

  async readConfig() {
    const data = await this.status();
    if (!data.connected) {
      throw new Error(data.deviceError || "Keyboard not connected");
    }
    bridgeDevice = data.device;
    return data.config;
  }

  async updateConfig(changes) {
    const data = await bridgeApi("/api/lighting", changes);
    return data.config;
  }

  async applyPreset(name) {
    const data = await bridgeApi("/api/preset", { name });
    return data.config;
  }

  async setSlot(slot) {
    const data = await bridgeApi("/api/slot", { slot });
    return data.config;
  }

  async syncTime() {
    const data = await bridgeApi("/api/timesync", {});
    return data.config;
  }

  async reset() {
    const data = await bridgeApi("/api/reset", {});
    return data.config;
  }

  async _withProgressPolling(fn, onProgress) {
    let timer = null;
    if (onProgress) {
      timer = setInterval(async () => {
        try {
          const p = await bridgeApi("/api/upload-progress");
          if (p.total > 0) onProgress(p.sent, p.total);
        } catch {}
      }, 150);
    }
    try {
      return await fn();
    } finally {
      if (timer) clearInterval(timer);
    }
  }

  async uploadFrames({ slot0Frames = null, slot1Frames = null, frameDuration, onProgress = null }) {
    const payload = {
      slot0FramesB64: slot0Frames ? slot0Frames.map(bytesToBase64) : null,
      slot1FramesB64: slot1Frames ? slot1Frames.map(bytesToBase64) : null,
      frameDuration,
    };
    return this._withProgressPolling(
      () => bridgeApi("/api/upload-frames", payload),
      onProgress
    );
  }

  async uploadRawFiles({ slot0File = null, slot1File = null, fit = "cover", frameDuration, onProgress = null }) {
    const payload = {
      slot0B64: slot0File ? await fileToBase64(slot0File) : null,
      slot1B64: slot1File ? await fileToBase64(slot1File) : null,
      fit,
      frameDuration,
    };
    return this._withProgressPolling(
      () => bridgeApi("/api/upload", payload),
      onProgress
    );
  }
}

// ---------------------------------------------------------------------------
// UI wiring
// ---------------------------------------------------------------------------

function populateControls() {
  const effSel = document.getElementById("ug-effect");
  effSel.innerHTML = UNDERGLOW_EFFECTS.map(
    (name, i) => `<option value="${i}">${i}: ${name}</option>`
  ).join("");

  const ledSel = document.getElementById("led-mode");
  ledSel.innerHTML = LED_MODES.map(
    (name, i) => `<option value="${i}">${i}: ${name}</option>`
  ).join("");

  const presetBox = document.getElementById("preset-buttons");
  presetBox.innerHTML = Object.entries(PRESETS)
    .map(
      ([name, info]) =>
        `<button class="btn" data-preset="${name}" title="${info.description}">${name}</button>`
    )
    .join("");
  presetBox.querySelectorAll("[data-preset]").forEach((btn) => {
    btn.addEventListener("click", () => applyPreset(btn.dataset.preset));
  });

  const ugBox = document.getElementById("ug-swatches");
  ugBox.innerHTML =
    HUE_SWATCHES.map(
      ([hex], i) =>
        `<button class="swatch" data-ug-swatch="${i}" style="background:${hex}"></button>`
    ).join("") + `<input type="color" id="ug-color-input" value="#ffffff" title="Custom color">`;

  ugBox.querySelectorAll("[data-ug-swatch]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const [r, g, b] = HUE_SWATCHES[Number(btn.dataset.ugSwatch)][1];
      ugRgb = { red: r, green: g, blue: b };
      document.getElementById("ug-color-input").value = rgbToHex(r, g, b);
      highlightSwatches();
    });
  });

  document.getElementById("ug-color-input").addEventListener("input", (e) => {
    ugRgb = hexToRgb(e.target.value);
    highlightSwatches();
  });

  const ledBox = document.getElementById("led-swatches");
  ledBox.innerHTML = LED_COLORS.map(
    (name, i) =>
      `<button class="swatch" data-led-color="${i}" title="${name}" style="background:${LED_SWATCH_HEX[i] || "#444"};${i === 8 ? "border:1px dashed #666;" : ""}"></button>`
  ).join("");
  ledBox.querySelectorAll("[data-led-color]").forEach((btn) => {
    btn.addEventListener("click", () => {
      ledColor = Number(btn.dataset.ledColor);
      highlightSwatches();
    });
  });
}

function highlightSwatches() {
  const hex = rgbToHex(ugRgb.red, ugRgb.green, ugRgb.blue);
  document.querySelectorAll("[data-ug-swatch]").forEach((btn) => {
    const swHex = HUE_SWATCHES[Number(btn.dataset.ugSwatch)][0];
    btn.classList.toggle("active", swHex === hex);
  });
  document.querySelectorAll("[data-led-color]").forEach((btn) => {
    btn.classList.toggle("active", Number(btn.dataset.ledColor) === ledColor);
  });
}

function activeDeviceInfo() {
  if (mode === "bridge") return bridgeDevice;
  return transport ? transport.info : null;
}

function isConnected() {
  if (mode === "bridge") return Boolean(keyboard && bridgeDevice);
  return Boolean(keyboard);
}

function updateConnectionUI() {
  const connected = isConnected();
  document.getElementById("dev-dot").classList.toggle("ok", connected);
  const label = document.getElementById("dev-label");
  const connectBtn = document.getElementById("connect-btn");

  if (mode === "bridge") {
    if (connected) {
      label.textContent = `${bridgeDevice.product} (${bridgeDevice.backend})`;
    } else {
      label.textContent = "Not connected (local bridge)";
    }
    connectBtn.textContent = "Reconnect";
  } else if (connected) {
    const info = transport.info;
    label.textContent = `${info.product} (${info.vendorId}:${info.productId})`;
    connectBtn.textContent = "Disconnect";
  } else {
    label.textContent = "Not connected";
    connectBtn.textContent = "Connect Keyboard";
  }
  updateActionButtons();
}

function updateActionButtons() {
  const connected = isConnected();
  document.getElementById("upload-btn").disabled = !connected || (!files[0] && !files[1]);
  document.getElementById("apply-lighting-btn").disabled = !connected;
  document.getElementById("reload-config-btn").disabled = !connected;
  document.getElementById("sync-time-btn").disabled = !connected;
  document.getElementById("refresh-status-btn").disabled = mode !== "bridge" && !connected;
  document.getElementById("reset-btn").disabled = !connected;
}

function syncFormFromConfig() {
  if (!currentConfig) return;
  const ug = currentConfig.underglow;
  const led = currentConfig.led;
  document.getElementById("ug-effect").value = ug.effect;
  document.getElementById("ug-brightness").value = ug.brightness;
  document.getElementById("ug-brightness-val").textContent = ug.brightness;
  document.getElementById("ug-speed").value = ug.speed;
  document.getElementById("ug-speed-val").textContent = ug.speed;
  document.getElementById("ug-rainbow").checked = Boolean(ug.rainbow);
  document.getElementById("ug-orientation").checked = Boolean(ug.orientation);
  ugRgb = { ...ug.hue };
  document.getElementById("ug-color-input").value = rgbToHex(ugRgb.red, ugRgb.green, ugRgb.blue);

  document.getElementById("led-mode").value = led.mode;
  document.getElementById("led-saturation").value = led.saturation;
  document.getElementById("led-saturation-val").textContent = led.saturation;
  document.getElementById("led-rainbow").checked = Boolean(led.rainbow);
  ledColor = led.color;
  document.getElementById("winlock").checked = Boolean(currentConfig.winlock);
  highlightSwatches();

  document.querySelectorAll("#display-slot-seg button").forEach((btn) => {
    btn.classList.toggle("active", Number(btn.dataset.slot) === currentConfig.showImage);
  });

  if (currentConfig.time) {
    const t = currentConfig.time;
    const pad = (n) => String(n).padStart(2, "0");
    document.getElementById("kbd-time-readout").textContent =
      `Keyboard clock: ${t.year}-${pad(t.month)}-${pad(t.day)} ${pad(t.hour)}:${pad(t.minute)}:${pad(t.second)}`;
  }
  document.getElementById("status-json").textContent = JSON.stringify(
    { mode, device: activeDeviceInfo(), config: currentConfig },
    null,
    2
  );
}

async function attachTransport(newTransport, opts = {}) {
  if (transport) {
    try {
      await transport.close();
    } catch {}
  }
  transport = newTransport;
  await transport.open();
  keyboard = new GMKKeyboard(transport, opts);
  updateConnectionUI();
  await reloadConfig();
}

async function disconnect() {
  if (transport) {
    try {
      await transport.close();
    } catch {}
  }
  transport = null;
  keyboard = null;
  bridgeDevice = null;
  currentConfig = null;
  document.getElementById("status-json").textContent = "Not connected.";
  document.getElementById("kbd-time-readout").textContent = "";
  updateConnectionUI();
}

function getFilterFromInputs() {
  const { vid, pid } = getVidPidStrings();
  return {
    vendorId: parseInt(vid, 16) || DEFAULT_VENDOR_ID,
    productId: parseInt(pid, 16) || DEFAULT_PRODUCT_ID,
    usagePage: VENDOR_USAGE_PAGE,
  };
}

async function connectWebHID() {
  if (!("hid" in navigator)) {
    toast("Use `python3 gmkctl.py web --open` locally for Firefox and Safari.", "err");
    return;
  }
  try {
    const filter = getFilterFromInputs();
    const picked = await navigator.hid.requestDevice({ filters: [filter] });
    if (!picked || picked.length === 0) return;
    mode = "webhid";
    await attachTransport(new WebHIDTransport(picked[0]));
    toast(`Connected to ${transport.info.product}`);
  } catch (e) {
    toast(e.message, "err");
  }
}

async function refreshBridge(showToastOnFail = false) {
  const client = keyboard instanceof LocalBridgeClient ? keyboard : new LocalBridgeClient();
  const data = await client.status();
  if (!data.bridge) return false;
  mode = "bridge";
  keyboard = client;
  if (data.connected) {
    bridgeDevice = data.device;
    currentConfig = data.config;
    updateConnectionUI();
    syncFormFromConfig();
  } else {
    bridgeDevice = null;
    currentConfig = null;
    updateConnectionUI();
    document.getElementById("status-json").textContent = data.deviceError || "Keyboard not detected.";
    if (showToastOnFail) toast(data.deviceError || "Keyboard not detected", "err");
  }
  return true;
}

async function tryDetectLocalBridge() {
  try {
    const client = new LocalBridgeClient();
    const data = await client.status();
    if (!data || !data.bridge) return false;
    mode = "bridge";
    keyboard = client;
    if (data.connected) {
      bridgeDevice = data.device;
      currentConfig = data.config;
      updateConnectionUI();
      syncFormFromConfig();
    } else {
      bridgeDevice = null;
      currentConfig = null;
      updateConnectionUI();
      document.getElementById("status-json").textContent = data.deviceError || "Keyboard not detected.";
    }
    return true;
  } catch {
    return false;
  }
}

async function connectDemo() {
  mode = "demo";
  const mock = new MockTransport(
    applyConfigChanges(FACTORY_DEFAULT_CONFIG, {
      underglow: {
        effect: 5,
        brightness: 6,
        speed: 4,
        orientation: 1,
        rainbow: 0,
        hue: { red: 0, green: 200, blue: 255 },
      },
      led: { mode: 3, saturation: 6, rainbow: 0, color: 4 },
      showImage: 0,
      slot0Frames: 1,
      slot1Frames: 1,
      time: true,
    })
  );
  await attachTransport(mock, { commitDelayMs: 0 });
}

async function reloadConfig() {
  if (mode === "bridge") {
    return serialize(async () => {
      try {
        await refreshBridge(true);
      } catch (e) {
        toast(e.message, "err");
      }
    });
  }
  if (!keyboard) return;
  return serialize(async () => {
    try {
      currentConfig = await keyboard.readConfig();
      syncFormFromConfig();
    } catch (e) {
      toast(e.message, "err");
    }
  });
}

async function applyPreset(name) {
  if (!isConnected()) {
    toast("Connect a keyboard first.", "err");
    return;
  }
  return serialize(async () => {
    try {
      currentConfig =
        mode === "bridge"
          ? await keyboard.applyPreset(name)
          : await keyboard.updateConfig(PRESETS[name].config);
      syncFormFromConfig();
      toast(`Applied preset "${name}"`);
    } catch (e) {
      toast(e.message, "err");
    }
  });
}

// Navigation with URL hash support
function selectTab(name) {
  const target = document.getElementById("tab-" + name);
  if (!target) return;
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t === target));
}

document.querySelectorAll("nav button").forEach((btn) => {
  btn.addEventListener("click", () => {
    selectTab(btn.dataset.tab);
    history.replaceState(null, "", "#" + btn.dataset.tab);
  });
});
if (location.hash) selectTab(location.hash.slice(1));
window.addEventListener("hashchange", () => {
  if (location.hash) selectTab(location.hash.slice(1));
});

// Connect / disconnect / reconnect
document.getElementById("connect-btn").addEventListener("click", () => {
  if (mode === "bridge") {
    reloadConfig();
  } else if (keyboard) {
    disconnect();
  } else {
    connectWebHID();
  }
});

// Range live labels
for (const [id, suffix] of [
  ["ug-brightness", ""],
  ["ug-speed", ""],
  ["led-saturation", ""],
  ["upload-ms", " ms"],
]) {
  const el = document.getElementById(id);
  el.addEventListener("input", () => {
    document.getElementById(id + "-val").textContent = el.value + suffix;
  });
}

// Preview fit update
function updatePreviewFit() {
  const fit = document.getElementById("upload-fit").value;
  const objFit = fit === "stretch" ? "fill" : fit;
  document.querySelectorAll(".preview-box img").forEach((img) => {
    img.style.objectFit = objFit;
  });
}
document.getElementById("upload-fit").addEventListener("change", updatePreviewFit);

// File pickers
for (const slot of [0, 1]) {
  const input = document.getElementById("file-" + slot);
  const clearBtn = document.getElementById("clear-" + slot);
  document.getElementById("pick-" + slot).addEventListener("click", () => input.click());
  input.addEventListener("change", () => {
    const file = input.files[0];
    if (!file) return;
    files[slot] = file;
    const url = URL.createObjectURL(file);
    document.getElementById("prev-" + slot).innerHTML = `<img src="${url}" alt="Slot ${slot} preview">`;
    updatePreviewFit();
    document.getElementById("name-" + slot).textContent = file.name;
    clearBtn.style.display = "";
    updateActionButtons();
  });
  clearBtn.addEventListener("click", () => {
    files[slot] = null;
    input.value = "";
    document.getElementById("prev-" + slot).textContent = "No image selected";
    document.getElementById("name-" + slot).textContent = "";
    clearBtn.style.display = "none";
    updateActionButtons();
  });
}

// Active display slot
document.querySelectorAll("#display-slot-seg button").forEach((btn) => {
  btn.addEventListener("click", () => {
    if (!isConnected()) {
      toast("Connect a keyboard first.", "err");
      return;
    }
    serialize(async () => {
      try {
        currentConfig = await keyboard.setSlot(Number(btn.dataset.slot));
        syncFormFromConfig();
        toast("Display slot updated");
      } catch (e) {
        toast(e.message, "err");
      }
    });
  });
});

// Upload
document.getElementById("upload-btn").addEventListener("click", () => {
  if (!isConnected() || (!files[0] && !files[1])) return;
  serialize(async () => {
    const btn = document.getElementById("upload-btn");
    const barWrap = document.getElementById("upload-progress");
    const bar = document.getElementById("upload-progress-bar");
    btn.disabled = true;
    barWrap.classList.add("show");
    bar.style.width = "2%";
    const onProgress = (sent, total) => {
      if (total > 0) bar.style.width = `${Math.round((sent / total) * 100)}%`;
    };
    try {
      const fit = document.getElementById("upload-fit").value;
      const ms = Number(document.getElementById("upload-ms").value);

      const needsServerGifDecode =
        mode === "bridge" &&
        typeof window.ImageDecoder !== "function" &&
        ((files[0] && isAnimatedFile(files[0])) || (files[1] && isAnimatedFile(files[1])));

      let warnings = [];
      if (needsServerGifDecode) {
        const res = await keyboard.uploadRawFiles({
          slot0File: files[0],
          slot1File: files[1],
          fit,
          frameDuration: ms,
          onProgress,
        });
        currentConfig = res.config;
        warnings = res.warnings || [];
      } else {
        const raw0 = files[0] ? await decodeFileToFrames(files[0], fit) : null;
        const raw1 = files[1] ? await decodeFileToFrames(files[1], fit) : null;
        const truncated = truncateSlotFrames(raw0, raw1, DEFAULT_MAX_FRAMES);
        warnings = truncated.warnings;

        if (mode === "bridge") {
          const res = await keyboard.uploadFrames({
            slot0Frames: truncated.slot0,
            slot1Frames: truncated.slot1,
            frameDuration: ms,
            onProgress,
          });
          currentConfig = res.config;
          if (res.warnings) warnings = warnings.concat(res.warnings);
        } else {
          currentConfig = await keyboard.uploadFrames({
            slot0Frames: truncated.slot0,
            slot1Frames: truncated.slot1,
            frameDuration: ms,
            maxFrames: DEFAULT_MAX_FRAMES,
            onProgress,
          });
        }
      }

      bar.style.width = "100%";
      syncFormFromConfig();
      const suffix = warnings.length ? ` (${warnings.join("; ")})` : "";
      toast("Upload complete" + suffix);
    } catch (e) {
      toast(e.message, "err");
    } finally {
      updateActionButtons();
      setTimeout(() => {
        barWrap.classList.remove("show");
        bar.style.width = "0%";
      }, 800);
    }
  });
});

// Lighting apply
document.getElementById("apply-lighting-btn").addEventListener("click", () => {
  if (!isConnected()) return;
  serialize(async () => {
    try {
      currentConfig = await keyboard.updateConfig({
        underglow: {
          effect: Number(document.getElementById("ug-effect").value),
          brightness: Number(document.getElementById("ug-brightness").value),
          speed: Number(document.getElementById("ug-speed").value),
          rainbow: document.getElementById("ug-rainbow").checked ? 1 : 0,
          orientation: document.getElementById("ug-orientation").checked ? 1 : 0,
          hue: ugRgb,
        },
        led: {
          mode: Number(document.getElementById("led-mode").value),
          saturation: Number(document.getElementById("led-saturation").value),
          rainbow: document.getElementById("led-rainbow").checked ? 1 : 0,
          color: ledColor,
        },
        winlock: document.getElementById("winlock").checked ? 1 : 0,
      });
      syncFormFromConfig();
      toast("Lighting applied");
    } catch (e) {
      toast(e.message, "err");
    }
  });
});

document.getElementById("reload-config-btn").addEventListener("click", reloadConfig);
document.getElementById("refresh-status-btn").addEventListener("click", reloadConfig);

// Time sync
document.getElementById("sync-time-btn").addEventListener("click", () => {
  if (!isConnected()) return;
  serialize(async () => {
    try {
      currentConfig = await keyboard.syncTime();
      syncFormFromConfig();
      toast("Time synchronized");
    } catch (e) {
      toast(e.message, "err");
    }
  });
});

// Reset
document.getElementById("reset-btn").addEventListener("click", () => {
  if (!isConnected()) return;
  if (!confirm("Reset keyboard lighting, display slots, and clock to defaults?")) return;
  serialize(async () => {
    try {
      currentConfig = await keyboard.reset();
      syncFormFromConfig();
      toast("Keyboard reset to defaults");
    } catch (e) {
      toast(e.message, "err");
    }
  });
});

// Live clock
function tickClock() {
  const now = new Date();
  document.getElementById("live-clock").textContent = now.toTimeString().slice(0, 8);
  document.getElementById("live-date").textContent = now.toLocaleDateString(undefined, {
    weekday: "long",
    year: "numeric",
    month: "long",
    day: "numeric",
  });
}

async function init() {
  populateControls();
  tickClock();
  setInterval(tickClock, 1000);
  updateConnectionUI();

  const params = new URLSearchParams(location.search);
  if (params.has("demo")) {
    await connectDemo();
    return;
  }

  // Prefer the local Python HID bridge when served via `gmkctl.py web`
  // (enables full support in Firefox, Safari, Chrome, and Edge).
  if (await tryDetectLocalBridge()) {
    return;
  }

  if (!("hid" in navigator)) {
    const banner = document.getElementById("compat-banner");
    banner.textContent =
      "Firefox and Safari do not support WebHID on static pages. Run `python3 gmkctl.py web --open` locally to use this UI in Firefox or Safari.";
    banner.classList.add("show");
    return;
  }

  navigator.hid.addEventListener("disconnect", (event) => {
    if (transport && transport.device === event.device) {
      disconnect();
      toast("Keyboard disconnected", "err");
    }
  });

  const devices = await navigator.hid.getDevices();
  const filter = getFilterFromInputs();
  const match = devices.find(
    (d) =>
      d.vendorId === filter.vendorId &&
      d.productId === filter.productId &&
      d.collections.some((c) => c.usagePage === VENDOR_USAGE_PAGE)
  );
  if (match) {
    attachTransport(new WebHIDTransport(match)).catch(() => {});
  }
}

init();
