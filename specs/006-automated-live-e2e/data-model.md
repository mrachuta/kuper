# Data Model: Automated Live E2E Verification

No production data or schema changes. The test harness owns these records.

| Record | Fields and validation |
| --- | --- |
| Run authorization | Mode, exact opt-in, allowed origin, sandbox path and expected positive numeric project ID for writes, effective UTC period. Missing or invalid authorization never advances to mutation. |
| Actor | Collection account and sandbox/setup actor, verified account IDs, primary email and optional confirmed alias. API secrets are accessed through a private, non-printable interface; never part of evidence or pytest parameters. SSH credentials stay in operator-managed identities outside the repo. |
| Sandbox intent | Unique run and case IDs; operation; numeric project ID; exact temporary ref(s) or MR source/target pair; expected prior tip or MR state; expected resulting tip or unique write marker. Record intent before submission. A new ref must have been absent, and a ref updated or removed later must be owned by this case and not default or protected. |
| Sandbox resource | Ref name, last confirmed head, ownership evidence; or MR IID, matching run marker, exact source and target project IDs/branches, known state. Unique to the case; never infer ownership from a name prefix alone. |
| Contribution evidence | Authenticated Activity event ID, project, branch, before/after full IDs, UTC timestamp, independently expected membership, eligible author, parent IDs, and MR result SHAs. Collector trace confirms direct-range and classification reads. Compare full IDs (from evidence and report source links); compare displayed date at UTC minute precision. |
| Verification result | Process exit, verified/incomplete status, safe selected rows, report-written flag/path, exact-notice and secret-scan booleans, and narrow request evidence. Do not retain response bodies, headers, raw config, raw child exception text or unchecked output in diagnostic objects. |

**Lifecycle**: Deselect or skip -> authorize -> establish prerequisites -> record intent -> submit once -> confirm or mark outcome unknown -> reconcile under the same authorization -> exercise assertions -> clean up and read back. Enter `finally` before recording the first mutating intent. Unknown ownership never authorizes cleanup; unresolved state makes the case fail with a safe recovery reference. A fresh run uses a new ID and never resumes or automatically replays writes from an interrupted run.
