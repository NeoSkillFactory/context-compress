# Compression Strategies Reference

This document defines compression rules per segment type and aggressiveness tier.

## Segment Types

| Type | Description | Examples |
|---|---|---|
| `code` | Fenced code blocks with optional language tag | ```python ... ``` |
| `path` | File paths, URLs, directory references | `/home/user/project/src/main.py` |
| `error` | Error messages, stack traces, warnings | `TypeError: ...`, `FAIL: ...` |
| `instruction` | User directives, requirements, constraints | "Please make sure...", "Don't change..." |
| `discussion` | Narrative, explanations, questions, greetings | "I think we should...", "Hello!" |
| `tool_result` | Output from tool calls (file reads, bash, etc.) | `<tool_result>...</tool_result>` |

## Compression Rules by Tier

### Light

| Segment Type | Strategy |
|---|---|
| `code` | Preserve verbatim |
| `path` | Preserve verbatim |
| `error` | Preserve verbatim |
| `instruction` | Preserve verbatim |
| `discussion` | Remove exact duplicate lines; collapse repeated greetings/acknowledgments into single instance |
| `tool_result` | Remove duplicate tool results (same content); preserve unique results |

### Medium

| Segment Type | Strategy |
|---|---|
| `code` | Preserve verbatim |
| `path` | Preserve verbatim |
| `error` | Preserve verbatim |
| `instruction` | Preserve verbatim |
| `discussion` | Summarize into key points; remove filler ("I see", "OK", "Got it"); collapse multi-turn Q&A into conclusion |
| `tool_result` | Keep first 10 lines + last 5 lines of long results (>20 lines); add `[... N lines omitted ...]` |

### Aggressive

| Segment Type | Strategy |
|---|---|
| `code` | Preserve only code from the latest 3 turns; older code summarized as `[code block: language, N lines, purpose]` |
| `path` | Preserve verbatim |
| `error` | Preserve only the latest error; older errors summarized as `[error: brief description]` |
| `instruction` | Preserve verbatim |
| `discussion` | Reduce to single-sentence summary per multi-turn exchange |
| `tool_result` | Keep only the final line or key output; replace rest with `[tool output: N lines, summary]` |

## Pinned Segments

Pinned segments are **never compressed**, regardless of tier. They are preserved verbatim across all compression passes.

## Idempotency

Segments already marked with `<!-- compressed -->` are skipped on subsequent passes. This sentinel is added to any segment that has been compressed.

## Binary Content

- Under 200 tokens: preserve verbatim
- Over 200 tokens: replace with `[binary content removed, N tokens]`
