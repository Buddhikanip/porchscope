# PorchScope

PorchScope is a desktop viewer for one Dahua camera, tested with the **Dahua Hero B1 DH-H5B**. Watch the live feed, aim the camera, review SD recordings and save clips on your computer. Local viewing works without a cloud account, SmartPSS or an internet-facing camera port.

**Network requirement:** For direct viewing, connect your computer and camera to the same local network (home Wi-Fi or wired Ethernet). Standalone remote access by serial number is unverified. [Optional remote viewing](#remote-viewing) requires SmartPSS Lite on the viewing Mac or an authorized DoLynk HLS link.

![PorchScope live view with quality selection, event thumbnails and capture controls](docs/live.png)

*Screenshots use an illustrated demo feed and sample events. No private camera footage is included.*

**Tested hardware** · Dahua Hero B1 DH-H5B on macOS, channel 1. Other models and firmware may expose different features. Windows instructions are included, but Windows hardware testing is still needed. This is an independent project with no affiliation with Dahua.

[Install](#install) · [Connect](#connect) · [Controls](#camera-controls) · [Playback](#sd-playback) · [Events](#events) · [Remote viewing](#remote-viewing) · [Troubleshooting](#troubleshooting)

## Install

Download and extract the repository, or clone it. Install 64-bit Python 3.11 and open a terminal in the folder containing `viewer.py`. Keep the project files together.

### macOS

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python viewer.py
```

For later launches, repeat the last command or double-click **Home Camera.command** if executable.

### Windows PowerShell

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe viewer.py
```

For later launches, repeat the last command. No environment activation is required.

## Connect

1. Join the same trusted network as the camera. Find its private IPv4 address in the router’s connected devices list.
2. Choose **Home network · RTSP**. Enter the camera IP, device username and device password. Your DMSS account password may be different.
3. Choose **Main** for detail or **Sub** for lower bandwidth. Click **Connect**. The live badge reports the actual incoming resolution. On the test H5B, Main delivered 2880 × 1620 and Sub delivered 640 × 360.
4. Click **Unmute** for live sound if available. Double-click video for full screen and press Escape to exit.

![Connection settings for a local camera](docs/setup.png)

### Enable local controls, SD playback and camera alerts

These features check the camera’s IP and hardware address before using the device login. Manual live RTSP viewing works without this file.

Create a plain text file named `frontdoor.local` alongside `viewer.py`. Put your camera’s IPv4 address and **camera Wi-Fi MAC address** on one line separated by a space. Replace both example values.

```text
192.168.1.50 02:00:00:00:00:01
```

Use the MAC shown for the camera in your router, not the router’s own MAC. Reserve the IP in DHCP if possible. The computer must be able to see the camera in its ARP table. A routed VLAN, guest network or client isolation can prevent this. The check helps avoid a wrong device but does not authenticate an untrusted network.

Restart PorchScope. On macOS, **Auto** tries the configured camera first and can fall back to a verified SmartPSS relay. Optional Keychain storage is available in Auto. Leave the password blank to reuse a saved login. **Forget login** removes it for the displayed username.

## Camera controls

Open **Controls** and wait for the arrows to become available. Press once for a small movement. Allow the camera to finish before pressing again.

![Directional pad and orientation settings](docs/controls.png)

- **Camera flipped in DMSS** reverses the movement axes. It starts enabled for a ceiling-mounted camera. Clear it if the camera is upright and the arrows move backwards.
- **Rotate 180°** turns the picture in PorchScope and adjusts the arrows. It also affects new screenshots and recordings. It leaves the camera configuration and original SD footage unchanged.

## SD playback

Open **Playback**, select a past date and time and click **Play 5 min**. The viewer requests up to five minutes from the SD card. The current time picker uses **Sri Lanka time (Asia/Colombo)**. The camera clock should match. Adjust `ZONE` in `camera_panel.py` for a different installation.

![SD playback with a draggable timeline, skip buttons, speed and audio controls](docs/playback.png)

- Drag the timeline, skip 10 or 30 seconds, or pause on a frame. Seeking reconnects to the selected camera timestamp.
- At 1×, select **Unmute** to hear recorded audio. Live audio is silenced during playback. At 2× and 4× the viewer mutes sound and periodically skips ahead if the camera limits delivery to real time.
- **Snapshot** saves a PNG, including while paused. **Record clip** saves a silent MP4 at 1×. Pausing, seeking, changing speed or leaving playback finishes the clip.
- Live and playback captures go to `Movies/Home Camera` inside your home folder. **Go live** returns to the preview.

## Events

Select **Events** while connected. Click an alert to request SD playback starting five seconds earlier. Allow time for the camera to write new recordings.

- Camera events use ONVIF on the verified local network. The available topics depend on firmware and camera settings. PorchScope does not import DMSS history or guarantee person and pet alerts.
- **Motion · Live video** comes from a local frame comparison. Lighting changes, moving branches and camera movement can trigger it. Disable it in Events if it generates too many alerts.
- Desktop notifications require OS permission and a running viewer. The latest 100 alerts and their live thumbnails stay in memory until disconnect. A thumbnail shows the frame available when the alert arrived.

## Remote viewing

- **SmartPSS relay (macOS)** requires SmartPSS Lite running on the viewing Mac. With the device online, click its globe in Devices. Use the number after `rtspport=` in the opened URL, even if the page is blank. Choose the temporary relay mode and enter that port, or leave it blank for automatic detection. The port can change. Relay playback is experimental. Local ONVIF controls are unavailable on this route.
- **DoLynk Cloud Live** accepts a trusted, authorized HTTPS `.m3u8` link. The viewer cannot issue or refresh the link. Treat signed URLs as credentials.
- **Serial-number P2P** is experimental and unverified. It stays hidden without a separate vendor SDK. No SDK binaries are distributed.

### Can I use a browser?

This release is a Python/Qt desktop app. A web edition would need a service with access to the camera or an authorized stream. It could deliver WebRTC for responsive video or HLS for playback and handle camera commands on the server. A static GitHub Pages site alone cannot provide that connection.

## Troubleshooting

- **No video** — Confirm RTSP is enabled and reachable on TCP 554, verify the device login and try Sub. The viewer requests Dahua channel 1.
- **Slow movement** — Try Low quality, check Wi-Fi and compare movement with the camera itself. Network delay, camera response and delayed video are separate issues.
- **Unavailable controls or playback** — Check `frontdoor.local`, the camera’s current address, ONVIF permissions and the SD recording schedule. Use a direct local connection.
- **Missing sound** — Check for an audio track, use 1× playback and verify the selected system output device.

## Privacy and contributions

RTSP and local ONVIF use unencrypted transport. Keep them on a trusted network. Never expose camera ports to the internet or paste camera credentials into an issue. Avoid publishing private configuration, screenshots, recordings, signed links or SDK files. If reporting a problem, include the camera model, OS, connection mode and redacted error text.

## License

PorchScope is released under the [MIT License](LICENSE).
