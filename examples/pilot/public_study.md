# Review two public TorQ startup changes

This optional cohort asks an engineer to explain a real process startup change, follow its helper, distinguish an observation from a deployment assumption and cite the evidence. Each case is a first-parent TorQ commit that replaces one q source line in one file. Both tool conditions receive the full committed q source from each side, its upstream license, a Git diff and the same native q probe observations. The Atlas condition also receives the offline system bundle. Only the local packet generator copies TorQ source.

| Case | Public change and grounded question |
| --- | --- |
| Gateway discovery | When registration is disabled, which startup calls are still requested? Which live connections, if any, finished registration? [Base guard](https://github.com/DataIntellectTech/TorQ/blob/c7ab3674234bc34247f74a4211652ca81e66b8a2/code/processes/gateway.q#L535) · [Head guard](https://github.com/DataIntellectTech/TorQ/blob/c52c9673d1a2e0777af9b6d1c8c01e9c3c9fbb9a/code/processes/gateway.q#L535) · [Discovery retry](https://github.com/DataIntellectTech/TorQ/blob/c52c9673d1a2e0777af9b6d1c8c01e9c3c9fbb9a/code/handlers/trackservers.q#L158) |
| Reporter scheduling | What start and period are requested for the date check? When did a deployed callback actually fire? [Base registration](https://github.com/DataIntellectTech/TorQ/blob/d354ba13bd6891dacc25e5f901ce737d19ddb7cf/code/processes/reporter.q#L315) · [Head registration](https://github.com/DataIntellectTech/TorQ/blob/df6a81e29fa59dd8de138760fc6f76f8a2bb0103/code/processes/reporter.q#L315) · [Timer insertion](https://github.com/DataIntellectTech/TorQ/blob/df6a81e29fa59dd8de138760fc6f76f8a2bb0103/code/common/timer.q#L38) |

**Facilitator evidence.** For Gateway, native q executed the exact startup fragment against a stub that starts returning a synthetic server after the first retry. With registration disabled, retries went from one to zero and the initial startup call remained. With registration enabled, both revisions retried once. The stub logged a requested sleep without sleeping or contacting a server. For Reporter, a fixed clock and a recording timer function captured a change from a start at 12:34:56 with a 20-second cadence to a midnight anchor with a one-day cadence. The two other registrations kept their periods. Neither the identity of a registered production gateway nor an actual reporter callback firing was observed. [Native capture, source hashes and stub hashes](public_observations.json) · [Four questions per case and grading anchors](public_cases.json)

The cases share the same four prompts and grading scale. Gateway involves configuration, control flow and a service registry. Reporter involves q temporal values, a projected scheduler function and a separate direct startup call. The Gateway packet has 214 q files per side and the Reporter packet has 203. Familiarity with either subsystem, q clocks and IPC can affect difficulty. No participants have completed this published preparation exercise. Case difficulty, team comprehension and time savings remain unmeasured.

## Generate the facilitator’s private study

Use a local TorQ checkout or bare clone containing all four commits. The generator reads committed Git objects. The two cases have separate raw and Atlas material directories. A licensed q executable is optional for independently repeating the retained native observations. Building packets from the observations works without q.

```sh
python3 examples/pilot/public_materials.py --torq /local/public/TorQ \
  --atlas-install /local/frozen/q-system-atlas --cache /work/pilot-cache.sqlite \
  --out /work/public-materials
python3 examples/pilot/pilot.py prepare --materials /work/public-materials/materials.json \
  --cohort public-round1 --participants 4 --seconds 900 --out /work/public-study
python3 examples/pilot/public_verify.py --study /work/public-study --torq /local/public/TorQ
```

Give each enrolled reviewer one assigned period ZIP at a time. Keep this page, the study plan, the source materials manifest and grading anchors with the facilitator. The counterbalanced assignment, masked grading, missing-session handling, minimum evidence and preregistered criteria come from the standard comprehension protocol. [Facilitation and scoring](README.md)

To repeat the six native fragment runs, use `python3 examples/pilot/public_materials.py --torq /local/public/TorQ --verify-native /path/to/q`. The checker compares returned values plus the exact Git source, extracted lines and generated probe hashes for each side. Both native probes record requested local actions under controlled substitutions. Operators can examine the generated scripts to see exactly what ran.

For the recorded preparation, the offline verifier checked eight sealed packets, compared every copied source file to Git, verified identical raw materials across conditions, and found empty response forms. A separate scratch check processed fictitious forms through masking and scoring. The cohort retained zero returned responses. [Sealed packet verification](public_packet_check.json)
