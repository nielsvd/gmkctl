# gmkctl

A WebHID web app and Python CLI for Zuoya GMK keyboards with a built-in TFT display (such as the GMK87 and GMK104).

## What it can do

- Sync the system date and time to the keyboard clock, including hourly background sync via launchd or cron
- Upload static images (PNG, JPEG, BMP, WebP) and animated GIFs to the two 240x135 display slots
- Switch the active display between the clock, slot 0, and slot 1
- Configure RGB underglow, indicator LED settings, win-key lock, and lighting presets
- Read the current configuration from the keyboard or reset it to defaults

## What it cannot do

- Run the WebHID UI in Firefox or Safari (requires Chrome, Edge, or another Chromium-based browser over `https://` or `http://localhost`)
- Run the Python CLI on Windows (CLI supports macOS via IOKit/libhidapi and Linux via hidraw; use the WebHID UI on Windows)
- Remap keys, edit VIA/QMK layers, or flash firmware
- Upload more than 36 total animation frames across both slots by default (hardware flash limit; override with `--max-frames` in the CLI if your model supports more)
- Preserve an untouched display slot during an upload (the firmware overwrites display memory on each upload, so provide both slots if you want both populated)

## Getting started

### Web UI (macOS, Linux, Windows)

Open `index.html` over `https://` (for example via GitHub Pages) or serve the directory locally in Chrome or Edge:

```bash
python3 gmkctl.py web --open
```

Click "Connect Keyboard" and select your keyboard. To preview the interface without a keyboard connected, pass `--demo` or append `?demo` to the URL.

On Linux, install the udev rule so Chrome and the CLI can open the hidraw device without root:

```bash
sudo cp 50-gmk.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger
```

### CLI (macOS and Linux)

Requires Python 3.10+. Clock sync, lighting, presets, slot switching, status, and reset use only the Python standard library. Uploading images from the CLI also requires Pillow (`pip install pillow` or `python3-pil`).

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

On macOS the CLI uses IOKit directly (pass `--backend hidapi` if you prefer Homebrew's `libhidapi`). If your keyboard uses a different USB VID/PID, pass `--vid` and `--pid`.

### Hourly clock sync on macOS (launchd)

Save the following to `~/Library/LaunchAgents/com.gmkctl.timesync.plist` (replacing `/path/to/gmkctl.py` with the actual path):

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

Load it with:

```bash
launchctl load ~/Library/LaunchAgents/com.gmkctl.timesync.plist
```

`--if-connected` exits cleanly with status 0 when the keyboard is unplugged.

## Web UI screenshots

![Display tab](docs/web-display.png)

![Lighting tab](docs/web-lighting.png)

![Clock tab](docs/web-clock.png)

## Credits

Protocol details are based on prior reverse engineering by ikkentim (`gmk87-usb-reverse`), Jochen Eisinger (`reference.py`), and Codedgar (`gmk87-node`).

## License

MIT. See [LICENSE](LICENSE).
