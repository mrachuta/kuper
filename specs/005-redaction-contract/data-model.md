# Data Model: Credential Redaction Contract

All entities are transient in-process values. No new persisted configuration, credential store or telemetry is introduced.

| Entity | Fields and relationships | Validation and lifetime |
| --- | --- | --- |
| Protected credential | Exact string; origin is validated config or a recovered candidate | Nonblank string only; never stringify other input or trim an eligible value for matching. Retain only for the run or diagnostic. |
| Candidate set | Ordered, unique protected strings; decoded and source spellings and nonblank multiline portions | Longer first, ties by discovery order; retain available scanner results on failure; ignore standalone block indicators. Does not become accepted configuration. |
| Redaction proposal | Original safe context, protected set, ordered marker candidate, proposed output or exhaustion | First proposal that leaves no complete protected value in the output or relevant joins wins. Exhaustion is distinct from a successful no-op. |
| Pending stream tail | Per-channel and emission-order suffixes needed to recognize a future completion; any temporarily held text and its destination | Advance tracking only for accepted emission. Flush preserves matching context; close seals one sink without losing the state needed by the other; context exit finishes the guard and restores streams. |
| Diagnostic | Controlled wording variant; optional one-based source position; assembled text or suppressed result; outcome/status | Check the complete emitted text before release. Never attach raw document text or parser excerpts. Suppression does not change the failure outcome. |
| Report candidate | Unchanged collected row identities, redacted dynamic values, escaped source, rendered text/attributes, and destination | Construct in memory. Verify before filesystem staging. On conflict discard candidate and leave destination untouched; on success retain atomic publication. |

## State Transitions

- **Stream**: passthrough for no eligible credential; otherwise active -> emit safe text or withhold unsafe completion -> flush (still active) -> optional one-sink close -> finalize -> restore original streams. Non-string delegation does not advance text-matching state when rejected.
- **Config**: read -> validate or reject -> assemble controlled diagnostic -> verify and emit, or suppress -> exit 1. Only a valid configuration can proceed to authenticated reads.
- **Report**: collect result -> assemble redacted candidate -> verify or refuse -> stage -> publish atomically -> announce. A safety refusal never enters staging. A local write failure cleans up the attempt and never announces success.

See the [specification](spec.md) and [boundary contract](contracts/redaction.md) for acceptance behavior.
