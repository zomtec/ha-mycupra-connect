# AGENTS.md

Binding rules for AI agents working on this repository. They take precedence over
default agent behavior. When a rule conflicts with a user request, say so and ask.

Sections 5 to 10 describe the target state. Where the inherited code or its workflows
differ, list the differences first, then plan the change.

## 1. Project overview

Custom Home Assistant integration (HACS) that connects a Cupra Tavascan. The My CUPRA
app (`com.cupra.mycupra`) runs on a spare Android phone (planned: Samsung Galaxy A13).
The integration reads the app over ADB and will later operate it.

- Based on [its-me-prash/vwgroup-connect-ha](https://github.com/its-me-prash/vwgroup-connect-ha)
  (AGPL-3.0). Keep the license and all attribution notices.
- Reference for the repository layout, workflows and conventions:
  [zomtec/ha-kathrein-wallbox](https://github.com/zomtec/ha-kathrein-wallbox).

| Path | Responsibility |
|------|----------------|
| `custom_components/mycupra_connect/companion/` | Reads and operates the app over ADB |
| `companion/presets.py` | Screen presets per brand; My CUPRA is `_CUPRA` |
| `companion/screen.py` | Parses `uiautomator dump` output |
| `companion/transport.py` | ADB connection to the phone |
| `docs/` | Detailed documentation |
| `tests/` | pytest suite, anonymized UI dumps in `tests/fixtures/` |

Status on 2026-12-28, check before relying on it: `_CUPRA` is `verified=False` and
read-only (state of charge, range, lock state, ignition). Nothing has been tested with
the actual car or phone.

## 2. Phases

1. Set up the phone, install the integration, test reading.
2. Capture the screens with `uiautomator dump`, correct the read preset, cover it with
   tests.
3. Add controls one at a time: start/stop charging, charge target, climate.
4. Focus on My CUPRA and remove the other brands.

## 3. Working rules

- Reply to the user in German. Code, comments, README and release notes are in English.
- No code change without the user's go-ahead. Present larger changes as a plan first.
- One pull request per topic with the smallest sensible change. No drive-by refactoring.
- One thread per pull request. A thread takes care of a single pull request, including its
  review findings and CI fixes. Once it is merged, the thread reports the result and any
  open items and is closed. The next pull request starts in a new thread, even if it
  belongs to the same plan.
- A plan for larger changes may have its own thread that manages the plan. That thread does
  not implement any pull requests itself.
- `main` is the main line. Pull requests come from short-lived feature branches.
- The original repository is the remote `upstream`. Take over its updates selectively.
- **Ask the user before** changing the architecture, dependencies, the minimum Home
  Assistant version or workflows, and before breaking changes or migration code.
- Merge only with the user's go-ahead and green CI. Exception: trivial Dependabot pull
  requests (GitHub Actions, test and development packages). Report those briefly
  afterwards.
- Never guess app or device behavior. Sources are the manufacturer's documentation and
  the anonymized UI dumps in this repository. If they do not cover it, ask.
- Have larger or complex changes reviewed by a second, independent Claude in a separate
  review thread before merging.
- Before larger releases, do an architecture review with a numbered list and work
  through the items one by one.
- Back pure refactorings with a before/after comparison of all entities.

## 4. Safety and privacy

- Commands to the car, changes to Home Assistant and pushes need the user's explicit
  approval for exactly that action.
- Never commit passwords or tokens. Only the user signs in to the app.
- Raw UI dumps contain the VIN, location and name. Keep them in `dumps/` and never commit
  them. Before saving the first dump, check that `.gitignore` lists `dumps/`.
- Stop on an unknown screen or a different app version.
- VW limits the number of requests: test commands sparingly.

## 5. Home Assistant rules

- Follow the
  [Integration Quality Scale](https://developers.home-assistant.io/docs/core/integration-quality-scale/)
  and keep `quality_scale.yaml` up to date.
- Access the device only through the coordinator, keep runtime data in
  `entry.runtime_data`, and make everything async.
- Build each `unique_id` from the serial number (here: the VIN) plus a fixed key. Never
  change it afterwards.
- The config flow validates by actually reading, prevents duplicates and supports
  reconfigure.
- Reject invalid input with a translated error message. Never correct it silently.
- Catch specific exceptions only. Fix causes, not symptoms.
- Log problems only, and each state change only once.
- No serial numbers, VINs, hosts or credentials in logs, diagnostics, tests or the
  repository.

## 6. Translations

- No hardcoded UI text in the code. Patterns that recognize app text belong in the preset.
- Keep all translations complete and use the correct technical terms of each language.

## 7. Compatibility

Assume there are other users. Make breaking changes only when necessary and always list
them in the release notes.

## 8. Checks and tests

These run on every push, every pull request and every night:

- `ruff check`, `ruff format --check`, `mypy`, `pytest`, HACS validation and hassfest;
- `mypy` additionally against the newest stable Home Assistant release.

Rules for tests and documentation:

- Every behavior change comes with a test. Every bug fix starts with a failing test.
- Tests need no real hardware and no network.
- One test ensures that all translation files have the same structure.
- `README.md` and `docs/` match the code. Keep the README short, details go into `docs/`.

## 9. Releases

- Create a release only when the user explicitly asks for it.
- Releases are created by a workflow: only from `main`, only with green CI, with a checked
  version, and after a dry run.
- `manifest.json` stays at `0.0.0`. The workflow sets the version.
- Test risky device behavior on real hardware in a pre-release first.

## 10. Definition of done

- [ ] The change is minimal and addresses exactly what was requested.
- [ ] All checks from section 8 pass and new behavior is covered by tests.
- [ ] Translations, `README.md` and `docs/` match the code.
- [ ] No approval required by sections 3 and 4 is missing.
- [ ] The diff contains no credentials, VINs, locations, names or raw UI dumps.
