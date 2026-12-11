# gmkctl

A Python CLI and local web UI for Zuoya GMK keyboards with a built-in TFT display (such as the GMK87 and GMK104).

## What it can do

- Sync the system date and time to the keyboard clock (including hourly background sync via launchd or cron)
- Upload static images (PNG, JPEG, BMP, WebP) and animated GIFs to the two 240x135 display slots
- Switch the active display between the clock, slot 0, and slot 1
- Configure RGB underglow, indicator LED settings, win-key lock, and lighting presets
- Read the current configuration or reset it to defaults

## What it cannot do

- Run on Windows (supports macOS via IOKit/libhidapi and Linux via hidraw)
- Remap keys, edit VIA/QMK layers, or flash firmware
- Upload more than 36 total animation frames across both slots by default (override with `--max-frames` if your model supports more)
- Preserve an untouched display slot during an upload (the firmware overwrites display memory on each upload, so provide both slots if you want both populated)

## Getting started

Requires Python 3.10+ on macOS or Linux. Uploading images from the CLI also requires Pillow (`pip install pillow` or `python3-pil`); the web UI and all other CLI commands use only the Python standard library.

On Linux, allow non-root hidraw access first:

```bash
sudo cp 50-gmk.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger
```

### Web UI

Works in Firefox, Safari, Chrome, and Edge:

```bash
python3 gmkctl.py web --open
```

Pass `--demo` to preview the UI without a keyboard connected.

### CLI

```bash
chmod +x gmkctl.py

./gmkctl.py info
./gmkctl.py status
./gmkctl.py timesync
./gmkctl.py slot slot0
./gmkctl.py lights --effect breathing --brightness 6 --color 00ccff
./gmkctl.py preset --list
./gmkctl.py preset relaxed
./gmkctl.py upload --slot0 image.png --slot1 anim.gif --ms 100
```

On macOS the CLI uses IOKit directly (pass `--backend hidapi` to use Homebrew's `libhidapi`). Pass `--vid` and `--pid` if your model uses different USB IDs.

### Hourly clock sync on macOS (launchd)

Save to `~/Library/LaunchAgents/com.gmkctl.timesync.plist` (updating `/path/to/gmkctl.py`):

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.gmkctl.timesync</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/python3</string>
    <string>/path/to/gmkctl.py</string>
    <string>timesync</string>
    <string>--if-connected</string>
    <string>--quiet</string>
  </array>
  <key>StartInterval</key>
  <integer>3600</integer>
  <key>RunAtLoad</key>
  <true/>
</dict>
</plist>
```

```bash
launchctl load ~/Library/LaunchAgents/com.gmkctl.timesync.plist
```

## Web UI

![Display tab](docs/web-display.png)

![Lighting tab](docs/web-lighting.png)

![Clock tab](docs/web-clock.png)

## Credits

Protocol details are based on prior reverse engineering by ikkentim (`gmk87-usb-reverse`), Jochen Eisinger (`reference.py`), and Codedgar (`gmk87-node`).

## License

MIT. See [LICENSE](LICENSE).
