# Human triage of duplicate q source

This exercise asks two q engineers whether a source match identifies another site worth inspecting during maintenance. It records judgments and active review time against an immutable Git revision. Run preparation and scoring locally. Keep the facilitated study separate from test data.

## Prepare

Choose the repository, exact revision, public or internal project identifier, sample size and seed before inspecting the results. Pin the Atlas checkout and parser as well. For the public fixture, stage TorQ and run the following.

```sh
python3 examples/clone_triage/study.py prepare \
  --repo ./TorQ --repository-id AquaQAnalytics/TorQ \
  --ref e901a32e044f14b7d3b3a6a117119ed8c6b36f99 \
  --seed public-01 --per-mode 12 --out ./triage
mkdir ./returned
```

The facilitator keeps `triage/facilitator/`. It contains the two unmodified default-threshold detector reports and `plan.json`, with their SHA-256 digests, the frozen decision rules, mode assignments, group fingerprints, evidence IDs, Git blob IDs and byte ranges. Indexing runs against local Git objects. Subsequent scoring needs only Python and the prepared files.

The sample uses SHA-256 ordering from the seed, detector and group fingerprint. A group contributes at most one pair. Members are chosen in deterministic order, preferring different function names when available. Block groups are sampled first. Each pair of named source definitions is included at most once across both modes. Eligible groups compete for up to the chosen number of slots per mode. Groups sharing an already selected function pair may be excluded. Up to four additional pairs combine sites from different sampled groups. These context pairs have no ground-truth label. They prevent reviewers from assuming every presented pair came directly from a detector.

Each reviewer gets only their own `packets/R1/` or `packets/R2/` directory and read access to the same local revision. The tasks list source excerpts, locations and evidence IDs in an independently shuffled order. The packets omit detector labels, group fingerprints, other reviewers' responses and scoring thresholds. Reviewers may infer the source of a pair from the code. Freeze and retain the facilitator plan before collecting responses.

## Review and score

1. Each person works independently. Start a timer for each pair, including time spent opening the referenced Git blobs. Stop after ten minutes. Reviewers can pause between pairs.
2. In the supplied JSON form, record `source_match` as `yes`, `no` or `unsure`. Use `yes` if both excerpts show a common q operation or expression. Record `worth_following` separately using the same choices. Use `yes` if a change to one site would prompt inspection of the other. Record whole `elapsed_seconds` and an optional reason. At the time limit enter 600 and use `unsure` for any unresolved judgment.
3. Return each reviewer's JSON form under its original name. For a partial session keep the empty rows. The scorer checks reviewer, study, case IDs, artifact digests and the registered rules. Duplicate submissions and incomplete individual rows cause errors.

```sh
python3 examples/clone_triage/study.py score --study ./triage --responses ./returned
```

The population is groups emitted by the selected detectors on this repository at this revision. For each mode the score reports planned pairs, submitted judgments, pairs reviewed by both people, agreement counts, disagreements and median review time. For each paired case it takes the slower of the two reviewers' times. It reports context pairs separately.

### Preregistered local follow-up decision

Each mode requires **at least eight distinct sampled groups** and two finished reviews for every sampled pair in that mode. Of these pairs, both people must find at least 70% worth following and at least 90% a technical source match. The median of the slower review times must be at most 180 seconds. An unresolved judgment counts in the denominator. A mode meeting all three thresholds merits a larger local follow-up under this protocol. These thresholds are project evaluation choices. Document a different protocol version before collecting responses if the team requires different criteria.

The judgments measure human acceptance and perceived technical similarity. Proving behavioral equivalence, estimating detection recall or obtaining a ground-truth accuracy rate requires separate evidence. Repeated contexts can make the sampled groups statistically dependent. Use the per-mode counts and disagreement reasons when interpreting this small, repository-specific exercise. The four block groups found in the pinned TorQ revision fall below the eight-group decision minimum even if both reviewers complete every case. The public packet can still be used to practice triage.

New packets include `facilitator/grade.py`, a standalone Python scorer. Copy the prepared study, including both original `tasks.txt` files, and the returns to an offline machine. Run `python3 -I triage/facilitator/grade.py score --study ./triage --responses ./returned` from any working directory with the indicated paths. The scorer verifies the prepared task text against its registered digest before a local decision. Each mode also reports each reader’s missing cases, yes/no/unsure counts and judgments submitted at the time limit. A negative technical judgment reflects one reviewer’s assessment of the sampled pair; it supplies no ground-truth false-positive rate. Older plans report their available verification. The comprehension study’s 25% time criterion applies to different tasks and has its own protocol.
