# Increment 2 — core expansion contracts and security assessment

All modules are local, Qt-free, offline-testable and add no dependency to `requirements.txt`.
Each service reuses an existing engine; none starts a second scheduler.

## `core.computer_control` — governed capability boundary

- `register(name, tool, action, risk, description)` holds a code-level map of act-on-PC
  capabilities. `capabilities()`, `get()` and `status()` expose it redacted.
- `authorize(capability, source, parameters)` combines the Guardian verdict with a **risk
  floor**: `medium` and `high` capabilities can only become MORE restrictive. A stored policy
  cannot make a screenshot or an app close silent.
- `invoke(capability, runner, parameters, source)` calls `runner` at most once. `allow` runs
  it, `confirm` parks the same callable behind `core.confirm` with a fresh key, `deny` never
  executes. A model-written `confirmed=yes` in `parameters` is ignored.
- Wired into `plugins/_hand_gesture_core._run_action`: a camera gesture is treated as the
  trusted `background` source. Media cues run under policy; a screenshot needs a fresh yes/no;
  an emergency stop blocks every gesture action. The real driver remains the existing action
  handler.

## `core.personal_cloud` — local pairing and an honest outbox

- `pair(label)` generates a local code with `secrets`; `unpair()` forgets it but keeps prepared
  records. `status()` masks the code and reports `delivery=declared_only`,
  `transport=not_implemented`.
- `enqueue(kind, payload)` appends a bounded record to `memory/personal_cloud/outbox.json`,
  redacting secret-looking values. `outbox()` / `prepare_batch()` only READ; every record says
  `delivered=False`.
- `configured_endpoint()` reads only a user-owned setting through `config_manager`. No address,
  account or credential is invented, and configuring an endpoint does not create a transport.
- The `personal_cloud` plugin confirm-gates `unpair`. `plugins/cloud_agent.py` is deliberately
  **not** created: `actions/reminder.py` would then announce Telegram delivery that does not
  exist. That path stays inert and honest until a user-owned service is supplied.

## `core.research_lab` — evidence view over the existing runner

- `ResearchLab(engine, executive)` starts research through `Executive.delegate` on the same
  `TaskEngine`. `start / get / list / status / report / stop / status_line`.
- `status()` reads the runner's OWN artifacts (`plan.json`, `sources.json`, `findings.jsonl`)
  from `engine.store.workdir(task_id)`: sub-questions, sources, exact-quote findings and
  missing quotes. Missing files are reported as unknown, not zero.
- `report()` marks a mission complete only when every task is done. A partial mission names
  what is still open. Tests also cover the existing `quote_support` and `fix_citations`
  checks, so a fabricated quote or an unread citation cannot quietly pass.

## `core.dev_studio` — durable studio view

- `record(snapshot)` is called from `actions/dev_agent._publish`. It writes a bounded, redacted
  job record to `memory/dev_studio/jobs.json` and ignores duplicate progress updates. If no UI
  is attached, the job is still recorded; a disk failure never stops a running job.
- `jobs()`, `get()`, `status()` answer "what did the coding agent last change and was it
  checked?" from real published states. No state is upgraded to `done` by this module.
- `preflight(folder)` reports the Guardian decision and local facts; it changes no file.
- `run_tests(folder, stack)` calls the existing `core.code_checks.run_tests`. It returns
  `checked=False` when no result came back — never a false pass. The plugin confirm-gates tests
  because they execute project code.

## `core.predictions` — grounded suggestions only

- `derive(memory, now)` produces low-confidence suggestions ONLY from stored facts with
  time-commitment words and monitors with no recent check. The stored value is quoted back as
  the reason. No model, clock invented dates, or network call.
- `evaluate()` merges with prior decisions so a dismissed suggestion stays dismissed;
  `dismiss()` / `accept()` record a decision and perform no action.
- `plugins/predictions` shows them through the new thread-safe `JarvisUI.show_insights`, which
  emits `_insights_sig` to a Qt-thread slot and mirrors a short `insights` message to phones.

## Security assessment

| Risk | Control | Evidence |
|---|---|---|
| Gesture silently screenshots the desktop | `medium` risk floor + fresh confirm; runner never called inline | `test_medium_risk_is_confirm_gated_and_never_runs_inline`, `test_gesture_scene_uses_the_governed_boundary` |
| Policy file opens a high-impact action | risk floor only tightens; Guardian remains independent | `test_high_risk_stays_confirm_even_when_stored_policy_allows` |
| Emergency stop bypassed by a camera pose | Guardian stop checked before any capability runs | `test_policy_deny_and_emergency_stop_are_enforced` |
| Model writes `confirmed=yes` | `core.confirm` issues a fresh key; arguments ignored | `test_model_written_confirmed_cannot_open_the_gate` |
| Cloud sync falsely reported delivered | no transport; every row says `not_implemented` / `delivered=False` | `test_enqueue_redacts_secrets_and_marks_nothing_delivered`, `test_batch_never_claims_delivery` |
| Secret leak into prepared/synced data | redaction at write time for both outbox and studio records | `test_enqueue_redacts_secrets...`, `test_record_is_bounded_redacted_and_deduplicated` |
| Fabricated research evidence | runner's saved artifacts are read, not inferred; quote/citation helpers tested | `test_status_reads_saved_evidence_not_a_guess`, `test_quote_support_rejects_an_invented_quote`, `test_fix_citations...` |
| Test failure reported as pass | `checked=False` when no result is returned | `test_run_tests_never_turns_a_missing_result_into_a_pass` |
| Prediction treated as fact or command | `low` confidence, quoted reason, `transport=none`, explicit note on screen | `test_empty_memory_produces_no_invented_suggestions`, `test_status_line_reports_counts_not_success` |
| Worker thread touching Qt | new UI bridge emits a signal; slots run on the Qt thread; phone message uses `_to_phone` | `test_plugin_shows_suggestions_through_the_thread_safe_bridge`, full browser suite |

## Verification

`.\.venv\Scripts\python.exe tests\run_all.py` → `ALL_OK`, exit 0. Five new offline test
files were registered in `tests/run_all.py` (36 new tests). No push, tag or release.
