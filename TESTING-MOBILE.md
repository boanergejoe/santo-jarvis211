# Mobile / dashboard verification

Automated checks live in this repo under [`tests/`](tests/) — they are not in a
temporary folder. Run all of them with the project interpreter:

```bash
python tests/run_all.py
```

That script installs nothing. It runs `py_compile`, `node --check`, the PWA
route smoke test, the versioned protocol/ticket/revocation test, paired-device
persistence, and the real Chromium browser suite. First-time browser setup:

```bash
pip install -r requirements.txt
python -m playwright install chromium
```

Use `SANTO_SKIP_BROWSER=1 python tests/run_all.py` on a machine where Chromium
cannot be installed; the Python-side checks still run.

## What the automated suite covers

- Responsive shell at 320, 359, **360**, 375, 390, 600, 768, 1024, 1440 and
  844×390 CSS pixels: no horizontal document **or body** overflow, controls on
  screen.
- Manual pairing, persistent device token, renewal after a simulated desktop
  restart, revocation, and QR pairing.
- One-time WebSocket tickets; the bearer token is verified absent from socket
  URLs. A failed ticket request on a current server is verified to retry rather
  than leak the token; the legacy token URL is allowed only when discovery
  explicitly advertises an old desktop, and is announced in the log.
- Command failure state, text preservation and retry; dropped sockets;
  distinct offline/reconnecting states; remote confirmations.
- Upload failure and cancel; service-worker shell cache; encryption-notice
  dismissal.
- Microphone: starts with fake media, survives a dropped socket and a hidden
  tab, resumes visibly, and stops on explicit action or permission denial.

## What still needs a physical device

Browser automation cannot prove iOS Safari or Android Chrome behavior with real
hardware, OS permissions, battery policy or input methods. Run this checklist
on both platforms and record the results.

| # | Check | Android Chrome | iOS Safari |
|---|---|---|---|
| 1 | Install from the HTTPS address via browser menu; icon appears; app opens full-screen | ☐ | ☐ |
| 2 | First launch: mic permission prompt; **Allow** starts voice; **Deny** shows a clear message and no recording state | ☐ | ☐ |
| 3 | Revoke mic permission in OS settings, then retry; app explains how to re-enable | ☐ | ☐ |
| 4 | Assistant audio plays through the phone; per-device mute stops only the phone, not desktop speakers | ☐ | ☐ |
| 5 | On-screen keyboard opens: footer stays above it; input and Send remain usable; closing keyboard restores layout | ☐ | ☐ |
| 6 | Speak with the tab visible, then switch apps / lock the screen / return: note whether the browser kept recording and whether the UI message matches reality | ☐ | ☐ |
| 7 | Drop the desktop network mid-voice: mic is held, then reconnects and resumes without a second tap | ☐ | ☐ |
| 8 | Airplane mode: status reads Offline; commands fail visibly; returning online reconnects | ☐ | ☐ |
| 9 | Upload a photo and a large file; cancel mid-upload; confirm the file arrives or is marked failed | ☐ | ☐ |
| 10 | Ask the desktop for a shutdown/restart/Wi-Fi confirmation; approve and deny from the phone | ☐ | ☐ |
| 11 | Browser text at 200%, with a screen reader: every control has a name, focus is visible, status changes are announced | ☐ | ☐ |
| 12 | With reduced motion enabled, animations stop but controls still work | ☐ | ☐ |
| 13 | Pair, restart the desktop app, confirm automatic renewal; revoke devices and confirm the phone is unpair | ☐ | ☐ |
| 14 | Apply a PWA update notice; shell refreshes without losing pairing | ☐ | ☐ |

### Recording results

Add a short note per device with OS/browser version, HTTPS method (LAN tunnel
or reverse proxy), and any deviation. Background capture is explicitly
best-effort: a browser may suspend it regardless of this app's behavior.
Guaranteeing native-style background recording needs a native client with a
foreground service, which is a separate project.
