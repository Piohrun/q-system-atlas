# What the study software verifies

The project proposes a 25% reduction in median time to a correct, source-backed explanation, with no loss of correctness. It separately asks about confidence, maintenance, and the value of clone suggestions. These are three different measurements. Eligible comprehension timing includes reading, comparing, answering and citing the whole case within the specified limit. Upkeep measures inspection, editing and validation of a guide. Triage measures the slower of two independent per-pair judgments. Human outcomes are currently unmeasured. [Acceptance record](../../docs/acceptance.md) · [Comprehension design](README.md#preregistered-comprehension-decision) · [Upkeep](upkeep.md) · [Clone triage](../clone_triage/README.md)

## Software checks

The audit used temporary fabricated forms and mock grades. The cases below describe scorer behavior. None supplies a human timing observation or a completed pilot.

| Deliberate software input | Verified behavior |
| --- | --- |
| Empty comprehension returns | Insufficient evidence. Paired timing is null. |
| Anonymous source and Atlas forms from different public/synthetic cohorts | Intake rejects the foreign form before grading. |
| Exactly the registered timing threshold with all four balanced sequences, fully correct and cited throughout | The boundary is inclusive. |
| Apparently faster correct subset, but fewer substantively correct answers or fewer correct citations across all enrollees | Below local criteria for both loss scenarios. |
| Unreturned period, explicit timeout or equal attrition across all four sequences | Decision stays insufficient, including when the surviving paired subset reaches the timing threshold. |
| High-confidence correct answer with missing citation credit | Counts in the no-citation category; false high confidence requires an incorrect answer or an overclaim. |
| High-confidence answer with an unsupported claim | Counts as false high confidence and excludes that reviewer's pair from fully supported timing. |
| A reviewer’s elapsed seconds changed after blind grading | Before the repair the unchanged grades could produce a passing result. The scorer now detects that the submitted forms have changed. |
| A prepared comprehension ZIP gains an extra file | Previously the generic scorer accepted it. A newly registered packet receipt now detects the changed bytes. |
| A clone task’s code excerpts are replaced | Previously the registered report digest still passed. New plans bind the assigned task text and report the absent task files when a decision cannot be verified. |
| An upkeep seat’s original manifest is replaced | Previously a submitted repair could receive full credit despite a different starting packet. The scorer now checks available packet manifests. |

The original Gateway and Reporter packets were also read against the pinned public Git histories. Their blank forms, equal raw evidence and separate case revisions passed. The two tasks concern different subsystems. Within any cohort, view per-case and per-condition accuracy, citation, confidence and timing eligibility before interpreting the aggregate. The overall decision is about the registered cohort. A favorable total can coexist with a worse result on one case. The study has no pooled cross-cohort decision. Use a different anonymous cohort code for each independent enrollment.

The coordinator can score the comprehension and clone studies using their copied Python scripts in an offline directory. The upkeep assessor also uses the local Atlas manifest implementation to grade guide semantics. The grader determines whether a citation supports an explanation. The software can check a nonblank evidence reference, the grade consistency and the integrity of the returned forms. The participant reports the time, and the facilitator enforces grading independence and works from the original packets. File hashes verify preserved bytes; they cannot observe which files a person actually consulted.

The optional writer protocol exercises the roadmap's changed writer, existing assertion and unknown subscriber questions. It keeps native tool checks and actual participant work separate. [Writer study and independent Git/packet verifier](writers/README.md)
