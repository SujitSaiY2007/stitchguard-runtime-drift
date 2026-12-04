<p align="center">
  <img src="docs/assets/stitchguard-logo.svg" alt="StitchGuard logo" width="160">
</p>

<h1 align="center">StitchGuard</h1>

<p align="center">
  <b>Cross-layer runtime incident reconstruction and safe, human-approved response.</b><br>
  See the signals. Stitch the evidence. Respond with confidence.
</p>

<p align="center">
  <a href="https://stitchguard-runtime-drift-c9avvjtsvcwbunvwglocnr.streamlit.app/">Live app</a> ·
  <a href="https://youtu.be/vYvBz5n14RE">Demo video (under 3 min)</a> ·
  <a href="KIRO_USAGE.md">How we used Kiro</a> ·
  Kiroween 2026
</p>

<p align="center">
  <a href="https://youtu.be/vYvBz5n14RE" title="Watch the StitchGuard demo on YouTube">
    <img src="docs/assets/stitchguard-demo-video-thumbnail.jpg" alt="Watch the StitchGuard demo video on YouTube" width="720">
  </a><br>
  <sub>▶ Click to watch the demo on YouTube (under 3 minutes)</sub>
</p>

| | |
| --- | --- |
| **Live app** | [https://stitchguard-runtime-drift-c9avvjtsvcwbunvwglocnr.streamlit.app/](https://stitchguard-runtime-drift-c9avvjtsvcwbunvwglocnr.streamlit.app/) |
| **Demo video** | [https://youtu.be/vYvBz5n14RE](https://youtu.be/vYvBz5n14RE) |
| **Source code** | [https://github.com/SujitSaiY2007/stitchguard-runtime-drift](https://github.com/SujitSaiY2007/stitchguard-runtime-drift) |
| **Kiro write-up** | [KIRO_USAGE.md](KIRO_USAGE.md) |

<p align="center">
  <b>Category:</b> Frankenstein &nbsp;·&nbsp; <b>Also entered for:</b> Best Student Project (Frankenstein)
</p>

---

## The problem

When something goes wrong at runtime, the clues are scattered across tools. A process monitor sees a burst of child processes. A network tool sees an outbound traffic spike. A health checker sees missed heartbeats. Each alert on its own looks minor, so an engineer has to line up timestamps and identifiers by hand to discover they are one incident.

## What StitchGuard does

StitchGuard is a Frankenstein: three unrelated telemetry sources, a drift and correlation engine, a visual investigation UI, a safe response simulator and an MCP server, stitched into one workflow.

1. **Replays** process, network and heartbeat telemetry from deterministic JSONL traces.
2. **Detects drift** against documented per-metric baselines (warning and critical thresholds, each with a written rationale).
3. **Correlates** alerts only when they share a host plus a service or process **and** fall inside a 60-second event-time window. Time proximity alone never links two events.
4. **Reconstructs** linked evidence into an incident on the **Autopsy** timeline, live: as replayed evidence arrives, an incident appears as High once two sources link and escalates to Critical when the third joins. The timeline has three swimlanes, with "sutures" stitching events across lanes and labelled with the time gap between them.
5. **Explains** every link: shared keys, time deltas, triggered rules, and a visible *correlated, not proven* note.
6. **Refuses to over-escalate.** A lone anomaly stays an amber *isolated signal, not escalated* finding instead of a false critical incident.
7. **Recommends a response** (isolate service, pause ingestion, preserve evidence). Nothing happens until a person presses **Approve & simulate**, and the action is then **simulated** against an in-memory environment, never the host. Approvals, rejections and outcomes go to a SQLite audit trail and can be exported as JSON.
8. **Lets Kiro investigate**: a read-only MCP server exposes incidents and link explanations to the Kiro agent.

### Severity ladder

| Distinct alerting sources | Severity |
| --- | --- |
| 1 | Warning (isolated signal, not escalated; never an incident) |
| 2 | High, or Critical if any alert is critical |
| 3 | Critical |

## Try it

**Online:** open the [live app](https://stitchguard-runtime-drift-c9avvjtsvcwbunvwglocnr.streamlit.app/). If Streamlit shows a wake-up button, click it and wait about 30 seconds.

1. Choose **Cascading failure** and press **Auto-play**. Watch the stitches appear between lanes.
2. Open the incident and read the evidence panel.
3. Press **Approve & simulate**, then check the audit history and export the incident JSON.
5. Switch to **Isolated Anomaly** to see a single spike correctly left as an *isolated signal, not escalated*.
6. **Normal Runtime** produces no alerts at all.

No login, API key or special hardware is needed.

**Locally** (Python 3.11 or newer), from the [GitHub repository](https://github.com/SujitSaiY2007/stitchguard-runtime-drift):

```bash
git clone https://github.com/SujitSaiY2007/stitchguard-runtime-drift.git
cd stitchguard-runtime-drift
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

## Architecture

```mermaid
flowchart LR
    subgraph Sources
      P[Process telemetry]
      N[Network telemetry]
      H[Heartbeat telemetry]
    end
    P & N & H --> R[Deterministic JSONL replay]
    R --> E[Pydantic event contract]
    E --> D[Baseline drift detector]
    D --> C[Event-time correlation engine]
    C --> I[Incident builder]
    I --> UI[Autopsy command-center UI]
    I --> PE[Policy engine: recommend]
    PE -->|human approval| SIM[Simulated environment]
    SIM --> DB[(SQLite audit trail)]
    DB --> UI
    I --> MCP[Read-only MCP server] --> K[Kiro agent]
```

| Module | Responsibility |
| --- | --- |
| `adapters/` | Replay and source-specific input mapping |
| `core/event_schema.py` | Strict, UTC-aware Pydantic event and incident contracts |
| `core/baseline_detector.py`, `config.py` | Per-metric baseline rules and drift alerts |
| `core/sliding_window.py` | Streaming event-time window with late-event and duplicate handling |
| `core/correlation_engine.py` | Entity-linked grouping, severity ladder, explanations |
| `core/incident_builder.py` | Incidents, isolated findings, sequence steps and sutures |
| `core/policy_engine.py` | Recommendation rules and approval-gated simulation |
| `core/pipeline.py` | One call from scenario to everything the UI shows |
| `database/storage.py` | SQLite incident and action audit history |
| `ui/`, `app.py` | Streamlit Autopsy command center |
| `mcp_server/` | Read-only MCP tools for Kiro |

The UI holds no detection logic, and only `core/pipeline.py` is called from it.

## Safety by design

- Containment is **simulation only**. The policy module may import only an allow-listed set of modules, and a property test parses its source to prove it never reaches `subprocess`, `os`, `signal`, `socket`, `shutil` or any other host API.
- No simulation runs without explicit approval, and rejections are audited too.
- The MCP server is read-only. It has no approve or simulate tool, so a person always makes the call.
- Explanations never claim causation. A test bans words such as "caused" and "root cause".

## Quality

```bash
ruff check .
pytest -q
```

566 tests, including 17 Hypothesis property tests covering arrival-order independence, no linking across hosts, the 60-second span bound, duplicate idempotence, the severity ladder, JSON round trips and simulator safety. A property test found a real floating-point overflow in the drift score, which was then fixed. GitHub Actions runs Ruff and the full suite on every push and checks that the `.kiro/` workspace is present.

## Built with Kiro

All detection, correlation, incident, response, UI and MCP code was built through native Kiro specs with human review gates, steered by seven steering documents and guarded by three agent hooks. The full account, including what we decided versus what Kiro generated, is in **[KIRO_USAGE.md](KIRO_USAGE.md)**.

```text
.kiro/
├── specs/
│   ├── drift-and-correlation-engine/        requirements, design, tasks
│   ├── incident-autopsy-and-safe-response/  requirements, design, tasks
│   └── SPEC-01 … SPEC-06                    earlier reference specs
├── steering/   product, architecture, event-contract, coding-standards, testing, security, ui-design
└── hooks/      event-contract validator, targeted test runner, pre-task quality gate
```

## Demo scenarios

| File | Events | Expected result |
| --- | ---: | --- |
| `scenarios/normal_runtime.jsonl` | 15 | No alerts, no incident |
| `scenarios/cascading_failure.jsonl` | 20 | One critical incident linking process, network and heartbeat evidence within 49 seconds |
| `scenarios/isolated_anomaly.jsonl` | 15 | One isolated network warning, not escalated |

The traces are synthetic and were written for this project. They contain no production data. The engine never looks at scenario names; its results depend only on event data.

## Known limitations

- Telemetry comes from replayed traces; live collectors are future work.
- On Streamlit Community Cloud the SQLite audit file resets when the app restarts.
- Correlation is a probable sequence, not proof of causation.

## Pre-existing work

The repository was created on 1 December 2026, inside the Kiroween submission period. Before Kiro credits were available, a foundation was prepared with another AI assistant: the event schema, the three scenario fixtures, the replay adapter, an initial Streamlit screen, CI, the reference specs, steering documents and hooks. All product logic was then built with Kiro; commits prefixed `kiro:` mark that work. See [docs/BUILD_PHASES.md](docs/BUILD_PHASES.md).

The idea was inspired by the author's earlier university Computer Networks case study on eBPF syscall telemetry. No code, data, models or figures from that project are used here.

## License

[Apache License 2.0](LICENSE).
