# Data Model: Trustworthy GitLab Commit Reporting

| Entity | Fields and rules |
| --- | --- |
| Report period | Run-start timestamp, UTC start date, optional UTC end date; explicit dates form a half-open interval [start midnight, day after end midnight). Omitted end uses the run-start cutoff. Reject invalid or reversed ranges and starts older than 32 UTC calendar days before networking. |
| Reporting scope | Instance origin, authenticated account, supported author emails, configured exclusions, distinct discovered `(project ID, branch)` pairs. Filter exclusions by whole path or namespace boundary before follow-up. |
| Push evidence | Event ID, actor, observed timestamp, project, branch, before and after commit identifiers, event kind and resolution status. Event actor is not commit author. Multiple events may reference the same pair; preserve distinct ranges. Missing or contradictory required evidence is unresolved, not empty. |
| Commit occurrence | Full commit ID, verified author, originating event, observed push timestamp, included project/ref and source link. Commit dates and current branch presence are not evidence of in-period push membership. Merge-request context can identify originals or generated results but cannot supply push timing by itself. |
| Report row | Exactly one row per full commit ID per report; separate IDs sharing a short display ID remain separate. Use earliest qualifying in-period observation for the date; choose the display occurrence deterministically, favoring a verified target over its source where applicable. |
| Coverage gap | Stage, known project/ref or event, reason, and actionable description. No credentials. Gaps can coexist with verified rows. |
| Optional detail | One of not requested, available, or unavailable; tracked separately from collection coverage. |

A run starts pending. After required Activity and commit evidence is evaluated, it becomes complete with matches, complete without matches, or incomplete. Any unresolved required evidence yields incomplete, even with zero verified rows. Optional detail retrieval never changes this classification. No history is persisted between runs; a qualifying repeated push can appear in another period.
