# Release decisions

A tag and GitHub Release are created only after the six-job CI matrix passes.
No release has been published from this checkout; the first tag must wait for
the full Windows/macOS/Linux matrix to be green.

## Where this project is published

- Canonical source: <https://github.com/boanergejoe/santo-jarvis211.git>
- Downloadable source archives: [GitHub Releases](https://github.com/boanergejoe/santo-jarvis211/releases) in the same repository.
- GitHub Pages is not a host for the running assistant. The phone remote is
  served by the desktop app's dashboard process, which provides the microphone,
  WebSocket and computer-control bridge. Static hosting can only be used for a
  separate landing page or documentation site.

## What the first release contains

- Source zip, source tar.gz and `SHA256SUMS.txt`, built by
  [`.github/workflows/release.yml`](.github/workflows/release.yml).
- No Windows installer, macOS app bundle or Linux package. Those are deliberate
  non-goals for the first release.
- Supported install path: clone or unpack the source, run `python setup.py`,
  then `python main.py`. `python setup.py --check` is the fast integrity check
  used by CI.

This is a desktop program. Serving only `mobile/` from Render, PythonAnywhere
or GitHub Pages would not provide the desktop bridge the remote controls.

## License

The first release is licensed under
**[CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/)** — personal,
non-commercial use with attribution. That restriction is intentional for this
release. Commercial distribution or selling the app needs a separate licence
from the maintainer. Third-party components keep their own notices, listed in
[`readme.md`](readme.md).

## Mobile client

- The phone remote is an installable PWA: one set of files for Android,
  iPhone/iPad and desktop, installed from the desktop app's HTTPS address.
- There is no native Android client in the first release.
- Browser background microphone access remains best-effort. A browser may
  suspend it. Guaranteeing native-style background capture would require a
  separate native client with an OS foreground service.

## Release gate and QA limits

- Before tagging: all six CI jobs (Windows, macOS and Linux × Python 3.11 and
  3.14) must pass `tests/run_all.py`, including the real Chromium PWA suite.
- Emulator and browser results are recorded in
  [`TESTING-MOBILE.md`](TESTING-MOBILE.md). An emulator is not physical-device
  sign-off.
- Physical Android and physical iPhone/iPad Safari checks remain pending until
  they are run on real hardware. Release notes must keep that limit visible;
  they must not claim those platforms were physically QA'd.
- Review [`SECURITY.md`](SECURITY.md) and [`PRIVACY.md`](PRIVACY.md) before
  exposing the remote to a network.
