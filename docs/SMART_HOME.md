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

Then run `mixtap3 update` to install `python-tinytuya`, prepare the login
environment (see below) and install the shutdown service. The shell watches
`preferences.conf`, so the widget appears as soon as the file changes; the
update restarts the shell anyway.

## Log in from the Smart home window (easiest)

Open the Smart home widget (`CTRL + ALT + H`). While no devices are configured
it shows a login screen instead of the device list:

1. In Smart Life open Me, Settings, Account and Security, User Code and type
   the code into the window.
2. Press **Generate QR**. The window draws a QR code; scan it with Smart Life
   (Me, scan icon at the top right) and confirm. A countdown shows the time
   left (180 s); **Cancel** goes back, **Retry** asks for a new code.
3. The devices are imported into `tuya.json` and the window switches to the
   normal device view.

**Log in again** in the settings under the devices repeats the same flow, for
example after re-pairing a device (its local key changes).

The login uses Tuya's official sharing SDK, which is not in the Arch
repositories. `mixtap3 install` and `mixtap3 update` create a small virtual
environment for it at `~/.local/share/mixtap3/tuya-sdk` (best effort: a failure
only warns). If it is missing, the window creates it the first time you log in
("Preparing the Tuya login (first time only)"). Keys, tokens and the user id
never reach the window or the logs; the helper imports the devices itself.

The sections below describe the same login on the command line and the
cloud-project alternative.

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
once. The installer and the Smart home window do this for you; to do it by
hand (or with the helper: `python3 tuya_qr_login.py --json --setup`):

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
`--timeout SECONDS`, `--json` (the machine-readable mode the window uses: one
JSON event per line, `qr`, `waiting`, `done` or `error`; the devices file goes
to a private temporary folder and is removed after the import), `--check` and
`--setup` (see above). For faster connections run `python -m tinytuya scan` (or keep the `snapshot.json` from the wizard) in the same folder as `devices.json` before importing, so the LAN IP addresses are known.

## Configuration

`~/.config/mixtap3/tuya.json` (override the path with `MIXTAP3_TUYA_CONFIG`) is
written with mode `0600` because it holds the local keys.

```json
{
  "version": 1,
  "sync_theme": false,
  "sync_mode": "wallpaper",
  "custom_color": "#ff6a00",
  "off_on_shutdown": true,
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
  which is slower and less reliable than a fixed address. You do not need to
  fill it in: the LAN address and protocol version are discovered
  automatically and cached in this file (on import, or the first time the
  device answers), and they are refreshed if the address changes (for
  example after a DHCP lease change).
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
**on** to a colour. Lights that are off are left alone and never turned on.
The update runs in the background and never delays the theme.

Quick successive theme changes are serialised: the newest colour is stored in
`~/.cache/mixtap3/tuya_sync_color` and the helpers take a lock, so the lights
always end on the latest colour.

### Colour modes

Lights do not have to follow the wallpaper exactly. `sync_mode` (the "Light
colour" choice in the widget, enabled while sync is on) picks the colour:

- `wallpaper` (default, also used when the key is missing): the theme accent.
- `complementary`: the complementary accent of the scheme.
- `custom`: a fixed colour, `custom_color` (`#rrggbb`), chosen with the
  swatches or the hex field in the widget. It is applied right away to the
  lights that are on, and theme changes then leave the lights alone.

Switching back to `wallpaper` or `complementary` takes effect at the next theme
change.

```bash
python ~/.config/quickshell/Scripts/tuya/mixtap3_tuya.py config sync_theme on|off
python ~/.config/quickshell/Scripts/tuya/mixtap3_tuya.py config sync_mode wallpaper|complementary|custom
python ~/.config/quickshell/Scripts/tuya/mixtap3_tuya.py config custom_color '#ff6a00'
```

## Lights off at shutdown

With `off_on_shutdown` on (the default; "Turn lights off on shutdown" in the
widget) every configured light is turned off when the computer powers off,
reboots or halts. The installer writes the system unit
`/etc/systemd/system/mixtap3-tuya-shutdown.service` (with sudo) and enables it
when the Tuya component is enabled; disabling the component and running
`mixtap3 update` removes it again. The unit runs as your user, is ordered after
`network-online.target` so the network is still up when it stops, and its
`ExecStop` runs `mixtap3_tuya.py shutdown-hook` with a 15 s limit. The hook
only acts when systemd reports the system is stopping, so restarting the
service by hand does nothing, it waits at most 8 s for the lights and it never
delays or fails the shutdown.

```bash
python ~/.config/quickshell/Scripts/tuya/mixtap3_tuya.py config off_on_shutdown on|off
```

## Command line

Every command prints one JSON object; failures print
`{"ok": false, "error": "..."}` and exit with status 1.

```bash
mixtap3_tuya.py status
mixtap3_tuya.py light [--device NAME] on|off|toggle|brightness PCT|color HEX|white [--temp PCT]
mixtap3_tuya.py vacuum [--device NAME] start|pause|dock|suction LEVEL
mixtap3_tuya.py sync-theme --color HEX [--force]   # applied immediately, by hand
mixtap3_tuya.py config sync_theme|off_on_shutdown on|off
mixtap3_tuya.py config sync_mode wallpaper|complementary|custom
mixtap3_tuya.py config custom_color HEX
mixtap3_tuya.py shutdown-hook                      # used by the systemd unit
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
