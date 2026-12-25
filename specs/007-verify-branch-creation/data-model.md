# Data Model: Verify Branch-Creation Pushes

## Branch-Creation Push

| Field | Constraints and use |
| --- | --- |
| Event ID or ordinal, project ID, branch | Existing discovery validates scope and excludes configured projects; the report uses these values to identify affected events. |
| Activity timestamp | Existing UTC-normalized event time; determines period eligibility and dates verified occurrences. |
| Creation action and previous commit | Require the creation signal and an explicitly null or full all-zero `commit_from`; distinguish omitted or invalid values before existing normalization. Existing deletion and invalid-tip checks retain precedence. |
| Pushed tip | Full nonzero 40-hex `commit_to`, using existing pushed-tip validation; first requested object. |
| Declared count | Track raw value and presence. An actual integer 0 verifies an empty span; integers 1-20 require corroboration. Missing, null, bool, string, decimal, negative, and over-cap values are invalid. |

## Bounded Commit Object

- `id`: Full nonzero 40-hex ID matching the requested ID case-insensitively. Compare walked IDs canonically to detect repetition.
- `author_email`: Usable string under the existing author identity rule. Validate even for a nonmatching author; a valid nonmatching author is filtered only after the walk succeeds.
- `parent_ids`: Explicit list of full nonzero IDs. One parent is required unless the final object is a root, when an explicit empty list is valid. Validate the final object's parent metadata but do not fetch beyond it. Reject multi-parent objects, malformed links, and cyclic ancestry evidenced within the walk.
- Reporting fields: `short_id`, `message`/`title`, `web_url` are consumed by the existing occurrence model with its existing safe fallbacks; provided display data must not replace required ID, author or parent evidence. No stats, pipeline or commit date is required for verification.

A push owns one ordered, run-local candidate span. A candidate may have independently verified occurrences in other pushes. Author/date/identity decisions are applied to qualifying occurrences, not to the count itself.

## Verification and Reporting States

| Event state | Transition and outcome |
| --- | --- |
| Not eligible for this feature | Retain existing discovery, invalid-tip, deletion, equal-tip or ordinary push handling. |
| Count verified zero | Produce an empty verified span; no new evidence reads. |
| Count verified positive | Stage the requested tip and required parent objects privately. After each validated step, continue only if another object is required. |
| Span verified | Pass all staged candidates to existing authorship and commit-scoped classification. Qualifying rows enter the ordinary occurrence/deduplication flow. Classification failure remains a separate required-coverage gap. |
| Membership unverified | Discard the whole staged span and add one scoped `unverified branch creation` gap for that event. A terminal stop also retains the existing request-limit outcome. |

See the [boundary contract](contracts/branch-creation.md) for wire and CLI behavior.
