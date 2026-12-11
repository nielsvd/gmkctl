/**
 * GMK USB HID protocol implementation (GMK87, GMK104, and compatible models).
 * Pure ES module with zero dependencies; works in browsers (WebHID) and Node.js (tests).
 */

export const DEFAULT_VENDOR_ID = 0x320f;
export const DEFAULT_PRODUCT_ID = 0x5055;
export const VENDOR_USAGE_PAGE = 0xff1c;

export const REPORT_ID = 0x04;
export const REPORT_PAYLOAD_SIZE = 63; // 64-byte HID report minus 1-byte report ID
export const MAX_DATA_LEN = 56;
export const CONFIG_SIZE = 48;

export const DISPLAY_WIDTH = 240;
export const DISPLAY_HEIGHT = 135;
export const FRAME_RAW_BYTES = DISPLAY_WIDTH * DISPLAY_HEIGHT * 2; // 64,800
export const FRAME_PADDED_BYTES = (FRAME_RAW_BYTES + 0x7fff) & ~0x7fff; // 65,536
export const DEFAULT_MAX_FRAMES = 36;
export const PROTOCOL_MAX_FRAMES = 90;
export const MIN_FRAME_DELAY_MS = 60;
export const MAX_FRAME_DELAY_MS = 65535;
export const DEFAULT_FRAME_DELAY_MS = 100;

export const FACTORY_DEFAULT_CONFIG = hexToBytes(
  "000809020001ffffff0000000000000000000000ff000000000000ff000902ff00000155431502141025002c01000400"
);

export const UNDERGLOW_EFFECTS = [
  "off",
  "horizontal-dimming-wave",
  "horizontal-pulse-wave",
  "waterfall",
  "full-cycling-colors",
  "breathing",
  "full-one-color",
  "glow-pressed-key",
  "glow-spreading",
  "glow-row",
  "random-pattern",
  "rainbow-cycle",
  "rainbow-waterfall",
  "wave-from-center",
  "circling-jk",
  "raining",
  "wave-left-right",
  "slow-saturation-cycle",
  "slow-rainbow-from-center",
];

export const LED_MODES = [
  "blinking-one-color",
  "pulse-rainbow",
  "blinking-one-color-alt",
  "fixed-color",
  "fixed-color-alt",
];

export const LED_COLORS = [
  "red",
  "orange",
  "yellow",
  "green",
  "teal",
  "blue",
  "purple",
  "white",
  "off",
];

export const PRESETS = {
  gaming: {
    description: "Red breathing underglow with red indicator LED",
    config: {
      underglow: { effect: 5, brightness: 9, speed: 1, orientation: 1, rainbow: 0, hue: { red: 255, green: 0, blue: 0 } },
      led: { mode: 3, saturation: 9, rainbow: 0, color: 0 },
      winlock: 0,
      showImage: 0,
    },
  },
  relaxed: {
    description: "Low-brightness cyan breathing underglow",
    config: {
      underglow: { effect: 5, brightness: 3, speed: 7, orientation: 1, rainbow: 0, hue: { red: 0, green: 255, blue: 255 } },
      led: { mode: 3, saturation: 3, rainbow: 0, color: 4 },
      winlock: 0,
      showImage: 0,
    },
  },
  party: {
    description: "Fast rainbow waterfall underglow with pulse rainbow LED",
    config: {
      underglow: { effect: 12, brightness: 9, speed: 0, orientation: 1, rainbow: 1, hue: { red: 255, green: 255, blue: 255 } },
      led: { mode: 1, saturation: 9, rainbow: 1, color: 0 },
      winlock: 0,
      showImage: 0,
    },
  },
  minimal: {
    description: "All lighting off",
    config: {
      underglow: { effect: 0, brightness: 0, speed: 5, orientation: 1, rainbow: 0, hue: { red: 0, green: 0, blue: 0 } },
      led: { mode: 3, saturation: 0, rainbow: 0, color: 8 },
      winlock: 0,
      showImage: 0,
    },
  },
  productivity: {
    description: "Static medium-brightness white backlight",
    config: {
      underglow: { effect: 6, brightness: 4, speed: 5, orientation: 1, rainbow: 0, hue: { red: 255, green: 255, blue: 255 } },
      led: { mode: 3, saturation: 5, rainbow: 0, color: 7 },
      winlock: 0,
      showImage: 0,
    },
  },
  "purple-wave": {
    description: "Purple left-right wave",
    config: {
      underglow: { effect: 16, brightness: 6, speed: 4, orientation: 1, rainbow: 0, hue: { red: 128, green: 0, blue: 255 } },
      led: { mode: 3, saturation: 6, rainbow: 0, color: 6 },
      winlock: 0,
      showImage: 0,
    },
  },
  matrix: {
    description: "Green rain effect",
    config: {
      underglow: { effect: 15, brightness: 7, speed: 2, orientation: 1, rainbow: 0, hue: { red: 0, green: 255, blue: 0 } },
      led: { mode: 3, saturation: 7, rainbow: 0, color: 3 },
      winlock: 0,
      showImage: 0,
    },
  },
  sunset: {
    description: "Warm orange breathing underglow",
    config: {
      underglow: { effect: 5, brightness: 6, speed: 6, orientation: 1, rainbow: 0, hue: { red: 255, green: 128, blue: 0 } },
      led: { mode: 3, saturation: 6, rainbow: 0, color: 1 },
      winlock: 0,
      showImage: 0,
    },
  },
};

export function hexToBytes(hex) {
  const out = new Uint8Array(hex.length / 2);
  for (let i = 0; i < out.length; i++) {
    out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  }
  return out;
}

export function bytesToHex(bytes) {
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

export function toBcd(n) {
  if (n < 0 || n > 99) throw new RangeError(`BCD value out of range: ${n}`);
  return ((Math.floor(n / 10) << 4) | (n % 10)) & 0xff;
}

export function fromBcd(b) {
  return ((b >> 4) & 0x0f) * 10 + (b & 0x0f);
}

/**
 * 16-bit checksum over bytes 2..62 of the 63-byte WebHID report payload
 * (which corresponds to bytes 3..63 of the 64-byte wire report).
 */
export function computePayloadChecksum(payload63) {
  let sum = 0;
  for (let i = 2; i < REPORT_PAYLOAD_SIZE; i++) {
    sum = (sum + payload63[i]) & 0xffff;
  }
  return sum;
}

/**
 * Build a 63-byte WebHID output report payload (reportId 0x04 is passed separately to sendReport).
 */
export function buildReportPayload(commandId, data = new Uint8Array(0), pos = 0) {
  if (commandId < 1 || commandId > 0xff) {
    throw new RangeError(`Invalid command ID: ${commandId}`);
  }
  if (data.length > MAX_DATA_LEN) {
    throw new RangeError(`Data length ${data.length} exceeds ${MAX_DATA_LEN}`);
  }
  const buf = new Uint8Array(REPORT_PAYLOAD_SIZE);
  buf[2] = commandId;
  buf[3] = data.length;
  buf[4] = pos & 0xff;
  buf[5] = (pos >> 8) & 0xff;
  buf[6] = (pos >> 16) & 0xff;
  buf.set(data, 7);

  const chk = computePayloadChecksum(buf);
  buf[0] = chk & 0xff;
  buf[1] = (chk >> 8) & 0xff;
  return buf;
}

export function parseConfig(buf) {
  if (buf.length < CONFIG_SIZE) {
    throw new Error(`Config buffer too short: ${buf.length}`);
  }
  const effect = buf[1];
  const ledMode = buf[28];
  const ledColor = buf[32];
  return {
    underglow: {
      effect,
      effectName: UNDERGLOW_EFFECTS[effect] ?? `unknown(${effect})`,
      brightness: buf[2],
      speed: buf[3],
      orientation: buf[4],
      rainbow: buf[5],
      hue: { red: buf[6], green: buf[7], blue: buf[8] },
    },
    winlock: buf[21],
    led: {
      mode: ledMode,
      modeName: LED_MODES[ledMode] ?? `unknown(${ledMode})`,
      saturation: buf[29],
      rainbow: buf[31],
      color: ledColor,
      colorName: LED_COLORS[ledColor] ?? `unknown(${ledColor})`,
    },
    showImage: buf[33],
    slot0Frames: buf[34],
    time: {
      second: fromBcd(buf[35]),
      minute: fromBcd(buf[36]),
      hour: fromBcd(buf[37]),
      weekday: buf[38],
      day: fromBcd(buf[39]),
      month: fromBcd(buf[40]),
      year: 2000 + fromBcd(buf[41]),
    },
    frameDuration: buf[43] | (buf[44] << 8),
    slot1Frames: buf[46],
    rawHex: bytesToHex(buf.subarray(0, CONFIG_SIZE)),
  };
}

function checkRange(name, value, lo, hi) {
  const n = Number(value);
  if (!Number.isInteger(n) || n < lo || n > hi) {
    throw new RangeError(`${name} must be an integer between ${lo} and ${hi}`);
  }
  return n;
}

export function applyConfigChanges(rawConfig, changes, now = new Date()) {
  const buf = new Uint8Array(CONFIG_SIZE);
  buf.set(rawConfig.subarray(0, CONFIG_SIZE));

  if (changes.underglow) {
    const ug = changes.underglow;
    if (ug.effect !== undefined) buf[1] = checkRange("underglow.effect", ug.effect, 0, UNDERGLOW_EFFECTS.length - 1);
    if (ug.brightness !== undefined) buf[2] = checkRange("underglow.brightness", ug.brightness, 0, 9);
    if (ug.speed !== undefined) buf[3] = checkRange("underglow.speed", ug.speed, 0, 9);
    if (ug.orientation !== undefined) buf[4] = checkRange("underglow.orientation", ug.orientation, 0, 1);
    if (ug.rainbow !== undefined) buf[5] = ug.rainbow ? 1 : 0;
    if (ug.hue) {
      if (ug.hue.red !== undefined) buf[6] = checkRange("underglow.hue.red", ug.hue.red, 0, 255);
      if (ug.hue.green !== undefined) buf[7] = checkRange("underglow.hue.green", ug.hue.green, 0, 255);
      if (ug.hue.blue !== undefined) buf[8] = checkRange("underglow.hue.blue", ug.hue.blue, 0, 255);
    }
  }

  if (changes.winlock !== undefined) buf[21] = changes.winlock ? 1 : 0;

  if (changes.led) {
    const led = changes.led;
    if (led.mode !== undefined) buf[28] = checkRange("led.mode", led.mode, 0, LED_MODES.length - 1);
    if (led.saturation !== undefined) buf[29] = checkRange("led.saturation", led.saturation, 0, 9);
    if (led.rainbow !== undefined) buf[31] = led.rainbow ? 1 : 0;
    if (led.color !== undefined) buf[32] = checkRange("led.color", led.color, 0, LED_COLORS.length - 1);
  }

  if (changes.showImage !== undefined) buf[33] = checkRange("showImage", changes.showImage, 0, 2);
  if (changes.slot0Frames !== undefined) buf[34] = checkRange("slot0Frames", changes.slot0Frames, 0, PROTOCOL_MAX_FRAMES);
  if (changes.slot1Frames !== undefined) buf[46] = checkRange("slot1Frames", changes.slot1Frames, 0, PROTOCOL_MAX_FRAMES);

  if (changes.time) {
    buf[35] = toBcd(now.getSeconds());
    buf[36] = toBcd(now.getMinutes());
    buf[37] = toBcd(now.getHours());
    buf[38] = now.getDay(); // 0=Sunday .. 6=Saturday
    buf[39] = toBcd(now.getDate());
    buf[40] = toBcd(now.getMonth() + 1);
    buf[41] = toBcd(now.getFullYear() % 100);
  }

  if (changes.frameDuration !== undefined) {
    const ms = Math.max(MIN_FRAME_DELAY_MS, Math.min(Number(changes.frameDuration) | 0, MAX_FRAME_DELAY_MS));
    buf[43] = ms & 0xff;
    buf[44] = (ms >> 8) & 0xff;
  }

  return buf;
}

/**
 * Convert 240x135 RGBA pixels (Uint8ClampedArray/Uint8Array) to a 64 KiB padded big-endian RGB565 frame.
 */
export function encodeRgbaToRgb565(rgba) {
  const expected = DISPLAY_WIDTH * DISPLAY_HEIGHT * 4;
  if (rgba.length !== expected) {
    throw new RangeError(`Expected ${expected} RGBA bytes, got ${rgba.length}`);
  }
  const out = new Uint8Array(FRAME_PADDED_BYTES);
  let dst = 0;
  for (let src = 0; src < expected; src += 4) {
    const r = rgba[src];
    const g = rgba[src + 1];
    const b = rgba[src + 2];
    const val = ((r & 0xf8) << 8) | ((g & 0xfc) << 3) | (b >> 3);
    out[dst++] = val >> 8;
    out[dst++] = val & 0xff;
  }
  return out;
}

export function truncateSlotFrames(slot0, slot1, maxFrames = DEFAULT_MAX_FRAMES) {
  const warnings = [];
  let s0 = slot0;
  let s1 = slot1;
  const c0 = s0 ? s0.length : 1;
  const c1 = s1 ? s1.length : 1;
  if (c0 + c1 <= maxFrames) {
    return { slot0: s0, slot1: s1, warnings };
  }

  const half = Math.floor(maxFrames / 2);
  let t0, t1;
  if (s0 && s1) {
    t0 = Math.min(s0.length, half);
    t1 = Math.min(s1.length, maxFrames - t0);
    if (t0 + t1 < maxFrames && s0.length > t0) {
      t0 = Math.min(s0.length, maxFrames - t1);
    }
  } else if (s0) {
    t0 = Math.min(s0.length, maxFrames - 1);
    t1 = 1;
  } else {
    t0 = 1;
    t1 = Math.min(s1.length, maxFrames - 1);
  }

  if (s0 && s0.length > t0) {
    warnings.push(`Truncated slot 0 from ${s0.length} to ${t0} frames (limit: ${maxFrames})`);
    s0 = s0.slice(0, t0);
  }
  if (s1 && s1.length > t1) {
    warnings.push(`Truncated slot 1 from ${s1.length} to ${t1} frames (limit: ${maxFrames})`);
    s1 = s1.slice(0, t1);
  }
  return { slot0: s0, slot1: s1, warnings };
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * WebHID transport wrapper around a browser HIDDevice.
 */
export class WebHIDTransport {
  constructor(device) {
    this.device = device;
    this._queue = [];
    this._waiter = null;
    this._onInputReport = (event) => {
      const bytes = new Uint8Array(event.data.buffer, event.data.byteOffset, event.data.byteLength);
      const copy = new Uint8Array(bytes);
      if (this._waiter) {
        const w = this._waiter;
        this._waiter = null;
        w.resolve(copy);
      } else {
        this._queue.push(copy);
      }
    };
  }

  get info() {
    return {
      product: this.device.productName || "GMK Keyboard",
      vendorId: `0x${this.device.vendorId.toString(16).padStart(4, "0")}`,
      productId: `0x${this.device.productId.toString(16).padStart(4, "0")}`,
      opened: this.device.opened,
    };
  }

  async open() {
    if (!this.device.opened) {
      await this.device.open();
    }
    this.device.addEventListener("inputreport", this._onInputReport);
  }

  async close() {
    this.device.removeEventListener("inputreport", this._onInputReport);
    if (this._waiter) {
      this._waiter.reject(new Error("Device closed"));
      this._waiter = null;
    }
    this._queue.length = 0;
    if (this.device.opened) {
      await this.device.close();
    }
  }

  drain() {
    const n = this._queue.length;
    this._queue.length = 0;
    return n;
  }

  async sendReport(payload63) {
    await this.device.sendReport(REPORT_ID, payload63);
  }

  readReport(timeoutMs = 5000) {
    if (this._queue.length > 0) {
      return Promise.resolve(this._queue.shift());
    }
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        if (this._waiter && this._waiter.resolve === onResolve) {
          this._waiter = null;
        }
        resolve(null);
      }, timeoutMs);

      const onResolve = (data) => {
        clearTimeout(timer);
        resolve(data);
      };
      const onReject = (err) => {
        clearTimeout(timer);
        reject(err);
      };
      this._waiter = { resolve: onResolve, reject: onReject };
    });
  }
}

/**
 * In-memory mock transport for unit tests and ?demo mode.
 */
export class MockTransport {
  constructor(initialConfig = FACTORY_DEFAULT_CONFIG) {
    this.config = new Uint8Array(CONFIG_SIZE);
    this.config.set(initialConfig.subarray(0, CONFIG_SIZE));
    this.uploadedChunks = [];
    this.commands = [];
    this._queue = [];
    this.opened = false;
  }

  get info() {
    return {
      product: "GMK104 / GMK87 (demo)",
      vendorId: `0x${DEFAULT_VENDOR_ID.toString(16).padStart(4, "0")}`,
      productId: `0x${DEFAULT_PRODUCT_ID.toString(16).padStart(4, "0")}`,
      opened: this.opened,
      demo: true,
    };
  }

  async open() {
    this.opened = true;
  }

  async close() {
    this.opened = false;
    this._queue.length = 0;
  }

  drain() {
    const n = this._queue.length;
    this._queue.length = 0;
    return n;
  }

  async sendReport(payload63) {
    if (payload63.length !== REPORT_PAYLOAD_SIZE) {
      throw new Error(`Expected ${REPORT_PAYLOAD_SIZE} bytes, got ${payload63.length}`);
    }
    const expected = computePayloadChecksum(payload63);
    const actual = payload63[0] | (payload63[1] << 8);
    if (expected !== actual) {
      throw new Error(`Checksum mismatch: ${actual} !== ${expected}`);
    }

    const cmd = payload63[2];
    const len = payload63[3];
    const pos = payload63[4] | (payload63[5] << 8) | (payload63[6] << 16);
    const data = payload63.slice(7, 7 + len);
    this.commands.push({ cmd, pos, data });

    const resp = new Uint8Array(REPORT_PAYLOAD_SIZE);
    resp[2] = cmd;
    if (cmd === 0x05) {
      resp.set(this.config.subarray(pos, pos + len), 3);
    } else if (cmd === 0x06) {
      this.config.set(data.subarray(0, CONFIG_SIZE), 0);
    } else if (cmd === 0x21) {
      this.uploadedChunks.push({ pos, data });
    }

    const chk = computePayloadChecksum(resp);
    resp[0] = chk & 0xff;
    resp[1] = (chk >> 8) & 0xff;
    this._queue.push(resp);
  }

  async readReport() {
    return this._queue.length > 0 ? this._queue.shift() : null;
  }
}

/**
 * High-level GMK keyboard controller over any WebHID-compatible transport.
 */
export class GMKKeyboard {
  constructor(transport, { commitDelayMs = 100 } = {}) {
    this.transport = transport;
    this.commitDelayMs = commitDelayMs;
  }

  async sendCommand(commandId, data = new Uint8Array(0), pos = 0, timeoutMs = 30000) {
    if (commandId === 0x02 && this.commitDelayMs > 0) {
      await sleep(this.commitDelayMs);
    }
    const payload = buildReportPayload(commandId, data, pos);
    await this.transport.sendReport(payload);

    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      const remaining = Math.max(50, Math.min(5000, deadline - Date.now()));
      const resp = await this.transport.readReport(remaining);
      if (!resp) continue;
      if (resp.length >= 3 && resp[2] === commandId) {
        return resp.subarray(3);
      }
    }
    throw new Error(`Timed out waiting for response to command 0x${commandId.toString(16).padStart(2, "0")}`);
  }

  async readConfigRaw() {
    await this.sendCommand(0x01);
    const zero4 = new Uint8Array(4);
    for (let i = 0; i < 9; i++) {
      await this.sendCommand(0x03, zero4, i * 4);
    }
    await this.sendCommand(0x03, new Uint8Array(1), 36);
    await this.sendCommand(0x02);

    const buf = new Uint8Array(CONFIG_SIZE);
    for (let i = 0; i < 12; i++) {
      const pos = i * 4;
      const chunk = await this.sendCommand(0x05, zero4, pos);
      if (chunk.length < 4) {
        throw new Error(`Short config read at offset ${pos}`);
      }
      buf.set(chunk.subarray(0, 4), pos);
    }
    return buf;
  }

  async readConfig() {
    return parseConfig(await this.readConfigRaw());
  }

  async writeConfigRaw(configBuf) {
    if (configBuf.length !== CONFIG_SIZE) {
      throw new Error(`Config must be ${CONFIG_SIZE} bytes`);
    }
    await this.sendCommand(0x01);
    await this.sendCommand(0x06, configBuf, 0);
    await this.sendCommand(0x02);
  }

  async updateConfig(changes, now = new Date()) {
    const current = await this.readConfigRaw();
    const updated = applyConfigChanges(current, changes, now);
    await this.writeConfigRaw(updated);
    return parseConfig(updated);
  }

  async syncTime(now = new Date()) {
    return this.updateConfig({ time: true }, now);
  }

  async setSlot(slot) {
    return this.updateConfig({ showImage: slot });
  }

  async uploadFrames({
    slot0Frames = null,
    slot1Frames = null,
    showSlot = null,
    frameDuration = undefined,
    maxFrames = DEFAULT_MAX_FRAMES,
    onProgress = null,
  }) {
    if (!slot0Frames && !slot1Frames) {
      throw new Error("Provide at least one image for slot 0 or slot 1");
    }
    const s0 = slot0Frames || [new Uint8Array(FRAME_PADDED_BYTES)];
    const s1 = slot1Frames || [new Uint8Array(FRAME_PADDED_BYTES)];
    if (s0.length + s1.length > maxFrames) {
      throw new Error(`Total frame count (${s0.length + s1.length}) exceeds limit of ${maxFrames}`);
    }

    const current = await this.readConfigRaw();
    this.transport.drain();

    const targetShow = showSlot !== null ? showSlot : (slot0Frames ? 1 : 2);
    const changes = {
      showImage: targetShow,
      slot0Frames: slot0Frames ? s0.length : current[34],
      slot1Frames: slot1Frames ? s1.length : current[46],
      time: true,
    };
    if (frameDuration !== undefined) {
      changes.frameDuration = frameDuration;
    } else if (s0.length + s1.length > 2) {
      changes.frameDuration = DEFAULT_FRAME_DELAY_MS;
    }

    const updated = applyConfigChanges(current, changes);
    await this.writeConfigRaw(updated);

    const total = (s0.length + s1.length) * FRAME_PADDED_BYTES;
    const payload = new Uint8Array(total);
    let offset = 0;
    for (const frame of [...s0, ...s1]) {
      payload.set(frame, offset);
      offset += FRAME_PADDED_BYTES;
    }

    await this.sendCommand(0x23);
    await this.sendCommand(0x01);

    let pos = 0;
    while (pos < total) {
      const end = Math.min(pos + MAX_DATA_LEN, total);
      await this.sendCommand(0x21, payload.subarray(pos, end), pos);
      pos = end;
      if (onProgress) onProgress(pos, total);
    }

    await this.sendCommand(0x02);
    return parseConfig(updated);
  }

  async reset(now = new Date()) {
    const updated = applyConfigChanges(
      FACTORY_DEFAULT_CONFIG,
      {
        time: true,
        frameDuration: DEFAULT_FRAME_DELAY_MS,
        slot0Frames: 0,
        slot1Frames: 0,
        showImage: 0,
      },
      now
    );
    await this.writeConfigRaw(updated);
    await this.sendCommand(0x23);
    await this.sendCommand(0x01);
    await this.sendCommand(0x02);
    return parseConfig(updated);
  }
}
