#!/usr/bin/env python3
"""Unit tests for gmkctl.py using stdlib unittest and MockTransport."""

import datetime
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

import gmkctl


class TestProtocol(unittest.TestCase):
    def test_checksum_and_packet(self):
        pkt = gmkctl.build_packet(0x01)
        self.assertEqual(len(pkt), 64)
        self.assertEqual(pkt[0], 0x04)
        self.assertEqual(pkt[3], 0x01)
        self.assertEqual(pkt[1] | (pkt[2] << 8), 0x01)

        data = bytes([0xAA, 0xBB, 0xCC])
        pkt2 = gmkctl.build_packet(0x21, data, pos=0x123456)
        self.assertEqual(pkt2[4], 3)
        self.assertEqual(pkt2[5:8], bytes([0x56, 0x34, 0x12]))
        self.assertEqual(pkt2[8:11], data)
        self.assertEqual(pkt2[1] | (pkt2[2] << 8), sum(pkt2[3:]) & 0xFFFF)

    def test_bcd_roundtrip(self):
        for v in (0, 7, 19, 42, 59, 99):
            self.assertEqual(gmkctl.from_bcd(gmkctl.to_bcd(v)), v)

    def test_read_modify_write_preserves_other_fields(self):
        tr = gmkctl.MockTransport()
        kbd = gmkctl.GMKKeyboard(tr, commit_delay=0.0)
        with tr:
            before = kbd.read_config()
            dt = datetime.datetime(2026, 12, 11, 14, 35, 49)
            after = kbd.update_config(
                {
                    "underglow": {"effect": 5, "brightness": 7, "hue": {"red": 10, "green": 20, "blue": 30}},
                    "time": True,
                },
                now=dt,
            )
            self.assertEqual(after["underglow"]["effect"], 5)
            self.assertEqual(after["underglow"]["brightness"], 7)
            self.assertEqual(after["underglow"]["hue"], {"red": 10, "green": 20, "blue": 30})
            self.assertEqual(after["led"], before["led"])
            self.assertEqual(after["time"]["year"], 2026)
            self.assertEqual(after["time"]["weekday"], 5)

            sun = datetime.datetime(2026, 12, 13, 8, 0, 0)
            after_sun = kbd.sync_time(now=sun)
            self.assertEqual(after_sun["time"]["weekday"], 0)

    def test_rgb565_and_animated_gif_upload(self):
        frames = [
            Image.new("RGB", (100, 100), (255, 0, 0)),
            Image.new("RGB", (100, 100), (0, 255, 0)),
            Image.new("RGB", (100, 100), (0, 0, 255)),
        ]
        bio = io.BytesIO()
        frames[0].save(bio, format="GIF", save_all=True, append_images=frames[1:], duration=100, loop=0)
        encoded = gmkctl.load_image_frames(bio.getvalue(), fit="cover")
        self.assertEqual(len(encoded), 3)
        self.assertEqual(encoded[0][0:2], bytes([0xF8, 0x00]))
        self.assertEqual(encoded[1][0:2], bytes([0x07, 0xE0]))
        self.assertEqual(encoded[2][0:2], bytes([0x00, 0x1F]))

        tr = gmkctl.MockTransport()
        kbd = gmkctl.GMKKeyboard(tr, commit_delay=0.0)
        with tr:
            cfg = kbd.upload_frames(slot0_frames=encoded, slot1_frames=None, frame_duration=120)
        self.assertEqual(cfg["slot0_frames"], 3)
        self.assertEqual(cfg["show_image"], 1)
        self.assertEqual(cfg["frame_duration"], 120)
        self.assertEqual(sum(len(c) for _, c in tr.uploaded_chunks), 4 * 65536)

    def test_sysfs_discovery(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            usb_dev = root / "usb1"
            hid_dev = usb_dev / "1-1:1.3" / "0003:320F:5055.0004"
            hid_dev.mkdir(parents=True)
            (usb_dev / "manufacturer").write_text("Zuoya\n")
            (usb_dev / "product").write_text("GMK104\n")
            (usb_dev / "1-1:1.3" / "bInterfaceNumber").write_text("03\n")
            (hid_dev / "uevent").write_text("HID_ID=0003:0000320F:00005055\nHID_NAME=GMK104\n")
            (hid_dev / "report_descriptor").write_bytes(b"\x06\x1c\xff\x09\x01")

            sysfs = root / "hidraw"
            (sysfs / "hidraw5").mkdir(parents=True)
            (sysfs / "hidraw5" / "device").symlink_to(hid_dev)

            found = gmkctl.discover_hidraw_devices(sysfs_root=sysfs)
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0].path, "/dev/hidraw5")
            self.assertEqual(found[0].interface, 3)
            self.assertEqual(found[0].usage_page, 0xFF1C)
            self.assertEqual(found[0].product, "GMK104")

    def test_timesync_if_connected_exits_zero_when_unplugged(self):
        with mock.patch.object(gmkctl, "open_transport", side_effect=gmkctl.DeviceNotFoundError("not connected")):
            rc = gmkctl.main(["timesync", "--if-connected", "--quiet"])
            self.assertEqual(rc, 0)
            rc_err = gmkctl.main(["timesync", "--quiet"])
            self.assertEqual(rc_err, 1)


if __name__ == "__main__":
    unittest.main()
