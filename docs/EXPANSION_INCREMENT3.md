# Increment 3 — capability expansion contracts and security assessment

All eight services are local, Qt-free, offline-testable and add no dependency to
`requirements.txt`. Each reuses an existing engine or honest declared-only pattern; none
starts a second scheduler, router or GUI program.

## `core.digital_twin` — parameter trace, not a simulation

- `create(project_id, model, bindings)` binds named parameters to local sources. The baseline
  comes from the real saved model `spec` in `core.project_lab`; it is never guessed.
- `record(tid, param, value)` and `sample(tid)` store bounded numeric readings with source and
  timestamp. `register_reader(name, fn)` is code-level; a source without a registered reader is
  reported `unknown`, never filled with a default.
- `status(tid)` reports deltas against the baseline and hard-codes `production_ready=False`.
  `kind="parameter_trace"`. No geometry is rebuilt from a reading and no physics is claimed.
- Plugin: `plugins/digital_twin.py` (`status/create/record/sample/trace/list`).

## `core.finance` — paper-only, no real orders

- `MODE="paper"` and `LIVE_ORDERS_SUPPORTED=False` are constants, not settings: there is no live
  mode. `record_order(...)` writes a simulation entry with `paper=True`, `executed=False`,
  `transport="not_implemented"`.
- `update_prices(coins, currency, fetcher)` stores only checked numeric values with provenance;
  default fetcher is CoinGecko simple/price, the same source as `crypto_quote`. Failure leaves the
  previous quote intact and reports why. `portfolio()` reports unpriced holdings as unpriced,
  never zero.
- Any "order" first passes a Guardian decision, then a fresh `core.confirm` prompt. A
  model-written `confirmed=yes` cannot reach the ledger.
- Plugin: `plugins/finance.py`. Price refresh is a daemon worker; the order is parked behind the
  gate and only recorded after a human Yes.

## `core.robotics` — declared adapters only

- `ADAPTERS` names four adapters (Home Assistant, ROS 2, MQTT, serial/GPIO). Every one starts
  `available=False`, `verified=False`, `observed=False`. No robot hardware is assumed.
- `register_transport(name, fn)` is code-level, mirroring `health.bind_ollama_status`. With no
  transport, `invoke()` returns `outcome.unverified` and never calls anything or invents state.
- A `read` action runs through `guardian.guard`; every actuation (and every high-risk adapter)
  is confirm-gated with a fresh key. The transport is called at most once.
- Plugin: `plugins/robotics.py` (`status/list/call`).

## `core.spatial` — declared WebXR routes

- Four routes are described: `immersive-ar`, `immersive-vr`, `inline`, `device-orientation`.
  All are `route="declared"`, `transport="not_implemented"`, `session_active=False`,
  `verified=False` by default.
- `register_probe(route, fn)` is code-level. `supported(route)` is True only when a real probe
  answers yes; a throwing probe is reported unsupported. Even then, this module never claims an
  active session.
- The existing avatar projections (`suit`/`arc`/`hub`) and the software-3-D CAD preview are
  explicitly NOT reported as AR or VR.
- Plugin: `plugins/spatial.py` (`status/describe`).

## `core.creative_studio` — honest media capabilities

- `MEDIA` reports `text` as the only available medium. `image`, `video`, `music` and unconfigured
  `audio` are `available=False` with the reason stated. No generator is implied.
- `create / draft / review / list` keep bounded briefs under `memory/creative_studio/briefs.json`.
  `draft()` refuses empty text and a draft for an unavailable medium.
- Plugin: `plugins/creative_studio.py`. Drafting runs on a daemon thread through
  `core.gemini.text`; a `None` result is reported as unverified, never fabricated.

## `core.devices` — redacted device ecosystem view

- Reuses `config_manager.get_paired_devices()` from the real dashboard pairing. Every device is
  masked; `session_key`, `device_token`, bearer tokens and raw device ids never enter the view.
- A paired device starts at autonomy Level 1. `set_trust(id, level)` writes to the `devices`
  namespace **only** through `config_manager`; a device cannot raise its own level.
- `core.console.snapshot()` now includes a best-effort `devices` section, so the same redacted
  view reaches the desktop console and the phone `console_state` broadcast without a new socket.
- Plugin: `plugins/devices.py` (`status/list/trust`); trust changes are confirm-gated.

## `core.extensions` — signed packages, staged locally

- `sign_manifest` / `verify_manifest` use canonical JSON and HMAC-SHA256 with a user-owned key
  from `SANTO_EXTENSION_KEY`; `hmac.compare_digest` prevents timing comparison. No key ⇒ fail
  closed. `verify_package` checks every declared file digest and rejects unsafe paths, escapes
  and oversized files.
- `install()` copies verified files into `memory/extensions/staging/` and records them in a
  bounded catalog. `loaded_by_discovery=False`: it deliberately does **not** hook into
  `core.plugin_loader`, because that would disable every existing unsigned local plugin.
- Plugin: `plugins/extensions.py` (`status/catalog/verify/install`); install is confirm-gated.
  There is no remote marketplace client and no invented publisher.

## `core.adaptive_models` — feedback, not a second router

- `record(task, provider, model, ok)` stores ONLY explicit user feedback. `preference()` ranks
  candidates that `core.router.plan()` already marked `capable=True`; fewer than two samples
  cannot win, ties keep router order and no candidate ever has its capability flipped.
- `suggest()` applies nothing (`applied=False`) and never calls `router.config_for`. Stored user
  defaults are unchanged; the existing `ollama_manager` confirmation flow would still govern a
  real change.
- Plugin: `plugins/adaptive_models.py` (`status/suggest/record`).

## Security assessment

| Risk | Control | Evidence |
|---|---|---|
| Twin presents a guess as an observation | readers must be registered; unknown stays unknown | `test_sample_reads_only_a_registered_local_reader` |
| Twin implies a physics simulation | `kind=parameter_trace`, `production_ready=False`, explicit note | `test_create_marks_a_parameter_trace_not_a_simulation` |
| Paper order becomes a real trade | no broker/transport exists; `executed=False`, confirm gate | `test_every_order_is_paper_unexecuted_and_has_no_transport`, `test_plugin_never_executes_an_order_inline` |
| A failed price lookup is reported as a price | only checked numbers stored; failure reports reason | `test_prices_are_only_stored_when_a_checked_number_is_returned` |
| Unpriced holding silently valued at zero | `value=None`, symbol listed as unpriced | `test_portfolio_never_values_an_unpriced_holding_at_zero` |
| Robot adapter claims verified hardware | all adapters unavailable until a code-level transport is injected | `test_all_adapters_start_unavailable_and_unverified` |
| Actuation runs without a human | risk floor + fresh confirm; transport called at most once | `test_actuation_is_always_confirm_gated`, `test_registered_read_uses_the_guardian_once` |
| XR session or AR claimed without a device | probes required; sessions always inactive; avatar not AR | `test_every_route_is_declared_unsupported_and_inactive`, `test_plugin_never_claims_an_active_session` |
| Creative tool implies image/video/music generation | capabilities explicitly unavailable with reason | `test_only_text_is_available`, `test_plugin_status_does_not_imply_a_generator` |
| Device token or session key leaked to phone | masking and explicit omission in view and console snapshot | `test_snapshot_masks_every_identifier_and_omits_credentials`, `test_console_snapshot_exposes_a_redacted_device_section` |
| Device grants itself higher autonomy | trust writes are code/plugin-level and confirm-gated | `test_plugin_trust_is_confirm_gated` |
| Unsigned extension installed or auto-loaded | HMAC fail-closed, per-file digests, staging only | `test_verification_fails_closed_without_a_publisher_key`, `test_package_rejects_a_changed_file`, `test_unsafe_paths_are_rejected` |
| Feedback flips a capability or routes silently | ranking only on `capable=True`; `applied=False`; no `config_for` call | `test_capability_is_never_flipped_by_feedback`, `test_accepting_a_suggestion_performs_no_routing` |
| Worker thread touching Qt | plugins use `show_content` / no widgets; drafts on daemon thread | full browser suite and offline plugin tests |

## Verification

`.\\.venv\\Scripts\\python.exe tests\\run_all.py` → `ALL_OK`, exit 0. Eight new offline test
files were registered in `tests/run_all.py`. No push, tag or release.
