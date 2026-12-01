# SPEC-01 — Product Foundation and Application Shell

## Objective

Establish a deployable, offline-first Streamlit application shell that makes the project scope, supported scenarios, and specification readiness visible without importing unfinished core modules.

## Requirements (EARS)

- **SG-01.1:** WHEN the application starts, THE SYSTEM SHALL render the StitchGuard title, project purpose, and simulation-only notice.
- **SG-01.2:** WHEN a user selects a committed scenario, THE SYSTEM SHALL load its JSONL records from the repository without an external API request.
- **SG-01.3:** WHEN a scenario file is missing or malformed, THE SYSTEM SHALL show a controlled data-quality message and preserve application availability.
- **SG-01.4:** WHEN the application displays workspace readiness, THE SYSTEM SHALL report the presence of the required Kiro steering, specification, and hook files.
- **SG-01.5:** WHEN the application is deployed on Streamlit Community Cloud, THE SYSTEM SHALL start from the root `app.py` entry point using declared dependencies and no secrets.

## Acceptance criteria

- [ ] A clean environment can install `requirements.txt` and launch `streamlit run app.py`.
- [ ] All three scenario names are selectable.
- [ ] Raw event count and event rows are visible.
- [ ] No engine stub is imported merely to render the foundation shell.
- [ ] Missing fixture errors are caught and shown clearly.
- [ ] The UI clearly labels replay and containment as simulation.

## Architecture and data flow

`app.py` loads `config.py`, discovers the local scenario directory, reads the selected JSONL fixture, and passes safe data to the UI. It may use Streamlit and Pandas for presentation. It must not implement detection or correlation logic. Workspace readiness is a filesystem check, not a substitute for Kiro validation.

## Tasks

- [ ] Confirm configuration defaults and repository-relative paths.
- [ ] Build the Streamlit page shell and theme-aware styling.
- [ ] Add scenario selector and fixture reader.
- [ ] Add event count/source summary and raw event inspection.
- [ ] Add Kiro workspace readiness panel.
- [ ] Add friendly error states and simulation-only notice.

## Test plan

- Unit test scenario discovery and missing-file handling.
- Smoke-test importing and running the app module in a headless Streamlit test context where practical.
- Verify the bootable shell does not import unfinished core modules.
- Verify the root entry point works with no environment secrets.
