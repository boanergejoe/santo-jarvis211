"""
dashboard/server.py — S.A.N.T.O Local HTTP Dashboard

Serves the installable phone app from mobile/ on the same origin as the API,
and bridges phone commands, files and audio to the desktop session. HTTP is the
default; HTTPS can be switched on in settings (a self-signed certificate is
generated automatically). Commands are additionally encrypted with AES-256-GCM
under a key derived from the pairing code with PBKDF2, on origins where the
browser exposes crypto.subtle. WebSockets normally authenticate with a
short-lived, one-time ticket instead of a bearer token in the query string;
the token query parameter stays supported for older installs.

Wire messages are versioned in dashboard/protocol.py. Binary frames on the
phone socket are PCM16 mono 16 kHz: inbound from the phone is microphone audio,
outbound from the desktop is assistant speech for the phone to play.

Install deps:  pip install fastapi "uvicorn[standard]" cryptography
"""

import asyncio
import base64
import hashlib
import json
import re
import secrets
import socket
import string
import threading
import time
from pathlib import Path

_DEPS_OK = False
try:
    from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request
    from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
    import uvicorn
    _DEPS_OK = True
except ImportError:
    pass

# python-multipart is required for file uploads — optional dependency
_UPLOAD_OK = False
try:
    from fastapi import UploadFile, File as FastAPIFile
    _UPLOAD_OK = True
except Exception:
    pass

# Single versioned protocol for the desktop, the PWA and any native client.
try:
    from .protocol import (
        PROTOCOL_VERSION, AUDIO_SAMPLE_RATE, AUDIO_CHANNELS, AUDIO_SAMPLE_WIDTH,
        AUDIO_FRAME_MS, envelope, parse_inbound,
    )
except ImportError:  # running the file directly rather than as dashboard.server
    from protocol import (  # type: ignore
        PROTOCOL_VERSION, AUDIO_SAMPLE_RATE, AUDIO_CHANNELS, AUDIO_SAMPLE_WIDTH,
        AUDIO_FRAME_MS, envelope, parse_inbound,
    )

BASE_DIR    = Path(__file__).resolve().parent.parent
# The phone app is a first-class module of its own: mobile/. It is served from
# the same origin as the API so the token never travels in a URL and no CORS
# exception is needed. dashboard/ stays the desktop-side HTTP bridge.
STATIC_DIR  = BASE_DIR / "mobile"
# The port people TYPE, and the port the app actually runs on.
#
# They are not the same, and that is the fix for the most confusing failure
# this dashboard had. A bare `192.168.1.108:8000` typed into a phone browser is
# tried over HTTP; against a TLS listener that means the connection is accepted,
# found to carry no handshake, and closed — which Chrome reports as "refused to
# connect". The server is running perfectly and the user is told it is off.
#
# So the port people reach for answers in the protocol they reach for it with,
# and sends them one hop to the secure one. The QR code carries the secure URL
# directly, so it never takes the hop.
PORT        = 8000      # HTTP, redirects to SECURE_PORT
SECURE_PORT = 8001      # HTTPS, the dashboard itself
MAX_UPLOAD_MB = 500


def _make_uploads_dir() -> Path:
    """Return (and create) the cross-platform uploads folder."""
    for candidate in [
        Path.home() / "Downloads" / "S.A.N.T.O Uploads",
        Path.home() / "Documents" / "S.A.N.T.O Uploads",
        BASE_DIR / "uploads",
    ]:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
        except Exception:
            pass
    return BASE_DIR / "uploads"


UPLOADS_DIR = _make_uploads_dir()

def _get_gemini_key() -> str | None:
    try:
        import json as _json
        with open(BASE_DIR / "config" / "api_keys.json", "r", encoding="utf-8") as f:
            return _json.load(f).get("gemini_api_key")
    except Exception:
        return None

_KEY_CHARS = [c for c in (string.ascii_uppercase + string.digits)
              if c not in ('O', 'I', 'L', '0', '1')]

# ── AES-256-CBC ───────────────────────────────────────────────────────────────
_AES_SALT = b'SANTO-DASHBOARD-v1'


# Rounds for the pairing key -> AES key derivation.
#
# WHY THIS IS NOT ONE ROUND OF SHA-256, WHICH IS WHAT IT WAS
#     The pairing key is short because a person has to read it off a screen and
#     type it into a phone. Eight characters from a 31-letter alphabet is about
#     forty bits — fine against someone guessing at the login endpoint, which
#     is rate limited below, and NOT fine against someone who captured one
#     encrypted command and can guess offline as fast as their GPU allows.
#
#     At one round of SHA-256 that offline search is seconds. PBKDF2 at 200k
#     rounds makes each guess about five orders of magnitude more expensive
#     while costing this server ~80 ms once per session, at pairing time, where
#     nobody is waiting on a millisecond.
_KDF_ROUNDS = 200_000


def _derive_key(session_key: str) -> bytes:
    """Pairing key → 32-byte AES-256 key, deliberately slowly. See _KDF_ROUNDS."""
    return hashlib.pbkdf2_hmac(
        "sha256", session_key.encode("utf-8"), _AES_SALT, _KDF_ROUNDS, dklen=32
    )


def _decrypt(aes_key: bytes, enc_b64: str) -> str:
    """Decrypt base64(nonce[12] ‖ ciphertext‖tag) with AES-256-GCM.

    GCM RATHER THAN THE CBC THIS REPLACES
        CBC has no authentication. It hides a message and does nothing to stop
        one being CHANGED: an attacker on the same network can flip bits in the
        ciphertext and the server decrypts whatever falls out, with no way to
        tell. For a channel whose whole purpose is carrying commands to an
        assistant that opens applications and sends messages, "the text was
        secret" is the smaller half of what matters — "the text is the one that
        was sent" is the other half, and CBC never provided it.

        GCM authenticates as it decrypts. A single altered byte raises
        InvalidTag and the request is refused rather than obeyed.

    The old CBC path is not kept as a fallback on purpose. An attacker who can
    choose which format the server accepts can simply choose the weak one, and
    a downgrade left available is a downgrade that will be used.
    """
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    raw = base64.b64decode(enc_b64)
    if len(raw) < 13:
        raise ValueError("ciphertext too short to contain a nonce")
    nonce, payload = raw[:12], raw[12:]
    return AESGCM(aes_key).decrypt(nonce, payload, None).decode("utf-8")


_BLOCK_CACHE = None


def blocking_firewall_rules() -> list:
    """Inbound Windows BLOCK rules aimed at the interpreter running this app.

    Public, read-only and never elevated, so the interface can warn about the
    one failure that is invisible from inside the app: a block rule overrides
    every allow rule, so the server listens correctly and the phone still
    cannot reach it. Empty on every other platform and whenever nothing is
    blocked.

    -> [(rule name, program path), ...]
    """
    import sys
    if sys.platform != "win32":
        return []

    # Cached for the process. Reading every inbound rule costs about a second,
    # and this is called from the Qt thread when the Remote Control panel
    # opens — a second of frozen interface every time, for an answer that only
    # changes when somebody edits their firewall.
    global _BLOCK_CACHE
    if _BLOCK_CACHE is not None:
        return _BLOCK_CACHE
    import os
    import subprocess

    py_exe = sys.executable
    sibling = os.path.join(
        os.path.dirname(py_exe),
        "pythonw.exe" if py_exe.lower().endswith("python.exe") else "python.exe")
    wanted = {py_exe.lower()}
    if os.path.exists(sibling):
        wanted.add(sibling.lower())

    found: list = []
    try:
        r = subprocess.run(
            ["netsh", "advfirewall", "firewall", "show", "rule",
             "name=all", "dir=in", "verbose"],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=20,
        )
        name = program = None
        for line in r.stdout.splitlines():
            if line.startswith("Rule Name:"):
                name = line.split(":", 1)[1].strip()
                program = None
            elif line.startswith("Program:"):
                program = line.split(":", 1)[1].strip().lower()
            elif line.startswith("Action:"):
                if (name and program and program in wanted
                        and line.split(":", 1)[1].strip().lower() == "block"
                        and (name, program) not in found):
                    found.append((name, program))
    except Exception as exc:
        print(f"[Dashboard] could not read the firewall rules: {exc}")
    _BLOCK_CACHE = found
    return found


_ACCESS_ASKED = False


def report_network_access(*ports: int) -> bool:
    """Read-only, never elevated: can a phone reach the dashboard? Prints why
    not. Called at startup instead of fixing anything.

    WHY STARTUP NO LONGER FIXES IT
        It used to repair the firewall on every launch, and repairing it needs
        administrator rights — so the app greeted people with Windows' "allow
        this app to make changes to your device?" dialog before it had done
        anything. On a machine where a Windows firewall popup had once been
        cancelled, that block rule came back and so did the dialog, every
        single start. For an open-source app that is the worst first
        impression available: an unexplained request for admin. The repair now
        happens only when somebody opens REMOTE CONTROL — the one feature that
        needs it — where the dialog has an obvious reason.
    """
    import sys
    if sys.platform != "win32":
        return True
    try:
        blocked = blocking_firewall_rules()
    except Exception:
        return True
    if blocked:
        print("[Dashboard] Windows Firewall is blocking this Python from the "
              "network — the phone dashboard will not connect until that is "
              "fixed. Open REMOTE CONTROL to fix it (Windows will ask once).")
        return False
    return True


def fix_network_access(*ports: int) -> None:
    """Make the dashboard reachable from the phone — at most once per run,
    and only because the user asked for the phone dashboard."""
    global _ACCESS_ASKED
    if _ACCESS_ASKED:
        return
    _ACCESS_ASKED = True
    _ensure_network_access(*ports)


def _ensure_network_access(*ports: int) -> None:
    """Cross-platform, best-effort: open port in the OS firewall for LAN access.

    Runs in a background thread. Only ever reached through fix_network_access,
    i.e. from the user opening REMOTE CONTROL — never at startup.

    Windows : writes a .bat file, runs it elevated via Windows ShellExecuteW
              (native UAC dialog, guaranteed to appear). One-time setup.
    macOS   : osascript admin dialog if the Application Firewall is on.
    Linux   : pkexec GUI → sudo -n → prints manual command as fallback.
    """
    import sys, subprocess, os, tempfile, threading

    # ── Windows ──────────────────────────────────────────────────────────────
    if sys.platform == "win32":
        import ctypes, time

        # Every port in one pass. Called once per port, this asked for
        # elevation once per port — two UAC dialogs for one dashboard, and two
        # racing .bat files whose output interleaved into contradictory
        # messages on the console.
        port_rules = {pt: f"S.A.N.T.O Dashboard Port {pt}" for pt in ports}
        prog_rule  = "S.A.N.T.O Dashboard Python"

        # BOTH interpreters, because the app runs under either one.
        #
        # THIS IS THE BUG THAT MADE THE PHONE UNREACHABLE FROM THE SHORTCUT.
        #     Started from an editor the app runs under `python.exe`. The
        #     desktop shortcut targets `pythonw.exe`, so that there is no
        #     console window — a different executable, and Windows Firewall
        #     rules are per-executable. Allowing one said nothing about the
        #     other, and the symptom was a dashboard that worked when launched
        #     one way and "refused to connect" when launched the other, on the
        #     same machine and the same network.
        py_exe = sys.executable
        _sibling = os.path.join(os.path.dirname(py_exe),
                                "pythonw.exe" if py_exe.lower().endswith("python.exe")
                                else "python.exe")
        py_exes = [py_exe] + ([_sibling] if os.path.exists(_sibling) else [])

        def _netsh_rule_exists(name: str) -> bool:
            try:
                r = subprocess.run(
                    ["netsh", "advfirewall", "firewall", "show", "rule", f"name={name}"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5,
                )
                return r.returncode == 0 and "No rules match" not in r.stdout
            except Exception:
                return False

        def _network_is_public() -> bool:
            try:
                r = subprocess.run(
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                     "(Get-NetConnectionProfile | "
                     "Where-Object {$_.NetworkCategory -eq 'Public'} | "
                     "Measure-Object).Count"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=6,
                )
                return r.stdout.strip() not in ("", "0")
            except Exception:
                return False

        # One implementation, at module scope — see blocking_firewall_rules().
        # There were briefly two, and they disagreed about their return type,
        # which surfaced as 'too many values to unpack' in the error path.
        blocked      = blocking_firewall_rules()
        missing_ports = [pt for pt, nm in port_rules.items()
                         if not _netsh_rule_exists(nm)]
        need_prog    = not _netsh_rule_exists(prog_rule)
        if _network_is_public():
            print("[Dashboard] This network is set to Public in Windows, which "
                  "blocks phones on it. If it is your own network, set it to "
                  "Private in Settings > Network & internet. S.A.N.T.O will not "
                  "change that for you — on public Wi-Fi it would expose this "
                  "computer.")
        need_private = False

        if blocked:
            print(f"[Dashboard] Windows is BLOCKING inbound connections to "
                  f"{', '.join(sorted(set(os.path.basename(e) for e in py_exes)))} "
                  f"({len(blocked)} block rule(s)). Your phone cannot reach the "
                  f"dashboard until those are removed — asking for permission "
                  f"to do that now.")

        if not missing_ports and not need_prog and not need_private and not blocked:
            return  # already fully configured

        # Build a .bat file — netsh + powershell, runs fast when elevated
        bat_lines = ["@echo off"]
        if need_private:
            bat_lines.append(
                'powershell -NoProfile -NonInteractive -Command "'
                'Get-NetConnectionProfile | '
                "Where-Object {$_.NetworkCategory -eq 'Public'} | "
                'Set-NetConnectionProfile -NetworkCategory Private"'
            )
        for pt in missing_ports:
            bat_lines.append(
                f'netsh advfirewall firewall add rule '
                f'name="{port_rules[pt]}" protocol=TCP dir=in '
                f'localport={pt} action=allow'
            )
        # Remove the blocks FIRST. Adding an allow rule beside a block rule
        # changes nothing at all — Windows resolves the conflict in the block's
        # favour — so this is the line that actually fixes the connection.
        for rule_name in blocked:
            bat_lines.append(
                f'netsh advfirewall firewall delete rule '
                f'name="{rule_name}" dir=in'
            )

        if need_prog or blocked:
            # One allow rule per interpreter. `add rule` with an existing name
            # appends rather than replacing, so deleting first keeps this from
            # accumulating a new copy on every launch.
            bat_lines.append(
                f'netsh advfirewall firewall delete rule name="{prog_rule}" dir=in'
            )
            for exe in py_exes:
                bat_lines.append(
                    f'netsh advfirewall firewall add rule '
                    f'name="{prog_rule}" dir=in action=allow '
                    f'program="{exe}" enable=yes'
                )

        # Say what will be attempted, so a UAC prompt nobody expected has a
        # reason attached to it in the terminal.
        if blocked:
            print("[Dashboard] The Windows prompt about to appear is S.A.N.T.O "
                  "removing those block rules. Declining it leaves the phone "
                  "dashboard unreachable, and nothing else is affected.")

        bat_body = "\r\n".join(bat_lines) + "\r\n"
        fd, bat_path = tempfile.mkstemp(suffix=".bat", prefix="jarvis_fw_")
        try:
            os.write(fd, bat_body.encode("mbcs"))   # Windows cmd.exe expects ANSI
            os.close(fd)
        except Exception:
            try:
                os.close(fd)
            except Exception:
                pass
            return

        # ── Try running directly (succeeds when already admin) ────────────────
        try:
            r = subprocess.run(
                [bat_path], capture_output=True, timeout=8, shell=True
            )
            if r.returncode == 0:
                print(f"[Dashboard] Firewall configured for {', '.join(str(pt) for pt in ports)}.")
                try:
                    os.unlink(bat_path)
                except Exception:
                    pass
                return
        except Exception:
            pass

        # ── ShellExecuteW: native UAC elevation (most reliable on Windows) ────
        # ShellExecuteW with verb "runas" always shows the UAC dialog regardless
        # of UAC level settings. Non-blocking — uvicorn is already running.
        print("[Dashboard] One-time network setup required.")
        print("[Dashboard] >>> A Windows security dialog will appear — click 'Yes' <<<")
        try:
            ret = ctypes.windll.shell32.ShellExecuteW(
                None,       # hwnd  (no parent window)
                "runas",    # verb  (request elevation)
                bat_path,   # file  (our .bat)
                None,       # params
                None,       # working dir
                0,          # SW_HIDE (run without a visible cmd window)
            )
            if int(ret) > 32:
                # ShellExecuteW returns immediately; bat finishes in ~1 second.
                # Sleep briefly so the rules are in place before the first retry.
                time.sleep(2)
                # CHECK, DO NOT ASSUME. ShellExecuteW succeeding means the
                # dialog was accepted, not that netsh did what was asked — and
                # the whole point of this release is not to report an outcome
                # nobody looked at.
                still = blocking_firewall_rules()
                if still:
                    print("[Dashboard] ⚠️  Windows is STILL blocking inbound "
                          "connections to this interpreter.")
                    print("[Dashboard] ⚠️  Remove these by hand in Windows "
                          "Defender Firewall > Inbound Rules: "
                          + ", ".join(sorted({n for n, _ in still})))
                else:
                    print(f"[Dashboard] Network setup complete — "
                          f"{', '.join(str(pt) for pt in ports)} open.")
                    print("[Dashboard] Refresh your phone browser to connect.")
            else:
                print("[Dashboard] Setup was not allowed.")
                if blocked:
                    print("[Dashboard] Your phone CANNOT reach the dashboard "
                          "until this is done: Windows has block rules for "
                          + ", ".join(sorted({n for n, _ in blocked}))
                          + " which override every allow rule.")
                    print("[Dashboard] Either restart S.A.N.T.O and accept the "
                          "prompt, or delete those rules in Windows Defender "
                          "Firewall > Inbound Rules.")
                else:
                    print("[Dashboard] Phone connections may fail until S.A.N.T.O "
                          "is run as Administrator.")
        except Exception as e:
            print(f"[Dashboard] Firewall setup error: {e}")
        finally:
            # Cleanup after the bat has had time to run
            def _cleanup(path: str) -> None:
                time.sleep(5)
                try:
                    os.unlink(path)
                except Exception:
                    pass
            threading.Thread(target=_cleanup, args=(bat_path,), daemon=True).start()
        return

    # ── macOS ─────────────────────────────────────────────────────────────────
    if sys.platform == "darwin":
        fw_ctl = "/usr/libexec/ApplicationFirewall/socketfilterfw"
        try:
            r = subprocess.run(
                [fw_ctl, "--getglobalstate"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5,
            )
            if "disabled" in r.stdout.lower():
                return  # firewall off — nothing to do

            py = sys.executable
            listed = subprocess.run(
                [fw_ctl, "--listapps"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5,
            )
            if py in listed.stdout:
                return  # already allowed

            print("[Dashboard] One-time network setup — enter your password in the macOS dialog.")
            subprocess.run(
                ["osascript", "-e",
                 f'do shell script "{fw_ctl} --add {py} && {fw_ctl} --unblockapp {py}"'
                 f' with administrator privileges'],
                timeout=60,
            )
        except Exception:
            pass  # macOS firewall is off by default — silent failure is fine
        return

    # ── Linux ─────────────────────────────────────────────────────────────────
    def _privileged(cmd: list[str]) -> bool:
        for prefix in (["pkexec"], ["sudo", "-n"]):
            try:
                r = subprocess.run(prefix + cmd, capture_output=True, timeout=30)
                if r.returncode == 0:
                    return True
            except Exception:
                pass
        return False

    try:  # ufw
        r = subprocess.run(["ufw", "status"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5)
        if "active" in r.stdout.lower():
            if _privileged(["ufw", "allow", f"{port}/tcp"]):
                print(f"[Dashboard] ufw: port {port} allowed.")
            else:
                print(f"[Dashboard] Run manually:  sudo ufw allow {port}/tcp")
            return
    except FileNotFoundError:
        pass

    try:  # firewalld
        r = subprocess.run(
            ["firewall-cmd", "--state"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5,
        )
        if "running" in r.stdout.lower():
            ok = (_privileged(["firewall-cmd", "--add-port", f"{port}/tcp", "--permanent"])
                  and _privileged(["firewall-cmd", "--reload"]))
            if ok:
                print(f"[Dashboard] firewalld: port {port} allowed.")
            else:
                print(f"[Dashboard] Run manually:  sudo firewall-cmd --add-port={port}/tcp --permanent && sudo firewall-cmd --reload")
            return
    except FileNotFoundError:
        pass

    try:  # iptables (not persistent but works until reboot)
        r = subprocess.run(["iptables", "-L", "INPUT", "-n"], capture_output=True, timeout=5)
        if r.returncode == 0:
            if _privileged(["iptables", "-A", "INPUT", "-p", "tcp", "--dport", str(port), "-j", "ACCEPT"]):
                print(f"[Dashboard] iptables: port {port} opened.")
            else:
                print(f"[Dashboard] Run manually:  sudo iptables -A INPUT -p tcp --dport {port} -j ACCEPT")
    except FileNotFoundError:
        pass  # no iptables means firewall is probably off — nothing to do




# ── helpers ───────────────────────────────────────────────────────────────────

def _local_ip() -> str:
    """Return the best LAN-facing IPv4 address, no internet required."""
    # Method 1: route trick (fast, works when internet is available)
    for probe in ("8.8.8.8", "1.1.1.1", "192.168.1.1"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.5)
            s.connect((probe, 80))
            ip = s.getsockname()[0]
            s.close()
            if not ip.startswith("127."):
                return ip
        except Exception:
            pass

    # Method 2: hostname resolution (works offline on most systems)
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if not ip.startswith("127."):
            return ip
    except Exception:
        pass

    # Method 3: enumerate all interfaces (fully offline, no external deps)
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and not ip.startswith("169.254."):
                return ip
    except Exception:
        pass

    return "127.0.0.1"


def _ensure_certs() -> bool:
    """
    Make sure config/certs holds a TLS key pair, generating a self-signed one the
    first time the dashboard runs.

    The pair is deliberately NOT shipped in the repository. A private key that
    every user downloads is the same as having no private key at all: anyone can
    present a certificate that matches it. Generating locally gives each install
    its own key, costs about a second, and happens exactly once.

    Returns True when a usable pair exists afterwards; False leaves the caller on
    plain HTTP, which still works — the QR code simply encodes http:// instead.
    """
    certs = BASE_DIR / "config" / "certs"
    key_p = certs / "santo.key"
    crt_p = certs / "santo.crt"
    if key_p.exists() and crt_p.exists():
        return True

    try:
        import datetime
        import ipaddress
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
    except ImportError:
        print("[Dashboard] cryptography not installed — serving over plain HTTP.")
        print("[Dashboard] For HTTPS run:  pip install cryptography")
        return False

    try:
        certs.mkdir(parents=True, exist_ok=True)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

        who = x509.Name([
            x509.NameAttribute(NameOID.COMMON_NAME, "S.A.N.T.O Dashboard"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "S.A.N.T.O"),
        ])

        # The SAN has to cover every address the phone might use: the LAN IP the
        # QR code encodes, plus localhost when testing on the machine itself.
        alt = [x509.DNSName("localhost"),
               x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))]
        try:
            lan = _local_ip()
            if not lan.startswith("127."):
                alt.append(x509.IPAddress(ipaddress.IPv4Address(lan)))
        except Exception:
            pass          # no LAN address resolvable — localhost entries still work

        # Timezone-aware UTC: datetime.utcnow() is deprecated from Python 3.12 on,
        # and the builder normalises aware values to UTC itself.
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(who)
            .issuer_name(who)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=3650))
            .add_extension(x509.SubjectAlternativeName(alt), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(key, hashes.SHA256())
        )

        key_p.write_bytes(key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        ))
        crt_p.write_bytes(cert.public_bytes(serialization.Encoding.PEM))

        try:
            import os as _os
            _os.chmod(key_p, 0o600)   # best effort — largely a no-op on Windows
        except Exception:
            pass

        print(f"[Dashboard] Generated a self-signed certificate for this machine: {certs}")
        return True
    except Exception as e:
        print(f"[Dashboard] Certificate generation failed ({e}) — serving over plain HTTP.")
        return False


def _read(name: str) -> str:
    return (STATIC_DIR / name).read_text(encoding="utf-8")


def _console_store():
    """The shared Stark Console store, imported only when a console route is used."""
    from core import console
    return console.store()


# ── DashboardServer ───────────────────────────────────────────────────────────

# How long an auth token stays valid, and how many failed logins an address
# gets before it has to wait.
#
# The old code had neither. A token, once issued, worked until the process
# ended — no expiry, no logout — and /login accepted unlimited guesses at the
# pairing key as fast as a script could send them. Eight characters is a large
# space, but "large" is not the same as "let them try forever": the point of a
# limit is that an attacker's cost grows while a person who mistypes their key
# twice never notices it exists.
_TOKEN_TTL_SECONDS = 12 * 3600
_LOGIN_MAX_TRIES   = 6
_LOGIN_WINDOW      = 300.0      # seconds the counter looks back over
_LOGIN_LOCKOUT     = 300.0      # seconds an address waits after using them up


class _Throttle:
    """Failed-attempt counter, per client address.

    Deliberately tiny and in memory: it protects a pairing key that is itself
    only alive for ten minutes, so nothing here needs to survive a restart.
    Successful logins clear the count, which keeps a household on one address
    from locking itself out because somebody fumbled the code once.
    """

    def __init__(self):
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def blocked_for(self, who: str) -> float:
        """Seconds this address must wait, or 0."""
        now = time.time()
        with self._lock:
            tries = [t for t in self._fails.get(who, []) if now - t < _LOGIN_WINDOW]
            self._fails[who] = tries
            if len(tries) < _LOGIN_MAX_TRIES:
                return 0.0
            return max(0.0, _LOGIN_LOCKOUT - (now - tries[-1]))

    def record_failure(self, who: str) -> None:
        with self._lock:
            self._fails.setdefault(who, []).append(time.time())

    def clear(self, who: str) -> None:
        with self._lock:
            self._fails.pop(who, None)


class DashboardServer:

    def __init__(self, persist_devices: bool = True):
        # Tests pass False so they never touch the user's real paired devices.
        self._persist_devices             = persist_devices
        self._ip                          = _local_ip()
        # token -> issued-at. A set had no way to expire anything; this does,
        # and `_auth` sweeps as it reads so nothing has to run a timer.
        self._tokens: dict[str, float]    = {}
        self._token_keys: dict[str, str]  = {}   # auth_token → session_key
        self._aes_cache:  dict[str, bytes]= {}   # session_key → AES bytes
        self._clients: set[WebSocket]     = set()
        self._history: list[dict]         = []
        self._command_queue               = asyncio.Queue()
        self._wake_callback               = None
        self._connect_callback            = None
        self._pending_keys: dict[str, float] = {}
        self._throttle                    = _Throttle()
        # device_token → {session_key, ...}. Loaded from config so a restart
        # does not unpair every phone; tests can opt out of persistence.
        self._device_sessions: dict[str, dict] = self._load_device_sessions()
        self._phone_audio_queue: asyncio.Queue    = asyncio.Queue(maxsize=200)
        # Unified phone sockets and per-device state. device_id is chosen by the
        # phone (or derived from its token) and is deliberately independent of
        # the bearer token, so a device keeps its mute/wake settings across a
        # token refresh.
        self._phone_sockets: dict[str, WebSocket] = {}
        self._phone_devices: dict[str, dict]      = {}
        self._token_devices: dict[str, str]       = {}
        # Short-lived auth token → long-lived device token. This is the link
        # that lets a revoke find every live session belonging to one phone,
        # and lets a reconnect update that phone's friendly record.
        self._token_device_tokens: dict[str, str] = {}
        # Irreversible actions can be confirmed on the phone as well as the HUD.
        self._confirm_waiters: dict[str, asyncio.Future] = {}
        self._confirm_callback                   = None
        self._sleep_callback                     = None
        # The Stark Console mutates shared data through an async callback into
        # main.py, so live chat state and gestures stay owned by one thread.
        self._console_callback                   = None
        # Short-lived, single-use WebSocket tickets. The bearer token itself
        # stays out of the socket URL for clients that support tickets.
        self._ws_tickets: dict[str, dict]         = {}
        self._uploads_dir                 = UPLOADS_DIR
        # Set by serve() when the port could not be taken, so the UI can say
        # why the QR code leads nowhere instead of showing it regardless.
        self._bind_error: str = ""
        self._login_html                  = _read("login.html")
        self._app_html                    = _read("index.html")
        self.app                          = self._build_app()

    # ── one-time key management ───────────────────────────────────────────

    def new_key(self, expiry_secs: int = 600) -> str:
        now = time.time()
        self._pending_keys = {k: v for k, v in self._pending_keys.items() if v > now}
        key = ''.join(secrets.choice(_KEY_CHARS) for _ in range(8))
        self._pending_keys[key] = now + expiry_secs
        return key

    @staticmethod
    def _ssl_enabled() -> bool:
        """Is HTTPS switched on? Off unless the user asked for it.

        WHY THE DEFAULT IS PLAIN HTTP, AFTER A RELEASE THAT MADE TLS MANDATORY
            The certificate has to be self-signed — there is no certificate
            authority on earth that will vouch for 192.168.1.108 — and a phone
            treats a self-signed certificate as an attack. Chrome shows a
            full-page interstitial; a QR scanner that opens links in its own
            in-app browser often shows nothing at all and offers no way to
            proceed, because those views deliberately have no "Advanced" button.

            So the practical result of requiring TLS was a dashboard nobody
            could reach, which is not a more secure product than one they can.
            The pairing key, the rate limit, the token expiry and the
            revoke-all-devices fix are all unaffected and all still apply.

            What IS lost over plain HTTP is the AES-GCM layer, because
            `crypto.subtle` does not exist outside a secure context. The page
            says so on its own badge rather than pretending, and commands then
            travel the local network in clear — which is what this dashboard
            did for every release before this one.

            Turn it on with "dashboard_https": true in config/api_keys.json if
            the network is one where that matters; the certificate is generated
            automatically and you will have to accept it once per device.
        """
        try:
            import json as _json
            with open(BASE_DIR / "config" / "api_keys.json", "r",
                      encoding="utf-8") as f:
                if not _json.load(f).get("dashboard_https"):
                    return False
        except Exception:
            return False
        certs = BASE_DIR / "config" / "certs"
        return (certs / "santo.key").exists() and (certs / "santo.crt").exists()

    @staticmethod
    def _public_https_url() -> str:
        """Configured tunnel/reverse-proxy origin for the QR code, if any."""
        try:
            from memory.config_manager import get_dashboard_public_url
            return get_dashboard_public_url()
        except Exception:
            return ""

    def get_url(self) -> str:
        """The full URL the QR code carries — always with its scheme, so a
        scanner never has to guess."""
        public = self._public_https_url()
        if public:
            return public
        if self._ssl_enabled():
            return f"https://{self._ip}:{SECURE_PORT}"
        return f"http://{self._ip}:{PORT}"

    def get_manual_url(self) -> str:
        """What to type into a phone browser by hand.

        Points at the redirect port when TLS is on, because a bare `ip:port`
        typed into a browser is tried over HTTP — and HTTP against the TLS port
        looks exactly like the server being switched off. The redirector speaks
        HTTP, so it answers, and sends the browser on to the secure page.
        """
        public = self._public_https_url()
        if public:
            # A bare host would make some browsers try http:// first, which a
            # tunnel with a real certificate may not answer.
            return public
        return f"{self._ip}:{PORT}"

    def _load_device_sessions(self) -> dict:
        if not self._persist_devices:
            return {}
        try:
            from memory.config_manager import get_paired_devices
            return get_paired_devices()
        except Exception as exc:
            print(f"[Dashboard] Could not load paired devices: {exc}")
            return {}

    def _persist_device_sessions(self) -> None:
        if not self._persist_devices:
            return
        try:
            from memory.config_manager import save_paired_devices
            save_paired_devices(self._device_sessions)
        except Exception as exc:
            print(f"[Dashboard] Could not save paired devices: {exc}")

    def _aes_key(self, session_key: str) -> bytes:
        if session_key not in self._aes_cache:
            self._aes_cache[session_key] = _derive_key(session_key)
        return self._aes_cache[session_key]

    def _decrypt(self, token: str, enc_b64: str) -> str | None:
        sk = self._token_keys.get(token)
        if not sk:
            return None
        try:
            return _decrypt(self._aes_key(sk), enc_b64)
        except Exception:
            return None

    def _device_id(self, token: str) -> str:
        """Stable identity for a session, independent of its bearer token."""
        dev = self._token_devices.get(token)
        if not dev:
            dev = "d-" + hashlib.sha256(token.encode("utf-8")).hexdigest()[:12]
            self._token_devices[token] = dev
        return dev

    def set_device_mute(self, device_id: str, muted: bool) -> None:
        """Mute assistant speech playback on one phone, not on the desktop."""
        self._phone_devices.setdefault(device_id, {})["muted"] = bool(muted)

    # ── per-device management ────────────────────────────────────────────

    @staticmethod
    def _public_device_id(dev_tok: str, record: dict | None = None) -> str:
        """A stable, non-secret handle for a remembered device.

        The device token is a credential: it can renew a session after a
        restart. It is never sent to the UI or accepted as a revoke target.
        Records written by older releases have no id; deriving it from the
        token keeps them manageable without rewriting config at startup.
        """
        stored = (record or {}).get("public_id", "")
        if isinstance(stored, str) and stored.startswith("dev-"):
            return stored
        return "dev-" + hashlib.sha256(dev_tok.encode("utf-8")).hexdigest()[:12]

    def _find_device_token(self, public_id: str) -> str:
        for dev_tok, record in self._device_sessions.items():
            if self._public_device_id(dev_tok, record) == public_id:
                return dev_tok
        return ""

    def _device_list(self, mine_token: str = "") -> list[dict]:
        """Describe every remembered device without exposing any credential.

        `session_key` and `device_token` are deliberately absent: this list is
        shown on the HUD and returned by an authenticated read, and neither
        needs to carry the ability to reconnect as that device.
        """
        mine_dev = self._token_device_tokens.get(mine_token, "")
        out = []
        for dev_tok, record in self._device_sessions.items():
            dev_id = str(record.get("device_id", ""))
            name = str(record.get("label") or record.get("device_name") or "")
            out.append({
                "id": self._public_device_id(dev_tok, record),
                "name": name[:64],
                "method": str(record.get("name", "")),
                "device_id": dev_id,
                "last_seen": float(record.get("last_seen", 0) or 0),
                "connected": bool(dev_id and dev_id in self._phone_sockets),
                "muted": bool(self._phone_devices.get(dev_id, {}).get("muted")),
                "self": bool(mine_dev and dev_tok == mine_dev),
            })
        out.sort(key=lambda d: (not d["connected"], -d["last_seen"],
                                d["name"].lower()))
        return out

    def rename_device(self, public_id: str, label: str) -> dict | None:
        """Give one remembered device a name a person can recognise."""
        dev_tok = self._find_device_token(public_id)
        record = self._device_sessions.get(dev_tok)
        if record is None:
            return None
        # Keep `name` as the pairing method ("manual"/"qr"). `label` is the
        # human's own name, so renaming never destroys how it was paired.
        record["label"] = str(label or "").strip()[:64]
        self._persist_device_sessions()
        return {"id": public_id, "name": record["label"]}

    async def _drop_live_tokens(self, tokens) -> tuple[int, int]:
        """Invalidate live sessions, tickets and sockets for these tokens."""
        doomed = {t for t in tokens if t}
        if not doomed:
            return 0, 0
        # Look the ids up BEFORE removing the token→device mapping.
        devices = {self._token_devices.get(t) or self._device_id(t)
                   for t in doomed}
        for t in doomed:
            self._tokens.pop(t, None)
            self._token_keys.pop(t, None)
            self._token_devices.pop(t, None)
            self._token_device_tokens.pop(t, None)
        self._ws_tickets = {
            ticket: entry for ticket, entry in self._ws_tickets.items()
            if entry.get("token") not in doomed
        }
        sockets = [(dev, ws) for dev, ws in list(self._phone_sockets.items())
                   if dev in devices]
        for dev, ws in sockets:
            self._phone_sockets.pop(dev, None)
            self._phone_devices.pop(dev, None)
            asyncio.create_task(ws.close(code=4001))
        return len(doomed), len(sockets)

    async def revoke_all_devices(self, mine_token: str = "") -> dict:
        """Revoke every paired device; keep the caller's own session alive."""
        count = len(self._device_sessions)
        doomed = [t for t in self._tokens if t != mine_token]
        revoked, ended = await self._drop_live_tokens(doomed)
        self._device_sessions.clear()
        self._persist_device_sessions()
        return {"ok": True, "revoked": count, "sessions_ended": revoked,
                "sockets_closed": ended}

    async def revoke_device(self, public_id: str,
                            mine_token: str = "") -> dict | None:
        """Revoke one named device and every session it opened."""
        dev_tok = self._find_device_token(public_id)
        if not dev_tok or dev_tok not in self._device_sessions:
            return None
        if mine_token and self._token_device_tokens.get(mine_token) == dev_tok:
            return {"ok": False, "error": "You cannot revoke this device."}
        doomed = [t for t, dt in self._token_device_tokens.items()
                  if dt == dev_tok]
        revoked, ended = await self._drop_live_tokens(doomed)
        self._device_sessions.pop(dev_tok, None)
        self._persist_device_sessions()
        return {"ok": True, "revoked": 1, "sessions_ended": revoked,
                "sockets_closed": ended}

    # ── one-time WebSocket tickets ──────────────────────────────────────

    def new_ws_ticket(self, token: str, ttl: float = 30.0) -> str:
        """Issue a ticket usable once, within `ttl` seconds, for one socket."""
        now = time.time()
        self._ws_tickets = {
            t: v for t, v in self._ws_tickets.items() if v["expires"] > now
        }
        ticket = secrets.token_urlsafe(24)
        self._ws_tickets[ticket] = {"token": token, "expires": now + ttl}
        return ticket

    def consume_ws_ticket(self, ticket: str) -> str | None:
        """Burn a ticket and return its token, or None if used/expired."""
        entry = self._ws_tickets.pop((ticket or "").strip(), None)
        if not entry or entry["expires"] < time.time():
            return None
        return entry["token"]

    # ── callbacks ────────────────────────────────────────────────────────

    def set_wake_callback(self, fn) -> None:
        self._wake_callback = fn

    def set_connect_callback(self, fn) -> None:
        self._connect_callback = fn

    def set_confirm_callback(self, fn) -> None:
        """fn(key, accepted) — called when a phone answers a HUD prompt."""
        self._confirm_callback = fn

    def set_sleep_callback(self, fn) -> None:
        self._sleep_callback = fn

    async def request_confirmation(self, key: str, title: str, detail: str,
                                   timeout: float = 90.0) -> bool:
        """Ask every phone to confirm an irreversible action; wait for an answer.

        The desktop HUD stays authoritative; this only mirrors the prompt so a
        phone-only user is not locked out of shutdown/restart/Wi-Fi controls.
        """
        if not self._phone_sockets:
            return False
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        self._confirm_waiters[key] = fut
        try:
            await self.broadcast(envelope(
                "confirm_request", key=key, title=title, detail=detail,
                timeout=int(timeout),
            ))
            return await asyncio.wait_for(fut, timeout=timeout)
        except Exception:
            return False
        finally:
            self._confirm_waiters.pop(key, None)

    async def clear_confirmation(self, key: str = "") -> None:
        """Retract a prompt (the HUD was answered or the action expired)."""
        if not self._phone_sockets:
            return
        if key:
            fut = self._confirm_waiters.pop(key, None)
            if fut and not fut.done():
                fut.cancel()
        else:
            for fut in self._confirm_waiters.values():
                if not fut.done():
                    fut.cancel()
            self._confirm_waiters.clear()
        await self.broadcast(envelope("confirm_clear", key=key))

    def set_console_callback(self, fn) -> None:
        """`fn(action, payload)` is awaited in main.py for live console actions."""
        self._console_callback = fn

    async def clear_history(self) -> None:
        """Forget the phone replay buffer and tell every client to do the same."""
        self._history = []
        await self.broadcast(envelope("history_clear", text="Chat history cleared"))

    async def console_state(self) -> None:
        """Push the shared console snapshot to every connected surface."""
        try:
            from core import console
            await self.broadcast(envelope("console_state", state=console.snapshot()))
        except Exception as e:
            print(f"[Console] could not broadcast state: {e}")

    # ── broadcast ────────────────────────────────────────────────────────

    async def broadcast(self, msg: dict) -> None:
        """Send a versioned JSON event to every phone (old and new sockets)."""
        msg = dict(msg)
        msg.setdefault("v", PROTOCOL_VERSION)
        # Confirmation prompts are live state, not conversation history.
        if msg.get("type") not in ("confirm_request", "confirm_clear", "history_clear"):
            self._history.append(msg)
            if len(self._history) > 300:
                self._history = self._history[-300:]
        dead: set[WebSocket] = set()
        targets = list(self._clients)
        targets += [ws for ws in self._phone_sockets.values() if ws not in self._clients]
        for ws in targets:
            try:
                await ws.send_json(msg)
            except Exception:
                dead.add(ws)
        self._clients -= dead
        for dev, ws in list(self._phone_sockets.items()):
            if ws in dead:
                self._phone_sockets.pop(dev, None)

    async def broadcast_audio(self, pcm: bytes) -> None:
        """Stream assistant PCM16 audio to every unmuted phone.

        Audio is never added to the replay history — no client should hear a
        sentence again after reconnecting. Binary frames are the audio; the
        format is announced once with `audio_format` when the socket opens.
        """
        if not pcm:
            return
        dead: list[str] = []
        for dev, ws in list(self._phone_sockets.items()):
            if self._phone_devices.get(dev, {}).get("muted"):
                continue
            try:
                await ws.send_bytes(pcm)
            except Exception:
                dead.append(dev)
        for dev in dead:
            self._phone_sockets.pop(dev, None)

    # ── FastAPI app ───────────────────────────────────────────────────────

    def _build_app(self) -> "FastAPI":
        app = FastAPI(docs_url=None, redoc_url=None)

        @app.middleware("http")
        async def _never_cache_secrets(request: Request, call_next):
            # Pairing pages embed tokens in inline scripts for the QR flow and
            # API replies carry them in JSON. None of that belongs in a cache.
            response = await call_next(request)
            path = request.url.path
            if (path in ("/", "/login", "/auto-login")
                    or path.startswith("/api/")
                    or path.startswith("/uploads/")):
                response.headers["Cache-Control"] = "no-store"
            return response

        def _valid(tok: str) -> bool:
            """Is this token live? Expired ones are dropped as they are found,
            which keeps the sweep free and needs no background timer."""
            if not tok:
                return False
            issued = self._tokens.get(tok)
            if issued is None:
                return False
            if time.time() - issued > _TOKEN_TTL_SECONDS:
                self._tokens.pop(tok, None)
                self._token_keys.pop(tok, None)
                return False
            return True

        def _auth(req: Request) -> bool:
            return _valid(req.headers.get("authorization", "")
                          .removeprefix("Bearer ").strip())

        def _ws_token(token: str = "", ticket: str = "") -> str:
            """Authenticate a socket with a one-time ticket or legacy token."""
            if ticket:
                ticketed = self.consume_ws_ticket(ticket)
                if ticketed and _valid(ticketed):
                    return ticketed
            tok = (token or "").strip()
            return tok if _valid(tok) else ""

        def _who(req: Request) -> str:
            """The client address a throttle counts against."""
            return (getattr(getattr(req, "client", None), "host", "") or "unknown")

        @app.get("/login", response_class=HTMLResponse)
        async def login_page():
            return HTMLResponse(self._login_html)

        # ── Installable web app (PWA) shell ────────────────────────────────
        # These are static files only. No pairing key, token, message or
        # command is ever served from a cached path — the service worker in
        # sw.js follows the same rule.
        @app.get("/manifest.webmanifest", include_in_schema=False)
        async def pwa_manifest():
            return FileResponse(STATIC_DIR / "manifest.webmanifest",
                                media_type="application/manifest+json")

        @app.get("/core.js", include_in_schema=False)
        async def pwa_core():
            return FileResponse(STATIC_DIR / "core.js",
                                media_type="application/javascript")

        @app.get("/avatar-mesh.js", include_in_schema=False)
        async def pwa_avatar_mesh():
            # The same measured head geometry the desktop HUD uses, exported
            # from core/avatar_mesh.py. Static so the offline PWA keeps it.
            return FileResponse(STATIC_DIR / "avatar-mesh.js",
                                media_type="application/javascript")

        @app.get("/avatar.js", include_in_schema=False)
        async def pwa_avatar():
            return FileResponse(STATIC_DIR / "avatar.js",
                                media_type="application/javascript")

        @app.get("/sw.js", include_in_schema=False)
        async def pwa_worker():
            return FileResponse(STATIC_DIR / "sw.js",
                                media_type="application/javascript",
                                headers={"Service-Worker-Allowed": "/",
                                         "Cache-Control": "no-cache"})

        for _icon in ("icon-192.png", "icon-512.png", "icon-180.png",
                      "icon-maskable-192.png", "icon-maskable-512.png"):
            def _icon_route(name: str = _icon):
                async def _serve():
                    return FileResponse(STATIC_DIR / name, media_type="image/png")
                return _serve
            app.add_api_route(f"/{_icon}", _icon_route(),
                              methods=["GET"], include_in_schema=False)

        @app.get("/santo.svg", include_in_schema=False)
        async def pwa_master_icon():
            # The same identity master the raster sizes are generated from.
            return FileResponse(STATIC_DIR / "santo.svg",
                                media_type="image/svg+xml")

        _HOLOGRAM_ALLOWED = {
            "jarvis_core_cyan.png",
            "jarvis_core_gold.png",
            "jarvis_male_hologram.png",
            "jarvis_male_hologram_purple.png",
            "jarvis_male_hologram_gold.png",
        }

        @app.get("/hologram/{name}", include_in_schema=False)
        async def hologram_asset(name: str):
            if name not in _HOLOGRAM_ALLOWED:
                return JSONResponse({"error": "Not found"}, status_code=404)
            path = STATIC_DIR / "hologram" / name
            if not path.is_file():
                return JSONResponse({"error": "Not found"}, status_code=404)
            return FileResponse(path, media_type="image/png")

        @app.get("/", response_class=HTMLResponse)
        async def index():
            # Auth is handled client-side via sessionStorage bearer token.
            # Server-side header auth can't work here because browser navigations
            # don't send custom headers (location.href doesn't carry Authorization).
            html = (self._app_html
                    .replace("__IP__", self._ip)
                    .replace("__PORT__", str(PORT)))
            return HTMLResponse(html)

        @app.post("/login")
        async def login(req: Request):
            who  = _who(req)
            wait = self._throttle.blocked_for(who)
            if wait > 0:
                # 429 rather than 401 on purpose: it tells an honest user why
                # their correct key was refused, and it tells a script that
                # guessing is not working.
                return JSONResponse(
                    {"ok": False,
                     "error": f"Too many attempts. Try again in "
                              f"{int(wait) + 1} seconds."},
                    status_code=429,
                )
            body    = await req.json()
            entered = str(body.get("pin", "")).strip().upper()
            now     = time.time()
            if entered in self._pending_keys and self._pending_keys[entered] > now:
                self._throttle.clear(who)
                del self._pending_keys[entered]          # one-time use
                tok = secrets.token_urlsafe(32)
                dev_tok = secrets.token_urlsafe(32)
                self._tokens[tok] = time.time()
                self._token_keys[tok] = entered
                self._token_device_tokens[tok] = dev_tok
                self._aes_key(entered)                   # pre-derive & cache
                # Manual pairing now gets the same persistent device token as
                # the QR flow, so the phone can renew after a desktop restart.
                self._device_sessions[dev_tok] = {
                    "session_key": entered, "name": "manual", "label": "",
                    "device_id": "", "last_seen": now,
                    "public_id": self._public_device_id(dev_tok),
                }
                self._persist_device_sessions()
                if self._connect_callback:
                    self._connect_callback()
                asyncio.create_task(self.broadcast(
                    {"type": "sys", "text": "Remote connection established."}
                ))
                # Bearer token in response body — no cookies needed (works on any browser/HTTP)
                return JSONResponse({"ok": True, "token": tok,
                                     "device_token": dev_tok})
            self._throttle.record_failure(who)
            return JSONResponse({"ok": False, "error": "Invalid or expired key"},
                                status_code=401)

        @app.get("/auto-login")
        async def auto_login(key: str = ""):
            """QR code target — validates one-time key, creates session, redirects phone."""
            now = time.time()
            if not key or key not in self._pending_keys or self._pending_keys[key] <= now:
                return HTMLResponse("""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width">
<style>
  body{background:#07090f;color:#dde3ed;font-family:sans-serif;
       display:flex;align-items:center;justify-content:center;height:100vh;margin:0;text-align:center}
  h2{color:#f87171;margin-bottom:12px}p{color:#5e6a7e;font-size:14px}
</style></head>
<body><div><h2>Link Expired</h2>
<p>Press <strong style="color:#dde3ed">Remote Control</strong> in S.A.N.T.O to get a new QR code.</p>
</div></body></html>""")

            del self._pending_keys[key]
            tok     = secrets.token_urlsafe(32)
            dev_tok = secrets.token_urlsafe(32)
            self._tokens[tok] = time.time()
            self._token_keys[tok] = key
            self._token_device_tokens[tok] = dev_tok
            self._aes_key(key)
            self._device_sessions[dev_tok] = {
                "session_key": key, "name": "qr", "label": "",
                "device_id": "", "last_seen": now,
                "public_id": self._public_device_id(dev_tok),
            }
            self._persist_device_sessions()

            if self._connect_callback:
                self._connect_callback()
            asyncio.create_task(self.broadcast(
                {"type": "sys", "text": "Remote connection established via QR code."}
            ))

            return HTMLResponse(f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width">
<style>
  body{{background:#07090f;color:#dde3ed;font-family:sans-serif;
       display:flex;align-items:center;justify-content:center;height:100vh;margin:0;text-align:center}}
  p{{color:#5e6a7e;font-size:14px}}
</style></head>
<body>
<script>
  sessionStorage.setItem('santo_token','{tok}');
  sessionStorage.setItem('santo_key','{key}');
  localStorage.setItem('santo_device_token','{dev_tok}');
  setTimeout(function(){{location.replace('/')}},400);
</script>
<p>Connecting to S.A.N.T.O…</p>
</body></html>""")

        @app.post("/api/ws-ticket")
        async def ws_ticket_ep(req: Request):
            """Issue a single-use ticket for /ws/phone.

            A WebSocket cannot send an Authorization header from a browser, and
            a bearer token in the query string leaks through proxy logs and
            history. The ticket is a random, 30-second, one-time replacement.
            Clients without this route still fall back to ?token=.
            """
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            token = req.headers.get("authorization", "").removeprefix("Bearer ").strip()
            return JSONResponse({
                "ok": True, "v": PROTOCOL_VERSION,
                "ticket": self.new_ws_ticket(token),
                "expires_in": 30,
            })

        @app.post("/api/device-login")
        async def device_login_ep(req: Request):
            """Return a fresh auth token for a previously paired device token."""
            try:
                body = await req.json()
            except Exception:
                return JSONResponse({"ok": False}, status_code=400)
            dev_tok = (body.get("device_token") or "").strip()
            if not dev_tok or dev_tok not in self._device_sessions:
                return JSONResponse({"ok": False}, status_code=401)
            record = self._device_sessions[dev_tok]
            session_key = record["session_key"]
            record["last_seen"] = time.time()
            self._persist_device_sessions()
            tok = secrets.token_urlsafe(32)
            self._tokens[tok] = time.time()
            self._token_keys[tok] = session_key
            self._token_device_tokens[tok] = dev_tok
            self._aes_key(session_key)
            if self._connect_callback:
                self._connect_callback()
            asyncio.create_task(self.broadcast(
                {"type": "sys", "text": "Known device reconnected automatically."}
            ))
            return JSONResponse({"ok": True, "token": tok, "key": session_key})

        @app.get("/api/devices")
        async def list_devices(req: Request):
            """Named, safe-to-display list of remembered phones.

            No session key, device token or pairing key appears here: an
            authenticated read must not hand out the credentials it lists.
            """
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            mine = req.headers.get("authorization", "").removeprefix("Bearer ").strip()
            return JSONResponse({"ok": True, "devices": self._device_list(mine)})

        @app.post("/api/devices/{public_id}/rename")
        async def rename_device(public_id: str, req: Request):
            """Give one remembered device a name a person can recognise."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            try:
                body = await req.json()
            except Exception:
                return JSONResponse({"ok": False}, status_code=400)
            changed = self.rename_device(public_id, str(body.get("name", "")))
            if changed is None:
                return JSONResponse({"error": "Unknown device"}, status_code=404)
            return JSONResponse({"ok": True, **changed})

        @app.post("/api/devices/{public_id}/revoke")
        async def revoke_device(public_id: str, req: Request):
            """Forget one device and end every session that device opened."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            mine = req.headers.get("authorization", "").removeprefix("Bearer ").strip()
            result = await self.revoke_device(public_id, mine)
            if result is None:
                return JSONResponse({"error": "Unknown device"}, status_code=404)
            if not result.get("ok"):
                return JSONResponse(result, status_code=400)
            return JSONResponse(result)

        @app.post("/api/revoke-devices")
        async def revoke_devices(req: Request):
            """Invalidate all persistent device tokens (admin action)."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            # ALSO drop the live tokens, which this did not do. The caller's
            # token is kept, or pressing the button would log out the person
            # who pressed it. Tickets minted before the revocation and sockets
            # already open must not outlive it either.
            mine = req.headers.get("authorization", "").removeprefix("Bearer ").strip()
            return JSONResponse(await self.revoke_all_devices(mine))

        @app.get("/api/discovery")
        async def discovery():
            """LAN discovery for the PWA and future native Android clients.

            Deliberately contains no token and no pairing key: it identifies the
            desktop and publishes the protocol/audio contract so a client can
            adapt without guessing. The phone normally arrives here through the
            QR code, which is still the only thing it needs to type/scan.
            """
            use_ssl = self._ssl_enabled()
            return JSONResponse({
                "v": PROTOCOL_VERSION,
                "type": "discovery",
                "name": "S.A.N.T.O",
                "https": use_ssl,
                "port": SECURE_PORT if use_ssl else PORT,
                "protocol": PROTOCOL_VERSION,
                "features": {
                    "ws_tickets": True,
                    "bidirectional_audio": True,
                    "remote_confirmation": True,
                },
                "audio": {
                    "codec": "pcm16",
                    "sample_rate": AUDIO_SAMPLE_RATE,
                    "channels": AUDIO_CHANNELS,
                    "sample_width": AUDIO_SAMPLE_WIDTH,
                },
            })

        @app.get("/api/desktop-settings")
        async def desktop_settings(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            try:
                from memory.config_manager import desktop_settings_summary
                data = desktop_settings_summary()
            except Exception:
                data = {}
            try:
                # Live policy rules and a names-only credential inventory.
                # `snapshot()` deliberately omits pending banners and local paths.
                from core.security import snapshot as security_snapshot
                data["security"] = security_snapshot()
            except Exception:
                data["security"] = {}
            return JSONResponse(data, headers={"Cache-Control": "no-store"})

        # ── Stark Console: one shared surface for desktop, PWA and APK ──────

        @app.get("/api/console")
        async def console_snapshot(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            try:
                from core import console
                return JSONResponse(console.snapshot(), headers={"Cache-Control": "no-store"})
            except Exception as e:
                return JSONResponse({"error": str(e)}, status_code=500)

        @app.get("/api/console/work-log")
        async def console_work_log(req: Request):
            """The explanation of what the assistant actually did, newest first."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            try:
                return JSONResponse(_console_store().work_log(),
                                    headers={"Cache-Control": "no-store"})
            except Exception as e:
                return JSONResponse({"error": str(e)}, status_code=500)

        @app.delete("/api/console/work-log")
        async def console_clear_work_log(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            response = await _console_result(_console_store().clear_work_log)
            if response.status_code == 200:
                await self.console_state()
            return response

        async def _console_result(fn, *args, **kwargs):
            try:
                return JSONResponse({"ok": True, "result": fn(*args, **kwargs)})
            except (ValueError, KeyError) as e:
                return JSONResponse({"error": str(e)}, status_code=400)
            except Exception as e:
                return JSONResponse({"error": f"{type(e).__name__}: {e}"}, status_code=500)

        @app.post("/api/console/settings")
        async def console_settings(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            body = await req.json()
            response = await _console_result(_console_store().update_settings, **body)
            if response.status_code == 200:
                await self.console_state()
            return response

        @app.post("/api/console/tasks")
        async def console_add_task(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            body = await req.json()
            response = await _console_result(
                _console_store().add_daily_task,
                body.get("goal", ""), body.get("time", ""),
                agent=body.get("agent") or "general",
                minutes=int(body.get("minutes") or 10),
                deliver=body.get("deliver") or "silent",
            )
            if response.status_code == 200:
                await self.console_state()
            return response

        @app.post("/api/console/tasks/{task_id}/run")
        async def console_run_task(task_id: str, req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            response = await _console_result(_console_store().run_daily_task, task_id)
            if response.status_code == 200:
                await self.console_state()
            return response

        @app.post("/api/console/tasks/{task_id}")
        async def console_update_task(task_id: str, req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            body = await req.json()
            response = await _console_result(_console_store().update_daily_task, task_id, **body)
            if response.status_code == 200:
                await self.console_state()
            return response

        @app.delete("/api/console/tasks/{task_id}")
        async def console_delete_task(task_id: str, req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            response = await _console_result(_console_store().delete_daily_task, task_id)
            if response.status_code == 200:
                await self.console_state()
            return response

        @app.post("/api/console/todos")
        async def console_add_todo(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            body = await req.json()
            response = await _console_result(_console_store().add_todo, body.get("text", ""))
            if response.status_code == 200:
                await self.console_state()
            return response

        @app.post("/api/console/todos/{todo_id}")
        async def console_toggle_todo(todo_id: str, req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            body = await req.json()
            response = await _console_result(_console_store().toggle_todo, todo_id,
                                             body.get("done"))
            if response.status_code == 200:
                await self.console_state()
            return response

        @app.delete("/api/console/todos/{todo_id}")
        async def console_delete_todo(todo_id: str, req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            response = await _console_result(_console_store().delete_todo, todo_id)
            if response.status_code == 200:
                await self.console_state()
            return response

        @app.post("/api/console/notes")
        async def console_add_note(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            body = await req.json()
            response = await _console_result(_console_store().add_note,
                                             body.get("title", ""), body.get("text", ""),
                                             tags=body.get("tags") or [])
            if response.status_code == 200:
                await self.console_state()
            return response

        @app.delete("/api/console/notes/{note_id}")
        async def console_delete_note(note_id: str, req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            response = await _console_result(_console_store().delete_note, note_id)
            if response.status_code == 200:
                await self.console_state()
            return response

        @app.post("/api/console/reminders")
        async def console_add_reminder(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            body = await req.json()
            response = await _console_result(_console_store().add_reminder,
                                             body.get("text", ""), body.get("time", ""))
            if response.status_code == 200:
                await self.console_state()
            return response

        @app.delete("/api/console/reminders/{reminder_id}")
        async def console_delete_reminder(reminder_id: str, req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            response = await _console_result(_console_store().delete_reminder, reminder_id)
            if response.status_code == 200:
                await self.console_state()
            return response

        @app.delete("/api/console/artifacts/{artifact_id}")
        async def console_delete_artifact(artifact_id: str, req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            response = await _console_result(_console_store().delete_artifact, artifact_id)
            if response.status_code == 200:
                await self.console_state()
            return response

        @app.delete("/api/console/sessions/{session_id}")
        async def console_delete_session(session_id: str, req: Request):
            """Delete one saved chat and its long-term summary."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            response = await _console_result(_console_store().delete_session, session_id)
            if response.status_code == 200:
                await self.console_state()
            return response

        @app.post("/api/console/sessions/import")
        async def console_import_sessions(req: Request):
            """Bring pre-console chat summaries into the recent-chats list."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            response = await _console_result(_console_store().import_summaries)
            if response.status_code == 200:
                await self.console_state()
            return response

        @app.post("/api/console/action")
        async def console_action(req: Request):
            """Live actions the desktop owns: clear chat, gestures, new chat."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            body = await req.json()
            action = str(body.get("action") or "").strip()
            allowed = {"clear_chat", "new_chat", "gesture_start", "gesture_stop",
                       "gesture_test", "gesture_scene_demo", "gesture_scene_tidy",
                       "gesture_scene_open", "gesture_scene_close",
                       "gesture_scene_summary", "gesture_scene_reset",
                       "gesture_scene_explode", "gesture_scene_assemble", "research"}
            if action not in allowed:
                return JSONResponse({"error": "Unknown console action"}, status_code=400)
            result = {}
            callback = self._console_callback
            if callback is not None:
                try:
                    out = callback(action, body)
                    if hasattr(out, "__await__"):
                        out = await out
                    result = dict(out or {})
                except Exception as e:
                    return JSONResponse({"error": f"{type(e).__name__}: {e}"}, status_code=500)
            if action == "clear_chat":
                self._history = []
                await self.broadcast(envelope("history_clear", text="Chat history cleared"))
            await self.console_state()
            return JSONResponse({"ok": True, "result": result})

        @app.post("/api/device-control")
        async def device_control(req: Request):
            """Device-specific mute / wake controls (Bearer authenticated)."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            token = req.headers.get("authorization", "").removeprefix("Bearer ").strip()
            body = await req.json()
            action = (body.get("action") or "").lower()
            if action not in ("mute", "unmute", "wake", "sleep"):
                return JSONResponse({"error": "Unknown action"}, status_code=400)
            dev = (body.get("device_id") or "").strip() or self._device_id(token)
            if action in ("mute", "unmute"):
                self.set_device_mute(dev, action == "mute")
            elif action == "wake" and self._wake_callback:
                self._wake_callback()
            elif action == "sleep" and self._sleep_callback:
                self._sleep_callback()
            await self.broadcast(envelope("sys", text=f"Device {dev}: {action}"))
            return JSONResponse({"ok": True, "device_id": dev, "action": action})

        @app.post("/api/command")
        async def command(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            body  = await req.json()
            token = req.headers.get("authorization", "").removeprefix("Bearer ").strip()
            enc   = body.get("enc", "")
            if enc:
                text = self._decrypt(token, enc)
                if text is None:
                    return JSONResponse({"error": "Decryption failed"}, status_code=400)
            else:
                text = (body.get("text") or "").strip()
            if text:
                await self._command_queue.put(text)
                if self._wake_callback:
                    self._wake_callback()
            return JSONResponse({"ok": True})

        @app.post("/api/wake")
        async def wake_ep(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            if self._wake_callback:
                self._wake_callback()
            return JSONResponse({"ok": True})

        # ── Phone mic real-time audio → Gemini Live ──────────────────────────

        @app.websocket("/ws/phone-audio")
        async def phone_audio_ws(websocket: WebSocket, token: str = "", ticket: str = ""):
            tok = _ws_token(token, ticket)
            if not tok:
                await websocket.close(code=4001)
                return
            await websocket.accept()
            asyncio.create_task(self.broadcast(
                {"type": "sys", "text": "Phone microphone live."}
            ))
            try:
                while True:
                    data = await websocket.receive_bytes()
                    try:
                        self._phone_audio_queue.put_nowait(
                            {"data": data, "mime_type": "audio/pcm"}
                        )
                    except asyncio.QueueFull:
                        pass  # drop frame rather than block
            except WebSocketDisconnect:
                pass
            finally:
                asyncio.create_task(self.broadcast(
                    {"type": "sys", "text": "Phone microphone stopped."}
                ))

        # ── File sharing ──────────────────────────────────────────────────────

        def _safe_filename(raw: str) -> str:
            name = Path(raw).name                          # strip path components
            name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(". ")
            return name or "upload"

        if _UPLOAD_OK:
            @app.post("/api/upload")
            async def upload_file(req: Request, file: UploadFile = FastAPIFile(...)):
                if not _auth(req):
                    return JSONResponse({"error": "Unauthorized"}, status_code=401)

                safe = _safe_filename(file.filename or "upload")
                dest = self._uploads_dir / safe
                stem, suffix = Path(safe).stem, Path(safe).suffix
                counter = 1
                while dest.exists():
                    dest = self._uploads_dir / f"{stem}_{counter}{suffix}"
                    counter += 1

                size = 0
                max_bytes = MAX_UPLOAD_MB * 1024 * 1024
                try:
                    with open(dest, "wb") as fout:
                        while True:
                            chunk = await file.read(65536)
                            if not chunk:
                                break
                            size += len(chunk)
                            if size > max_bytes:
                                fout.close()
                                dest.unlink(missing_ok=True)
                                return JSONResponse(
                                    {"error": f"File too large (max {MAX_UPLOAD_MB} MB)"},
                                    status_code=413,
                                )
                            fout.write(chunk)
                except Exception as exc:
                    try:
                        dest.unlink(missing_ok=True)
                    except Exception:
                        pass
                    return JSONResponse({"error": str(exc)}, status_code=500)

                # Include the uploading device so the phone can suppress its
                # own duplicate "Received" card while other devices still see it.
                tok_up = req.headers.get("authorization", "").removeprefix("Bearer ").strip()
                asyncio.create_task(self.broadcast({
                    "type": "file_received",
                    "device_id": self._device_id(tok_up),
                    "name": dest.name,
                    "size": size,
                    "saved_to": str(self._uploads_dir),
                }))
                return JSONResponse({"ok": True, "name": dest.name, "size": size})
        else:
            @app.post("/api/upload")
            async def upload_unavailable(req: Request):
                return JSONResponse(
                    {"error": "File uploads require: pip install python-multipart"},
                    status_code=503,
                )

        @app.get("/api/files")
        async def list_files(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            files = []
            try:
                for f in sorted(
                    (p for p in self._uploads_dir.iterdir() if p.is_file()),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                ):
                    files.append({"name": f.name, "size": f.stat().st_size})
            except Exception:
                pass
            return JSONResponse({"files": files})

        @app.get("/uploads/{filename}")
        async def download_file(filename: str, req: Request, token: str = ""):
            # Older browser links use ?token= because <a download> cannot send
            # a header. The PWA uses an authenticated fetch, which keeps the
            # bearer token out of the URL entirely. Accept both.
            tok = token.strip() or (req.headers.get("authorization", "")
                                    .removeprefix("Bearer ").strip())
            if not _valid(tok):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            safe = re.sub(r'[/\\]', '', filename)
            path = self._uploads_dir / safe
            if not path.exists() or not path.is_file():
                return JSONResponse({"error": "Not found"}, status_code=404)
            # The URL carries the bearer token; never let a cache keep it.
            return FileResponse(str(path), filename=safe,
                                headers={"Cache-Control": "no-store"})

        @app.websocket("/ws")
        async def ws_ep(websocket: WebSocket, token: str = "", ticket: str = ""):
            tok = _ws_token(token, ticket)
            if not tok:
                await websocket.close(code=4001)
                return
            await websocket.accept()
            self._clients.add(websocket)
            for entry in self._history[-50:]:
                try:
                    await websocket.send_json(entry)
                except Exception:
                    break
            try:
                while True:
                    data = await websocket.receive_json()
                    if data.get("type") == "command":
                        enc = data.get("enc", "")
                        t   = self._decrypt(tok, enc) if enc else (data.get("text") or "").strip()
                        if t:
                            await self._command_queue.put(t)
                            if self._wake_callback:
                                self._wake_callback()
            except WebSocketDisconnect:
                pass
            finally:
                self._clients.discard(websocket)

        # ── Unified bidirectional phone socket ───────────────────────────────
        #
        # One connection for commands, status, logs, file events and audio in
        # both directions. Text frames are versioned JSON envelopes from
        # dashboard/protocol.py; binary frames are PCM16 audio. The older /ws
        # and /ws/phone-audio sockets stay available for existing installs.
        @app.websocket("/ws/phone")
        async def phone_ws(websocket: WebSocket, token: str = "", ticket: str = ""):
            tok = _ws_token(token, ticket)
            if not tok:
                await websocket.close(code=4001)
                return
            await websocket.accept()
            dev = self._device_id(tok)
            self._phone_devices.setdefault(dev, {"name": "", "muted": False})
            self._phone_sockets[dev] = websocket

            async def _send(msg: dict) -> bool:
                try:
                    await websocket.send_json(msg)
                    return True
                except Exception:
                    return False

            try:
                await _send(envelope(
                    "hello", device_id=dev, protocol=PROTOCOL_VERSION,
                ))
                await _send(envelope(
                    "audio_format", codec="pcm16", sample_rate=AUDIO_SAMPLE_RATE,
                    channels=AUDIO_CHANNELS, sample_width=AUDIO_SAMPLE_WIDTH,
                    frame_ms=AUDIO_FRAME_MS,
                ))
                for entry in self._history[-50:]:
                    if not await _send(entry):
                        break

                while True:
                    frame = await websocket.receive()
                    raw = frame.get("bytes")
                    if raw is not None:
                        # Microphone audio from the phone → Gemini Live.
                        try:
                            self._phone_audio_queue.put_nowait(
                                {"data": raw, "mime_type": "audio/pcm"}
                            )
                        except asyncio.QueueFull:
                            pass  # drop a frame rather than stall the phone
                        continue
                    text = frame.get("text")
                    if not text:
                        continue
                    try:
                        data = json.loads(text)
                    except (ValueError, TypeError):
                        continue
                    msg = parse_inbound(data)
                    if msg is None:
                        continue
                    kind = msg.type

                    if kind == "hello":
                        wanted = (msg.device_id or "").strip()
                        if wanted and re.fullmatch(r"[A-Za-z0-9_-]{4,64}", wanted):
                            self._token_devices[tok] = wanted
                            self._phone_sockets.pop(dev, None)
                            dev = wanted
                            self._phone_sockets[dev] = websocket
                        # Keep the device's mute preference across reconnects.
                        self._phone_devices.setdefault(
                            dev, {"name": "", "muted": False}
                        )["name"] = msg.device_name or ""
                        # Link this live socket back to the remembered device
                        # so the HUD can name it and revoke just this one.
                        dev_tok = self._token_device_tokens.get(tok, "")
                        record = self._device_sessions.get(dev_tok)
                        if record is not None:
                            record["device_id"] = dev
                            if msg.device_name:
                                record["device_name"] = msg.device_name[:64]
                            record["last_seen"] = time.time()
                            self._persist_device_sessions()
                        await _send(envelope("hello", device_id=dev,
                                             protocol=PROTOCOL_VERSION))

                    elif kind == "command":
                        body = msg.model_dump(exclude_none=True)
                        enc = body.get("enc") or ""
                        text_cmd = self._decrypt(tok, enc) if enc else (body.get("text") or "").strip()
                        if text_cmd:
                            await self._command_queue.put(text_cmd)
                            if self._wake_callback:
                                self._wake_callback()

                    elif kind == "control":
                        action = msg.action
                        if action in ("mute", "unmute"):
                            self.set_device_mute(dev, action == "mute")
                        elif action == "wake" and self._wake_callback:
                            self._wake_callback()
                        elif action == "sleep" and self._sleep_callback:
                            self._sleep_callback()
                        await self.broadcast(envelope(
                            "sys", text=f"Phone {dev}: {action}"
                        ))

                    elif kind == "mic_state":
                        state = "live" if msg.active else "stopped"
                        await self.broadcast(envelope(
                            "sys", text=f"Phone microphone {state}."
                        ))

                    elif kind == "ping":
                        await _send(envelope("pong", device_id=dev))

                    elif kind == "confirm_response":
                        key = (msg.key or "").strip()
                        fut = self._confirm_waiters.get(key)
                        if fut is not None and not fut.done():
                            fut.set_result(bool(msg.accepted))
                        if self._confirm_callback:
                            try:
                                self._confirm_callback(key, bool(msg.accepted))
                            except Exception:
                                pass
            except (WebSocketDisconnect, RuntimeError):
                pass
            finally:
                if self._phone_sockets.get(dev) is websocket:
                    self._phone_sockets.pop(dev, None)
                await self.broadcast(envelope(
                    "sys", text=f"Phone {dev} disconnected."
                ))

        return app

    # ── serve ─────────────────────────────────────────────────────────────

    async def _serve_redirector(self) -> None:
        """A plain-HTTP listener whose only job is to send people to HTTPS.

        THE PROBLEM THIS SOLVES, WHICH LOOKED LIKE THE SERVER BEING DOWN
            Type `192.168.1.108:8000` into a phone browser and it tries HTTP.
            The TLS server accepts the connection, finds no handshake and
            closes it — which Chrome reports as "This site can't be reached,
            192.168.1.108 refused to connect". The server is running perfectly
            and the user is told it is off.

            The port that used to sit here was a SECOND HTTPS server, added on
            the belief that browsers upgrade a bare `ip:port` to https. Some
            do. Android Chrome does not, so the second port had exactly the
            same failure as the first.

        So this speaks HTTP, and answers everything with a redirect to the same
        path on the HTTPS port. Typing the address by hand now works, which is
        what people do when a QR code is inconvenient.
        """
        from fastapi.responses import RedirectResponse

        bounce = FastAPI(docs_url=None, redoc_url=None)

        @bounce.get("/{path:path}")
        async def _to_https(path: str, request: Request):
            query = f"?{request.url.query}" if request.url.query else ""
            return RedirectResponse(
                f"https://{self._ip}:{SECURE_PORT}/{path}{query}",
                status_code=307)

        cfg = uvicorn.Config(bounce, host="0.0.0.0", port=PORT,
                             log_level="warning")
        print(f"[Dashboard] Type by hand:  {self._ip}:{PORT}  "
              f"(sends you to the secure page)")
        await uvicorn.Server(cfg).serve()

    async def serve(self) -> None:
        if not _DEPS_OK:
            print("[Dashboard] fastapi/uvicorn not installed — dashboard disabled.")
            print("[Dashboard] Run:  pip install fastapi 'uvicorn[standard]' cryptography")
            return

        # Startup only CHECKS — see report_network_access for why it never
        # asks for administrator rights here. In a thread: reading the
        # firewall rules takes about a second.
        asyncio.get_running_loop().run_in_executor(
            None, report_network_access, PORT, SECURE_PORT)

        # Only make a certificate if HTTPS was actually asked for. Generating
        # one nobody uses just leaves a private key on disk.
        try:
            import json as _json
            with open(BASE_DIR / "config" / "api_keys.json", "r",
                      encoding="utf-8") as f:
                if _json.load(f).get("dashboard_https"):
                    _ensure_certs()
        except Exception:
            pass

        use_ssl  = self._ssl_enabled()
        ssl_key  = BASE_DIR / "config" / "certs" / "santo.key"
        ssl_cert = BASE_DIR / "config" / "certs" / "santo.crt"

        # TLS IS WANTED, BUT NOT AT THE COST OF NOT STARTING.
        #
        # An earlier version returned here when certificates could not be made,
        # on the argument that serving a remote-control channel in clear is a
        # different product. The argument is right and the behaviour was wrong:
        # a dashboard that does not start is not more secure, it is absent, and
        # the user is left with "refused to connect" and nothing to act on.
        #
        # So: HTTPS whenever it can be had — which is almost always, since the
        # certificate is generated locally on first run — and plain HTTP with a
        # loud, repeated warning when it cannot. The page keeps working either
        # way; without a secure context it simply cannot encrypt, and it says
        # so on screen rather than pretending.
        if use_ssl:
            asyncio.create_task(self._serve_redirector())
        else:
            print("[Dashboard] Plain HTTP on your local network. Commands are "
                  "not encrypted; the pairing key still gates access.")
            print('[Dashboard] For HTTPS set "dashboard_https": true in '
                  'config/api_keys.json (your phone will ask you to trust the '
                  'certificate once).')

        cfg = uvicorn.Config(
            self.app, host="0.0.0.0",
            port=SECURE_PORT if use_ssl else PORT, log_level="warning",
            **({"ssl_keyfile": str(ssl_key), "ssl_certfile": str(ssl_cert)}
               if use_ssl else {}),
        )

        # CAN THIS PORT ACTUALLY BE TAKEN?
        #
        # uvicorn raises when the port is busy, and under pythonw.exe there is
        # no console for that to be seen in — so a second S.A.N.T.O, or anything
        # else already on 8000, produced a dashboard that was silently dead
        # while the HUD went on showing a QR code pointing at it. The phone
        # then reports ERR_CONNECTION_REFUSED, which is true and impossible to
        # act on.
        #
        # Asking first costs a millisecond and turns that into a sentence.
        import socket as _socket
        # No SO_REUSEADDR. On Windows that option lets a second socket bind a
        # port another socket already holds — which is exactly the condition
        # being tested for, so setting it made the probe always succeed.
        _probe = _socket.socket()
        try:
            _probe.bind(("0.0.0.0", SECURE_PORT if use_ssl else PORT))
        except OSError as exc:
            _probe.close()
            self._bind_error = (
                f"port {SECURE_PORT if use_ssl else PORT} is already in use — "
                f"another copy of S.A.N.T.O is probably running. Close it and "
                f"restart, or the phone dashboard will stay unreachable "
                f"({exc.__class__.__name__})")
            print(f"[Dashboard] {self._bind_error}")
            return
        _probe.close()

        print(f"[Dashboard] {self.get_url()}")
        print("[Dashboard] Press 'Remote Control' in S.A.N.T.O UI to get the QR code.")
        await uvicorn.Server(cfg).serve()
