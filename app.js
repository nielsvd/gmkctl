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

let transport = null;
let keyboard = null;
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

async function decodeFileToFrames(file, fit) {
  const isAnimatedType =
    file.type === "image/gif" ||
    file.type === "image/webp" ||
    file.name.toLowerCase().endsWith(".gif");

  if (isAnimatedType && typeof window.ImageDecoder === "function") {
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

function updateConnectionUI() {
  const connected = Boolean(keyboard);
  document.getElementById("dev-dot").classList.toggle("ok", connected);
  const label = document.getElementById("dev-label");
  const connectBtn = document.getElementById("connect-btn");
  if (connected) {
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
  const connected = Boolean(keyboard);
  document.getElementById("upload-btn").disabled = !connected || (!files[0] && !files[1]);
  document.getElementById("apply-lighting-btn").disabled = !connected;
  document.getElementById("reload-config-btn").disabled = !connected;
  document.getElementById("sync-time-btn").disabled = !connected;
  document.getElementById("refresh-status-btn").disabled = !connected;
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
    { device: transport ? transport.info : null, config: currentConfig },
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
  currentConfig = null;
  document.getElementById("status-json").textContent = "Not connected.";
  document.getElementById("kbd-time-readout").textContent = "";
  updateConnectionUI();
}

function getFilterFromInputs() {
  const vid = parseInt(document.getElementById("filter-vid").value, 16) || DEFAULT_VENDOR_ID;
  const pid = parseInt(document.getElementById("filter-pid").value, 16) || DEFAULT_PRODUCT_ID;
  return { vendorId: vid, productId: pid, usagePage: VENDOR_USAGE_PAGE };
}

async function connectWebHID() {
  if (!("hid" in navigator)) {
    toast("WebHID requires Chrome or Edge over https:// or http://localhost.", "err");
    return;
  }
  try {
    const filter = getFilterFromInputs();
    const picked = await navigator.hid.requestDevice({ filters: [filter] });
    if (!picked || picked.length === 0) return;
    await attachTransport(new WebHIDTransport(picked[0]));
    toast(`Connected to ${transport.info.product}`);
  } catch (e) {
    toast(e.message, "err");
  }
}

async function connectDemo() {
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
  if (!keyboard) {
    toast("Connect a keyboard first.", "err");
    return;
  }
  return serialize(async () => {
    try {
      currentConfig = await keyboard.updateConfig(PRESETS[name].config);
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

// Connect / disconnect
document.getElementById("connect-btn").addEventListener("click", () => {
  if (keyboard) disconnect();
  else connectWebHID();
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
    if (!keyboard) {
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
  if (!keyboard || (!files[0] && !files[1])) return;
  serialize(async () => {
    const btn = document.getElementById("upload-btn");
    const barWrap = document.getElementById("upload-progress");
    const bar = document.getElementById("upload-progress-bar");
    btn.disabled = true;
    barWrap.classList.add("show");
    bar.style.width = "2%";
    try {
      const fit = document.getElementById("upload-fit").value;
      const ms = Number(document.getElementById("upload-ms").value);
      const raw0 = files[0] ? await decodeFileToFrames(files[0], fit) : null;
      const raw1 = files[1] ? await decodeFileToFrames(files[1], fit) : null;
      const { slot0, slot1, warnings } = truncateSlotFrames(raw0, raw1, DEFAULT_MAX_FRAMES);

      currentConfig = await keyboard.uploadFrames({
        slot0Frames: slot0,
        slot1Frames: slot1,
        frameDuration: ms,
        maxFrames: DEFAULT_MAX_FRAMES,
        onProgress: (sent, total) => {
          bar.style.width = `${Math.round((sent / total) * 100)}%`;
        },
      });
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
  if (!keyboard) return;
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
  if (!keyboard) return;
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
  if (!keyboard) return;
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

populateControls();
tickClock();
setInterval(tickClock, 1000);
updateConnectionUI();

const params = new URLSearchParams(location.search);
if (params.has("demo")) {
  connectDemo();
} else if (!("hid" in navigator)) {
  const banner = document.getElementById("compat-banner");
  banner.textContent =
    "WebHID is not available in this browser or context. Open this page in Chrome or Edge over https:// or http://localhost.";
  banner.classList.add("show");
} else {
  navigator.hid.addEventListener("disconnect", (event) => {
    if (transport && transport.device === event.device) {
      disconnect();
      toast("Keyboard disconnected", "err");
    }
  });
  navigator.hid.getDevices().then((devices) => {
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
  });
}
