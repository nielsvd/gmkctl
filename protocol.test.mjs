import assert from "node:assert/strict";
import test from "node:test";

import {
  DISPLAY_HEIGHT,
  DISPLAY_WIDTH,
  FRAME_PADDED_BYTES,
  GMKKeyboard,
  MockTransport,
  REPORT_PAYLOAD_SIZE,
  buildReportPayload,
  computePayloadChecksum,
  encodeRgbaToRgb565,
  fromBcd,
  toBcd,
  truncateSlotFrames,
} from "./protocol.js";

test("buildReportPayload builds valid 63-byte WebHID packet and checksum", () => {
  const init = buildReportPayload(0x01);
  assert.equal(init.length, REPORT_PAYLOAD_SIZE);
  assert.equal(init[2], 0x01);
  assert.equal(init[0] | (init[1] << 8), 0x01);

  const data = new Uint8Array([0xaa, 0xbb, 0xcc]);
  const pkt = buildReportPayload(0x21, data, 0x123456);
  assert.equal(pkt[2], 0x21);
  assert.equal(pkt[3], 3);
  assert.deepEqual([...pkt.subarray(4, 7)], [0x56, 0x34, 0x12]);
  assert.deepEqual([...pkt.subarray(7, 10)], [0xaa, 0xbb, 0xcc]);
  assert.equal(pkt[0] | (pkt[1] << 8), computePayloadChecksum(pkt));
});

test("BCD roundtrip", () => {
  for (const v of [0, 5, 19, 42, 59, 99]) {
    assert.equal(fromBcd(toBcd(v)), v);
  }
});

test("read-modify-write preserves untouched config fields", async () => {
  const tr = new MockTransport();
  await tr.open();
  const kbd = new GMKKeyboard(tr, { commitDelayMs: 0 });
  const before = await kbd.readConfig();
  const dt = new Date(2026, 11, 11, 14, 35, 49); // 2026-12-11 (Friday -> 5)
  const after = await kbd.updateConfig(
    {
      underglow: { effect: 5, brightness: 7, hue: { red: 10, green: 20, blue: 30 } },
      time: true,
    },
    dt
  );
  assert.equal(after.underglow.effect, 5);
  assert.equal(after.underglow.brightness, 7);
  assert.deepEqual(after.underglow.hue, { red: 10, green: 20, blue: 30 });
  assert.deepEqual(after.led, before.led);
  assert.equal(after.time.year, 2026);
  assert.equal(after.time.month, 12);
  assert.equal(after.time.day, 11);
  assert.equal(after.time.weekday, 5);
  assert.equal(after.time.hour, 14);
  assert.equal(after.time.minute, 35);
  assert.equal(after.time.second, 49);
});

test("encodeRgbaToRgb565 encodes RGB565 big-endian with 64 KiB padding", () => {
  const rgba = new Uint8ClampedArray(DISPLAY_WIDTH * DISPLAY_HEIGHT * 4);
  rgba.set([255, 0, 0, 255, 0, 255, 0, 255, 0, 0, 255, 255], 0);
  const out = encodeRgbaToRgb565(rgba);
  assert.equal(out.length, FRAME_PADDED_BYTES);
  assert.deepEqual([...out.subarray(0, 6)], [0xf8, 0x00, 0x07, 0xe0, 0x00, 0x1f]);
  assert.equal(out[FRAME_PADDED_BYTES - 1], 0);
});

test("uploadFrames streams both slots and updates config", async () => {
  const tr = new MockTransport();
  await tr.open();
  const kbd = new GMKKeyboard(tr, { commitDelayMs: 0 });
  const frame = new Uint8Array(FRAME_PADDED_BYTES);
  const progress = [];
  const cfg = await kbd.uploadFrames({
    slot0Frames: [frame, frame],
    slot1Frames: null,
    frameDuration: 120,
    onProgress: (sent, total) => progress.push([sent, total]),
  });
  assert.equal(cfg.slot0Frames, 2);
  assert.equal(cfg.showImage, 1);
  assert.equal(cfg.frameDuration, 120);
  const totalBytes = tr.uploadedChunks.reduce((acc, c) => acc + c.data.length, 0);
  assert.equal(totalBytes, 3 * FRAME_PADDED_BYTES);
  assert.deepEqual(progress[progress.length - 1], [3 * FRAME_PADDED_BYTES, 3 * FRAME_PADDED_BYTES]);
});

test("truncateSlotFrames caps total frames at hardware limit", () => {
  const f = new Uint8Array(FRAME_PADDED_BYTES);
  const { slot0, slot1, warnings } = truncateSlotFrames(Array(25).fill(f), Array(25).fill(f), 36);
  assert.equal(slot0.length + slot1.length, 36);
  assert.equal(warnings.length, 2);
});
