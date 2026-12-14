<div align="center">

# ▶ TaktilTV

**Turn any Windows PC + Brave Browser into a real YouTube Smart TV — with native YouTube Cast (DIAL) discovery, 1080p/4K unlock, HQ thumbnails, and a tactile mobile web remote.**

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Windows-10%20%2F%2011-0078D6?style=flat-square&logo=windows&logoColor=white)](#requirements)
[![Browser](https://img.shields.io/badge/Brave-Kiosk%20TV%20Mode-FB542B?style=flat-square&logo=brave&logoColor=white)](https://brave.com/)
[![Dependencies](https://img.shields.io/badge/Core%20Dependencies-Zero-006A63?style=flat-square)](#quick-start)
[![License](https://img.shields.io/badge/License-MIT-9B2F00?style=flat-square)](LICENSE)

</div>

---

## ✨ Preview

<div align="center">
<table>
  <tr>
    <td align="center"><img src="docs/remote-light.png" width="195" alt="Remote Light Mode"/><br/><sub><b>Remote (Light)</b></sub></td>
    <td align="center"><img src="docs/remote-dark.png" width="195" alt="Remote Dark Mode"/><br/><sub><b>Remote (Dark)</b></sub></td>
    <td align="center"><img src="docs/schedule.png" width="195" alt="Sleep Timer & Schedule"/><br/><sub><b>Sleep Schedule</b></sub></td>
    <td align="center"><img src="docs/media.png" width="195" alt="Media & Master Volume"/><br/><sub><b>Media & Volume</b></sub></td>
  </tr>
</table>
</div>

---

## 🚀 Why TaktilTV?

Opening `youtube.com/tv` in a desktop browser usually hits four walls: YouTube blocks desktop User-Agents, caps streams at **480p**, serves blurry **360p thumbnails**, and your phone's YouTube app can't cast to your PC.

**TaktilTV** solves all of that in one lightweight Python script — no Electron bloat, no paid apps, and zero required dependencies:

- **📺 Native YouTube Cast (DIAL + SSDP)** — Your PC appears directly inside the YouTube mobile app's **Cast / Play on TV** list over Wi-Fi.
- **🎬 Fullscreen Kiosk + 1080p/4K Unlock + HQ Thumbnails** — Spoofs a modern Cobalt TV engine, patches `MediaSource.isTypeSupported` to unlock full HD/4K streams, and upgrades blurry `hqdefault` thumbnails to crisp `hq720` via a bundled isolated MV3 extension (`hq-thumbs/`).
- **📱 10-Screen Tactile Phone Remote** — Scan the terminal QR code from iPhone Safari or Android Chrome (works great with *Add to Home Screen*):
  - **D-Pad & Media Controls** with hold-to-repeat arrows and video skip (`Prev` / `Next` / `±10s` / `Captions`).
  - **Touchpad & Gestures** — switch between *TV Swipe Gestures* and *PC Mouse Cursor* (move, click, right-click, 2-finger scroll).
  - **Keyboard & Voice** — type Unicode text straight into YouTube TV search from your phone.
  - **Live Master Volume Sync + On-Screen HUD** — controls Windows Core Audio directly with a floating volume bar over fullscreen video.
  - **Smart Sleep Timer & Recurring Schedules** — quick presets (`15m`, `30m`, `1h`, `2h`), custom daily schedules, 60-second gentle volume fade-out, pre-shutdown warning banner, and shutdown history.
  - **Multi-Monitor Switcher** — pick your monitor from the CLI or move YouTube TV between monitors right from your phone.
  - **Light & Dark Theme** — warm terracotta & teal Material 3 design.
- **🖥️ Clean Interactive CLI** — styled terminal setup with arrow-key monitor picker, live status card, and instant QR code.
- **🔒 Isolated & Local-Only** — uses a separate Brave profile (`brave-tv-profile/`) so your normal browser tabs stay untouched; all control endpoints require an `X-Remote` header to block cross-site requests.

```text
  ╭────────────────────────────────────────────────╮
  │ ▶  TaktilTV                             ● LIVE │
  ├────────────────────────────────────────────────┤
  │ Nama TV    : TV Ruang Keluarga                 │
  │ Monitor    : Monitor 1 (1920×1080)             │
  │ Remote     : http://192.168.1.4:8008           │
  │ Cast Wi-Fi : Aktif (YouTube Cast / DIAL)       │
  ╰────────────────────────────────────────────────╯
```

---

## 📋 Requirements

- **Windows 10 / 11**
- **Python 3.10+**
- **Brave Browser** (auto-detected from standard Windows install paths)
- *(Optional)* `qrcode` package to display the QR code in the terminal:
  ```bash
  pip install -r requirements.txt
  ```

---

## ⚡ Quick Start

1. **Clone the repository**
   ```bash
   git clone https://github.com/Aldebaran-Alif/TaktilTV.git
   cd TaktilTV
   ```

2. **Run `start.bat`** (or `python yt_tv.py`)
   - Enter a custom **TV Name** (or press Enter for default).
   - Pick which **Monitor** to open YouTube TV on using `↑` / `↓` and `Enter`.
   - Allow Python through **Windows Firewall** (Private network) if prompted.

3. **Connect your phone (same Wi-Fi)**
   - **YouTube Cast:** Open the YouTube app → tap the **Cast** icon → select your PC's TV name.
   - **Phone Remote:** Point your phone camera at the QR code in the terminal (or open `http://<PC-IP>:8008` in Safari/Chrome). On iPhone, tap **Share → Add to Home Screen** for an app-like fullscreen remote.

> **Tip:** Press `Alt+F4` to close the fullscreen TV window, or `Ctrl+C` in the terminal to stop TaktilTV.

---

## 🧪 Self-Test

Verify the DIAL server, remote API guards, monitor detection, and Windows audio hook without launching Brave or shutting down your PC:

```bash
python yt_tv.py --selftest
```

---

## 📁 Project Structure

```text
TaktilTV/
├── yt_tv.py              # DIAL/SSDP server, HTTP remote API, Windows audio HUD, CLI
├── remote.html           # 10-screen mobile web remote (Light & Dark themes)
├── start.bat             # UTF-8 Windows launcher
├── requirements.txt      # Optional qrcode dependency
├── hq-thumbs/            # Isolated MV3 extension for Brave TV profile
│   ├── manifest.json
│   ├── hq.js             # Upgrades blurry 480x360 thumbnails to 1280x720
│   └── caps.js           # Patches MediaSource.isTypeSupported to unlock 1080p/4K
└── docs/                 # Remote UI preview screenshots
```

---

## 📝 Notes

- **Browser Voice Button on iPhone:** iOS Safari restricts the Web Speech API on non-HTTPS local LAN URLs (`http://192.168.x.x`). TaktilTV automatically focuses the search input so you can tap the built-in **🎙️ dictation key** on the iPhone keyboard.
- **No Cloud / No Account Required:** Everything runs 100% on your local Wi-Fi network.

---

## 📄 License

Distributed under the [MIT License](LICENSE).
