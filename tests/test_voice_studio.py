"""Offline tests for the external VoiceStudio adapter.

No network, no real subprocess, no Qt and no model calls: config_manager,
urllib.request.urlopen, subprocess.Popen and confirm.request are patched.
Run from the repo root with: python tests/test_voice_studio.py
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import confirm, voice_studio
from memory import config_manager
from plugins import voice_studio as plugin
from providers import audio, base as provider_base, registry, tts_voicestudio

SECRET = "unit-secret-123"


class FakeResponse:
    """The small part of an HTTPResponse the adapter uses."""

    def __init__(self, body: bytes = b"", status: int = 200,
                 ctype: str = "audio/wav"):
        self.body = body
        self.status = status
        self.headers = {"Content-Type": ctype}
        self.closed = False

    def read(self) -> bytes:
        return self.body

    def close(self) -> None:
        self.closed = True


def make_cfg(**overrides) -> dict:
    cfg = dict(voice_studio.DEFAULTS)
    cfg.update(mode="http", base_url="http://127.0.0.1:8123")
    cfg.update(overrides)
    return cfg


def cfg_patch(**overrides):
    return patch.object(config_manager, "get_plugin_config",
                        return_value=make_cfg(**overrides))


class ConfigTests(unittest.TestCase):
    def setUp(self):
        voice_studio.configure({})
        env = patch.dict(os.environ, {"VOICE_STUDIO_TEST_KEY": SECRET},
                         clear=False)
        env.start()
        self.addCleanup(env.stop)

    def test_status_never_reveals_the_secret_value(self):
        with cfg_patch(api_key_env="VOICE_STUDIO_TEST_KEY", voice="alice"):
            text = voice_studio.status()
        self.assertNotIn(SECRET, text)
        self.assertIn("VOICE_STUDIO_TEST_KEY", text)
        self.assertIn("value hidden", text)
        self.assertIn("alice", text)

    def test_unconfigured_status_is_clear_and_not_available(self):
        with patch.object(config_manager, "get_plugin_config", return_value={}):
            self.assertFalse(voice_studio.available())
            self.assertIn("not configured", voice_studio.status())
        with cfg_patch(mode="cli", command="say hello"):
            self.assertFalse(voice_studio.available())
            self.assertIn("{text}", voice_studio.status())

    def test_http_mode_requires_a_sensible_origin(self):
        # An empty base_url means "use the real local default", not "invalid".
        with patch.object(config_manager, "get_plugin_config", return_value={}), \
             patch.object(voice_studio, "config",
                          return_value=dict(voice_studio.DEFAULTS, mode="http")):
            self.assertTrue(voice_studio.available())
        with cfg_patch(base_url="file:///etc/passwd"):
            self.assertFalse(voice_studio.available())
        with cfg_patch(base_url="http://user:pass@127.0.0.1:8123"):
            self.assertFalse(voice_studio.available())
            self.assertNotIn("pass", voice_studio.status())

    def test_defaults_point_at_the_real_service(self):
        with patch.object(config_manager, "get_plugin_config", return_value={}):
            cfg = voice_studio.config()
        self.assertEqual(cfg["base_url"], "http://127.0.0.1:3900")
        self.assertEqual(cfg["tts_path"], "/v1/audio/speech")
        self.assertEqual(cfg["stt_path"], "/v1/audio/transcriptions")
        self.assertEqual(cfg["clone_path"], "/elevenlabs/v1/voices/add")
        self.assertEqual(cfg["response_format"], "pcm")
        self.assertEqual(cfg["speed"], "1.0")


class HttpTests(unittest.TestCase):
    def setUp(self):
        voice_studio.configure({})
        env = patch.dict(os.environ, {"VOICE_STUDIO_TEST_KEY": SECRET},
                         clear=False)
        env.start()
        self.addCleanup(env.stop)

    def test_json_audio_base64_is_decoded_and_sent_with_a_bearer_key(self):
        wav = audio.to_wav(b"\x01\x00" * 64, rate=8000)
        body = json.dumps({"audio_base64": base64.b64encode(wav).decode()}).encode()
        reply = FakeResponse(body, ctype="application/json")
        with cfg_patch(api_key_env="VOICE_STUDIO_TEST_KEY"), \
             patch("urllib.request.urlopen", return_value=reply) as open_url:
            got = voice_studio.synthesize("Hello", "alice")
        self.assertEqual(got, wav)
        request = open_url.call_args.args[0]
        self.assertEqual(request.full_url,
                         "http://127.0.0.1:8123/v1/audio/speech")
        self.assertEqual(json.loads(request.data),
                         {"input": "Hello", "voice": "alice",
                          "response_format": "pcm", "speed": 1.0})
        self.assertEqual(request.get_header("Authorization"),
                         "Bearer " + SECRET)

    def test_json_url_is_fetched_without_forwarding_the_key(self):
        wav = audio.to_wav(b"\x02\x00" * 32, rate=8000)
        listing = FakeResponse(
            json.dumps({"url": "http://cdn.example/voice.wav"}).encode(),
            ctype="application/json")
        audio_reply = FakeResponse(wav)
        with cfg_patch(api_key_env="VOICE_STUDIO_TEST_KEY"), \
             patch("urllib.request.urlopen",
                   side_effect=[listing, audio_reply]) as open_url:
            got = voice_studio.synthesize("Hello")
        self.assertEqual(got, wav)
        self.assertEqual(open_url.call_count, 2)
        self.assertEqual(open_url.call_args_list[1].args[0],
                         "http://cdn.example/voice.wav")

    def test_raw_audio_is_returned_unmodified(self):
        wav = audio.to_wav(b"\x03\x00" * 32, rate=8000)
        with cfg_patch(), patch("urllib.request.urlopen",
                                return_value=FakeResponse(wav)):
            self.assertEqual(voice_studio.synthesize("Hello"), wav)

    def test_elevenlabs_route_uses_text_and_model_id(self):
        with cfg_patch(api="elevenlabs", voice="v2", tts_model="eleven_eng"), \
             patch("urllib.request.urlopen", return_value=FakeResponse(b"PCM")) as open_url:
            got = voice_studio.synthesize("Hi")
        self.assertEqual(got, b"PCM")
        request = open_url.call_args.args[0]
        self.assertEqual(request.full_url,
                         "http://127.0.0.1:8123/elevenlabs/v1/text-to-speech/v2")
        self.assertEqual(json.loads(request.data),
                         {"text": "Hi", "model_id": "eleven_eng"})

    def test_speed_and_instruct_are_sent_but_language_and_volume_are_not(self):
        with cfg_patch(speed="1.5", instruct="lower pitch", voice="alice"), \
             patch("urllib.request.urlopen", return_value=FakeResponse(b"PCM")) as open_url:
            voice_studio.synthesize("Hi")
        payload = json.loads(open_url.call_args.args[0].data)
        self.assertEqual(payload["speed"], 1.5)
        self.assertEqual(payload["instruct"], "lower pitch")
        self.assertNotIn("language", payload)
        self.assertNotIn("volume", payload)

    def test_transcribe_posts_multipart_to_the_real_stt_route(self):
        reply = FakeResponse(json.dumps({"text": "hello there"}).encode(),
                             ctype="application/json")
        with cfg_patch(api_key_env="VOICE_STUDIO_TEST_KEY"), \
             patch("urllib.request.urlopen", return_value=reply) as open_url:
            text = voice_studio.transcribe(b"RIFFaudio", language="en")
        self.assertEqual(text, "hello there")
        self.assertEqual(open_url.call_count, 1)  # no URL from the reply is fetched
        request = open_url.call_args.args[0]
        self.assertEqual(request.full_url,
                         "http://127.0.0.1:8123/v1/audio/transcriptions")
        self.assertIn("multipart/form-data", request.get_header("Content-type"))
        self.assertIn(b'name="language"', request.data)
        self.assertIn(b"RIFFaudio", request.data)
        self.assertEqual(request.get_header("Authorization"), "Bearer " + SECRET)

    def test_missing_voice_listing_is_honest_not_a_failure(self):
        with cfg_patch(), patch("urllib.request.urlopen",
                                return_value=FakeResponse(b"missing", status=404)):
            self.assertEqual(voice_studio.voices(), [])
        with cfg_patch(), patch.object(voice_studio, "voices_of",
                                       side_effect=RuntimeError("HTTP 404")):
            ok, message = voice_studio.probe()
        self.assertTrue(ok)
        self.assertIn("Voice list unavailable", message)

    def test_http_error_text_is_redacted(self):
        reply = FakeResponse(("key=" + SECRET + " was refused").encode(),
                             status=401, ctype="text/plain")
        with cfg_patch(api_key_env="VOICE_STUDIO_TEST_KEY"), \
             patch("urllib.request.urlopen", return_value=reply):
            with self.assertRaises(RuntimeError) as caught:
                voice_studio.synthesize("Hello")
        self.assertIn("401", str(caught.exception))
        self.assertNotIn(SECRET, str(caught.exception))

    def test_voices_parse_list_and_dict_shapes(self):
        payload = {"data": [{"id": "v1", "name": "Alice"},
                            {"voice_id": "v2", "name": "Bob"},
                            "Carol"]}
        reply = FakeResponse(json.dumps(payload).encode(),
                             ctype="application/json")
        with cfg_patch(), patch("urllib.request.urlopen", return_value=reply) as open_url:
            rows = voice_studio.voices()
        self.assertEqual(rows, [("v1", "Alice"), ("v2", "Bob"),
                                ("Carol", "Carol")])
        self.assertEqual(open_url.call_args.args[0].full_url,
                         "http://127.0.0.1:8123/v1/voices")

    def test_clone_posts_bounded_multipart_samples(self):
        with tempfile.TemporaryDirectory(prefix="voice-studio-test-") as folder:
            sample = Path(folder) / "sample.wav"
            sample.write_bytes(b"RIFFsample")
            reply = FakeResponse(json.dumps({"message": "stored"}).encode(),
                                 ctype="application/json")
            with cfg_patch(), patch("urllib.request.urlopen",
                                    return_value=reply) as open_url:
                result = voice_studio.clone("alice", [str(sample)])
            request = open_url.call_args.args[0]
            body = request.data
            self.assertEqual(request.full_url,
                             "http://127.0.0.1:8123/elevenlabs/v1/voices/add")
            self.assertIn("multipart/form-data", request.get_header("Content-type"))
            self.assertIn(b'name="name"', body)
            self.assertIn(b"alice", body)
            self.assertIn(b'name="files"', body)
            self.assertIn(b"RIFFsample", body)
            self.assertIn("alice", result)

            with cfg_patch(), patch("urllib.request.urlopen") as open_url:
                with self.assertRaises(RuntimeError) as caught:
                    voice_studio.clone("alice", [str(sample)] * 9)
            self.assertIn("at most", str(caught.exception))
            open_url.assert_not_called()

            missing = Path(folder) / "missing.wav"
            with cfg_patch(), patch("urllib.request.urlopen") as open_url:
                with self.assertRaises(RuntimeError) as caught:
                    voice_studio.clone("alice", [str(missing)])
            self.assertIn("does not exist", str(caught.exception))
            open_url.assert_not_called()


class CliTests(unittest.TestCase):
    def setUp(self):
        voice_studio.configure({})
        self.wav = audio.to_wav(b"\x04\x00" * 32, rate=8000)

    def test_cli_stdout_is_returned_and_stderr_is_logged(self):
        made = []

        class FakePopen:
            def __init__(self, argv, **kwargs):
                made.append((argv, kwargs))
                self.argv = argv
                self.returncode = 0

            def communicate(self, timeout=None):
                return self.wav, b"engine warning line\n"

            def kill(self):
                pass

        FakePopen.wav = self.wav
        command = "fake-tts --text {text} --voice {voice}"
        with cfg_patch(mode="cli", command=command, api_key_env=""), \
             patch("subprocess.Popen", FakePopen), \
             patch("builtins.print") as printed:
            got = voice_studio.synthesize("hello world", "alice")
        self.assertEqual(got, self.wav)
        self.assertEqual(made[0][0],
                         ["fake-tts", "--text", "hello world",
                          "--voice", "alice"])
        self.assertIs(made[0][1]["stderr"], subprocess.PIPE)
        self.assertTrue(any("[voice_studio]" in str(call) and
                            "engine warning" in str(call)
                            for call in printed.call_args_list))

    def test_cli_failure_reports_stderr(self):
        class FakePopen:
            def __init__(self, argv, **kwargs):
                self.returncode = 3

            def communicate(self, timeout=None):
                return b"", b"unknown voice"

            def kill(self):
                pass

        with cfg_patch(mode="cli", command="fake-tts --text {text} --voice {voice}"), \
             patch("subprocess.Popen", FakePopen):
            with self.assertRaises(RuntimeError) as caught:
                voice_studio.synthesize("hello")
        self.assertIn("unknown voice", str(caught.exception))
        self.assertIn("exit 3", str(caught.exception))


class ProviderTests(unittest.TestCase):
    def setUp(self):
        voice_studio.configure({})

    def test_declaration_is_valid_and_registered(self):
        decl = tts_voicestudio.PROVIDER
        self.assertEqual(provider_base.validate(decl), "")
        self.assertEqual(decl["id"], "voicestudio")
        self.assertEqual(decl["kind"], "tts")
        self.assertTrue(decl["local"])
        self.assertEqual(decl["requires"], ())
        fields = {field.key for field in decl["needs"]}
        self.assertTrue({"mode", "base_url", "api", "api_key_env", "voice",
                         "tts_path", "stt_path", "voices_path", "tts_model",
                         "response_format", "speed", "instruct", "command",
                         "clone_path", "clone_command"} <= fields)
        self.assertIn("tts_voicestudio", registry._MODULES["tts"])

        with patch.object(voice_studio, "available",
                          return_value=True) as check:
            self.assertTrue(tts_voicestudio.available())
        check.assert_called_once_with()

    def test_speak_delegates_and_chunks_24k_pcm(self):
        instance = tts_voicestudio._make({})
        pcm = b"\x00" * 4800

        async def collect():
            return [piece async for piece in instance.speak("hi", "alice")]

        with patch.object(voice_studio, "synthesize", return_value=b"RAW"), \
             patch.object(audio, "wav_to_pcm", return_value=pcm) as convert:
            chunks = asyncio.run(collect())
        self.assertEqual(b"".join(chunks), pcm)
        self.assertEqual(len(chunks), 2)
        convert.assert_called_once_with(b"RAW", audio.SPEAKER_RATE)

    def test_interrupt_stops_the_chunk_stream(self):
        instance = tts_voicestudio._make({})
        pcm = b"\x00" * 4800

        async def collect():
            chunks = []
            async for piece in instance.speak("hi"):
                chunks.append(piece)
                instance.interrupt()
            return chunks

        with patch.object(voice_studio, "synthesize", return_value=b"RAW"), \
             patch.object(audio, "wav_to_pcm", return_value=pcm):
            chunks = asyncio.run(collect())
        self.assertEqual(len(chunks), 1)
        self.assertEqual(b"".join(chunks), pcm[:len(chunks[0])])

    def test_voices_and_probe_delegate(self):
        instance = tts_voicestudio._make({})
        with patch.object(voice_studio, "voices", return_value=[("v1", "Alice")]):
            self.assertEqual(instance.voices(), [("v1", "Alice")])
        with patch.object(voice_studio, "probe", return_value=(True, "ready")):
            self.assertEqual(instance.probe(), (True, "ready"))


class PluginTests(unittest.TestCase):
    def setUp(self):
        voice_studio.configure({})

    def test_metadata(self):
        self.assertEqual(plugin.PLUGIN["name"], "voice_studio")
        self.assertEqual(plugin.PLUGIN["parameters"]["type"], "OBJECT")
        self.assertIn("clone", plugin.PLUGIN["parameters"]["properties"]["action"]["enum"])

    def test_set_voice_writes_through_config_manager(self):
        active = {"mode": "http", "base_url": "http://127.0.0.1:8123",
                  "voice": "old"}
        with patch.object(config_manager, "save_plugin_config") as save, \
             patch.object(voice_studio, "config", return_value=active), \
             patch.object(voice_studio, "configure") as configure:
            result = plugin.run({"action": "set_voice", "voice": "alice"})
        save.assert_called_once_with("voice_studio", {"voice": "alice"})
        configure.assert_called_once_with({"mode": "http",
                                           "base_url": "http://127.0.0.1:8123",
                                           "voice": "alice"})
        self.assertIn("alice", result)

    def test_speak_falls_back_to_text_without_hiding_the_failure(self):
        class FakePlayer:
            def __init__(self):
                self.panels = []

            def show_content(self, title, text):
                self.panels.append((title, text))

        player = FakePlayer()
        with patch.object(voice_studio, "synthesize",
                          side_effect=RuntimeError("offline")):
            result = plugin.run({"action": "speak", "text": "Meeting at six"},
                                player)
        self.assertIn("text only", result)
        self.assertIn("Meeting at six", result)
        self.assertEqual(player.panels, [("Voice Studio — text only",
                                          "Meeting at six")])

    def test_transcribe_uses_only_a_local_file(self):
        class FakePlayer:
            def __init__(self):
                self.panels = []

            def show_content(self, title, text):
                self.panels.append((title, text))

        with tempfile.TemporaryDirectory(prefix="voice-studio-stt-") as folder:
            audio_file = Path(folder) / "speech.wav"
            audio_file.write_bytes(b"RIFFlocal")
            player = FakePlayer()
            with patch.object(voice_studio, "transcribe",
                              return_value="hello") as transcribe:
                result = plugin.run({"action": "transcribe",
                                     "path": str(audio_file),
                                     "language": "en"}, player)
            self.assertIn("hello", result)
            self.assertEqual(transcribe.call_args.args[0], b"RIFFlocal")
            self.assertEqual(transcribe.call_args.kwargs["language"], "en")
            self.assertEqual(player.panels[0][0], "Voice Studio — transcript")
            self.assertIn("does not exist", plugin.run(
                {"action": "transcribe", "path": str(Path(folder) / "none.wav")}))

    def test_clone_always_asks_the_gate_and_never_trusts_confirmed(self):
        with patch.object(confirm, "request",
                          return_value="[CONFIRMATION_PENDING] waiting") as request, \
             patch.object(voice_studio, "clone",
                          return_value="Voice alice was cloned.") as clone:
            first = plugin.run({"action": "clone", "name": "alice",
                                "sample_paths": ["a.wav"], "confirmed": "yes"})
            second = plugin.run({"action": "clone", "name": "alice",
                                 "sample_paths": ["a.wav"], "confirmed": "true"})
            self.assertIn("waiting", first)
            self.assertIn("waiting", second)
            self.assertEqual(request.call_count, 2)
            clone.assert_not_called()
            kwargs = request.call_args.kwargs
            self.assertEqual(kwargs["title"], "Clone a voice?")
            self.assertNotIn("confirmed", kwargs)
            self.assertTrue(callable(kwargs["run"]))
            self.assertEqual(kwargs["run"](), "Voice alice was cloned.")
            clone.assert_called_once_with("alice", ["a.wav"])

    def test_plugin_never_raises_and_works_without_a_player(self):
        with patch.object(voice_studio, "status",
                          side_effect=RuntimeError("offline")):
            result = plugin.run({"action": "status"}, player=None)
        self.assertIsInstance(result, str)
        self.assertIn("failed", result)
        with patch.object(voice_studio, "voices", return_value=[("v1", "Alice")]):
            result = plugin.run({"action": "voices"}, player=None)
        self.assertIn("Alice", result)


if __name__ == "__main__":
    unittest.main(verbosity=2)
