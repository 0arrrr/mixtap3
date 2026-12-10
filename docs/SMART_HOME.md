# Smart home (Tuya devices)

The optional **Tuya devices** component controls Tuya wifi devices from the
shell over your local network, without the vendor cloud at runtime. It supports
two kinds of device:

- **Lights** (RGB bulbs and strips): on/off, brightness, colour and white
  temperature. They can follow the wallpaper accent colour.
- **Robot vacuums**: start, pause, go back to the dock and set the suction.

Control uses [tinytuya](https://github.com/jasonacox/tinytuya) (the
`python-tinytuya` AUR package) through the helper
`~/.config/quickshell/Scripts/tuya/mixtap3_tuya.py`.

## Enabling

The component is opt-in. Pick **Tuya devices** in the selector
(`mixtap3 components edit`) or add this line to
`~/.config/mixtap3/preferences.conf`:

```text
+tuya
```

Then run `mixtap3 update` to install `python-tinytuya`. The shell watches
`preferences.conf`, so the widget appears as soon as the file changes; the
update restarts the shell anyway.

## Getting the local keys (once)

Tuya devices are controlled locally with a per-device key that only the Tuya
cloud knows. You fetch the keys once:

1. Create a free cloud project at [iot.tuya.com](https://iot.tuya.com)
   (Cloud, Development, Create Cloud Project; pick the data centre of your
   region) and subscribe to the IoT Core and Authorization APIs.
2. In the project, open Devices, Link App Account, and scan the QR code with
   the Smart Life / Tuya Smart app to link the account that owns your devices.
3. Run the wizard, which asks for the project's Access ID and Secret and
   writes `devices.json` and `snapshot.json` to the current directory:

   ```bash
   python -m tinytuya wizard
   ```

4. Import the devices into Mixtap3:

   ```bash
   python ~/.config/quickshell/Scripts/tuya/mixtap3_tuya.py import ./devices.json
   ```

   Lights (Tuya categories `dj`, `dd`, `fwd`, `dc`, `xdd`, `tgq`) and vacuums
   (`sd`) are imported; other devices are listed under `skipped`. When
   `snapshot.json` is next to `devices.json`, the IP address and protocol
   version of each device are taken from it. Importing again merges by device
   id and keeps the names you edited and the `sync_theme` setting.

Delete `devices.json` afterwards if you do not need it: it contains the keys.

### Option B: Smart Life QR login (no developer account)

Skip the cloud project: log in by scanning a QR code with the Smart Life app,
the same login Home Assistant uses. It goes through Tuya's official sharing
SDK (`tuya-device-sharing-sdk`) with Home Assistant's public client id. The SDK
is not in the Arch repositories, so install it in a small virtual environment
once:

```bash
python -m venv --system-site-packages ~/.local/share/mixtap3/tuya-sdk
~/.local/share/mixtap3/tuya-sdk/bin/pip install tuya-device-sharing-sdk qrcode
```

In Smart Life open Me, Settings, Account and Security, User Code, then run:

```bash
~/.local/share/mixtap3/tuya-sdk/bin/python ~/.config/quickshell/Scripts/tuya/tuya_qr_login.py --user-code <CODE> --import
```

Scan the QR code with Smart Life (Me, scan icon at the top right) and confirm.
The script writes `~/tuya-setup/devices.json` (directory 0700, file 0600; an
existing file is kept as `devices.json.bak`) and, with `--import`, imports it.
Keys, tokens and the user id are never printed. Options: `--user-code` (optional: asked interactively when omitted), `--out DIR`,
`--timeout SECONDS`. For faster connections run `python -m tinytuya scan` (or keep the `snapshot.json` from the wizard) in the same folder as `devices.json` before importing, so the LAN IP addresses are known.

## Configuration

`~/.config/mixtap3/tuya.json` (override the path with `MIXTAP3_TUYA_CONFIG`) is
written with mode `0600` because it holds the local keys.

```json
{
  "version": 1,
  "sync_theme": false,
  "devices": [
    {"name": "Light", "type": "light", "id": "...", "key": "...",
     "ip": "192.168.1.50", "version": 3.3},
    {"name": "Vacuum", "type": "vacuum", "id": "...", "key": "...",
     "ip": "192.168.1.51", "version": 3.3,
     "dps": {"power_go": "2", "mode": "3", "status": "5", "battery": "6",
             "suction": "9", "pause": null, "charge": null}}
  ]
}
```

- `name` is what the widget shows; rename it freely.
- `ip` may be omitted or set to `"Auto"`: tinytuya then scans the network,
  which is slower and less reliable than a fixed address.
- `version` is the Tuya protocol version (3.1, 3.3, 3.4 or 3.5).
- `dps` maps what the vacuum can do to the Tuya data point numbers of your
  model. The import fills it from the function codes the wizard found
  (`switch_go`/`power_go`, `mode`, `status`, `electricity_left`, `suction`,
  `pause`, `switch_charge`). Use `null` for a function the model does not
  have. Without a `pause` point, pause sends `power_go = false`; without a
  `charge` point, dock sends `mode = "chargego"`. To find the numbers of an
  unusual model, look at the `mapping` of the device in `devices.json`.

## Widget and keybinds

The widget is named `smarthome` and shows each device with its controls.

- `CTRL + ALT + H` toggles the Smart home widget.
- `SUPER + ALT + L` toggles the lights (all lights on or off, without opening
  the widget).

All keybinds are also listed in the in-shell cheat sheet (`SUPER + K`).

## Theme sync

Theme sync is **off by default**. Turn it on with the "Sync light with
wallpaper" switch in the widget or with the command below. When `sync_theme`
is on, every theme change (new wallpaper or scheme) sets the lights that are
**on** to the new accent colour. Lights that are off are left alone and never
turned on. The update runs in the background and never delays the theme.

Quick successive theme changes are serialised: the newest colour is stored in
`~/.cache/mixtap3/tuya_sync_color` and the helpers take a lock, so the lights
always end on the latest accent.

```bash
python ~/.config/quickshell/Scripts/tuya/mixtap3_tuya.py config sync_theme on|off
```

## Command line

Every command prints one JSON object; failures print
`{"ok": false, "error": "..."}` and exit with status 1.

```bash
mixtap3_tuya.py status
mixtap3_tuya.py light [--device NAME] on|off|toggle|brightness PCT|color HEX|white [--temp PCT]
mixtap3_tuya.py vacuum [--device NAME] start|pause|dock|suction LEVEL
mixtap3_tuya.py sync-theme --color HEX [--force]   # applied immediately, by hand
mixtap3_tuya.py config sync_theme on|off
mixtap3_tuya.py import PATH
```

## Limits

- Vacuums have no map, rooms or zones: only start, pause, dock and suction.
- Re-pairing a device in the Tuya app changes its local key; run the wizard and
  `import` again.
- Reserve a fixed IP for each device in your router (DHCP reservation) so the
  `ip` in the config stays valid.
- Devices on another network or VLAN are not reachable; the shell and the
  devices must be on the same LAN.

## Troubleshooting

- Run `mixtap3_tuya.py status`. `"installed": false` means `python-tinytuya`
  is missing; `"configured": false` means there are no devices in the config.
- A device with `"online": false` shows the reason in `error`. "Unable to
  connect" usually means a wrong or changed IP address; check the router.
- Errors about decrypting or invalid data mean a wrong `key` or `version`:
  try `3.4` or `3.5` for newer devices, or fetch the keys again.
- Only one local connection at a time is accepted by many devices: close other
  apps that control them locally (Home Assistant, the Tuya app on the LAN).
