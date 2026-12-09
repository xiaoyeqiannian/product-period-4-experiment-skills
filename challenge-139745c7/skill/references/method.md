# Method and applicability

## What this Skill is for

Locating an answer inside a supplied research-file library and returning a
verifiable, reproducible pointer to the exact span. It assumes the files are
already on disk; it does not fetch anything from the network.

## Retrieval pipeline

1. **Inventory** — recursive walk, SHA-256, size, mtime, format detection,
   duplicate groups by exact hash. Candidates and versions are never merged on
   name similarity alone.
2. **Extraction** — stdlib parsing for TXT/MD/CSV/JSON/XML and for DOCX, PPTX and
   XLSX (ZIP+XML). PDF text is extracted only with an installed parser; scans
   and parser-less PDFs are reported as `text_unavailable`.
3. **Section index** — page boundaries for PDF, heading-like line boundaries and
   character offsets for text/Office, so every hit maps back to a location.
4. **Concept retrieval** — query is expanded into exact terms, aliases,
   abbreviations and cross-language variants, then scored across content and
   headings. CJK text is indexed as character bigrams so multi-character terms
   still match.
5. **Hard filters** — year, project, batch, file type, version and permission
   constraints are applied after candidate generation and reported per filter.
   An unevaluable filter stays `unknown`; it is never silently relaxed.
6. **Evidence gate** — path existence, hash match and verbatim excerpt presence
   are checked mechanically. Anything else is `partial` or `unverified`.

## Confidence policy

| Confidence | Requires |
|-|-|
| high | One candidate satisfies all filters; hash + location + verbatim excerpt verified |
| medium | Candidate is plausible but a filter or page label is unverifiable, or several sources conflict |
| low | Only indirect/similar evidence, or extraction was incomplete |

## Applicability

- Use when files are supplied locally and the question is "where is X documented".
- Not for open-web search, literature review, or storage-permission design.
- The deterministic output is a draft and an evidence engine; the agent must
  still answer the actual question and correct the heuristic ranking.

## Reuse and maintenance

- `scripts/rfs.py` is standard-library only and CI-friendly; keep it that way.
- Add format parsers only behind an import guard so missing libraries degrade to
  `text_unavailable` instead of crashing.
- Keep `references/output-schema.md` aligned with real case contracts before
  claiming a field is required.
