# Dependency inventory

`requirements.txt` was **not changed** by this work. No library was added for
the audit fixes, policy context, WhatsApp refusal helper, Ollama manager or the
Phase 12 engineering expansion. Build123D, OpenCascade/OCP and Three.js are
deliberately **not** installed or vendored.

| Area | Declared libraries | Used by |
|---|---|---|
| UI / audio | PyQt6, numpy, sounddevice | `gui/`, `core/hologram.py`, audio loops |
| Gemini Live | google-genai, httpx | `main.py`, `core/gemini.py`, providers |
| Web / search | requests, certifi, beautifulsoup4, playwright, yt-dlp | web tools, HUD video, browser tests |
| Automation | pyautogui, pyperclip | desktop actions (worker threads) |
| Vision / media | pillow, opencv-python, mss | camera, screen capture, OCR fallback; Pillow also generates the 21 shared brand assets |
| System | psutil, send2trash, python-pptx | metrics, recoverable deletes, documents |
| Remote dashboard | fastapi, uvicorn, cryptography, python-multipart, qrcode | `dashboard/`, `core/tls.py` |
| Telegram gateway | python-telegram-bot==22.8 | `gateway/` (polling, text-only) |
| Windows-only | comtypes, pycaw, win10toast, pywin32, wmi, pywinauto | OS integration and accessibility tree |
| Plugin extras | google-api-python-client, google-auth-oauthlib, tinytuya, paho-mqtt, openpyxl, youtube-transcript-api, pygetwindow | installed up front, imported at point of use |
| Hardware/docs | ddgs, pdfplumber, PyPDF2, python-docx, pynvml | search, documents, GPU readouts |
| Optional | faster-whisper, piper-tts, openwakeword, mediapipe | local hearing/speaking/wake word/hand landmarks |

## Dependency-free components

- **Hologram and gesture scene:** PyQt6 + numpy only; software QPainter, no
  OpenGL, WebGL or GPU requirement.
- **Mobile avatar:** Canvas2D in `mobile/avatar.js`, no WebGL.
- **Event bus, policy, confirmation, Ollama manager:** standard library plus
  existing config manager. `core.ollama` uses `urllib`; `psutil` is optional.
- **Second Brain:** Python stdlib JSON/regex; no vector database.
- **Project Lab CAD core:** standard library plus already-declared numpy.
  Parametric meshes, validation, STL/3MF/SVG and the faceted STEP writer are
  local code; the interactive preview uses Canvas2D-style Qt drawing, not a new
  3-D browser framework.
- **Holographic states and brand assets:** `core/states.py` is Qt-free stdlib;
  `core/brand_assets.py` uses only Pillow (already declared) and stdlib. No
  OpenGL, WebGL, CDN, Qt widget or new dependency is used for either.

## Explicitly not bundled

- Ollama model weights — downloaded by the user through the manager.
- VoiceStudio weights or engine — external adapter only.
- MediaPipe hand model — optional `SANTO_HAND_MODEL`; no footage leaves the PC.
- Webcam frames, personal WhatsApp session data, calendar tokens in git.

Dead code note: `core/llm_client.py` contains an unchecked `subprocess.DEVNULL`
pattern, but it has no callers. It is documented in `docs/MODULES.md` rather
than deleted without an explicit decision.
