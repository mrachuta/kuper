# Data Model: Local YAML Configuration

## Private Configuration

One UTF-8 YAML mapping, read once per invocation from the default or explicitly selected path. The file is not written by KUPer.

| Field | Cardinality | Validation and use |
| --- | --- | --- |
| `token` | Required | Nonblank string. A credential used unchanged by the existing read transport; never a report field. |
| `excludes` | Optional | List of strings; absent or empty means no additional exclusions. Each entry is interpreted as an exclusion path. |
| `author_emails` | Optional | Existing list-of-strings validation and authorship behavior remain unchanged. |

## Exclusion Path

A case-sensitive GitLab project or namespace path. Strip surrounding whitespace and outer slashes, then discard empty results. Repeated entries do not change the affected scope; keep first-seen ordering if deduplicating the effective list. A normalized entry applies to the identical project path or to a descendant with `/` immediately after the prefix. It is not a pattern, URL, or local filesystem path. The effective entries feed both collection and report scope; intentional exclusions are not coverage gaps.

## Example Configuration

The tracked `config.example.yaml` is a template for the private file and uses placeholder-only values. It remains eligible for source control. The default private filename is not tracked.

## Run States

1. Select the config path, without fallback from an explicit override.
2. Read, decode, parse and validate. Any failure ends the run unsuccessfully before transport setup or report creation. Diagnostics use safe categories, never source excerpts.
3. Apply effective exclusions and start the existing authenticated read-only flow. Only validated settings reach collection; only the existing safe scope, not the credential, reaches reporting. Existing coverage and output states remain authoritative.
