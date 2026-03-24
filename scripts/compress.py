#!/usr/bin/env python3
"""Context compression engine for reducing conversation token usage.

Reads conversation text from stdin, compresses it according to the specified
aggressiveness level, and outputs compressed text to stdout with statistics
on stderr.
"""

import argparse
import json
import re
import sys
from dataclasses import dataclass
from enum import Enum

try:
    import tiktoken
    HAS_TIKTOKEN = True
except ImportError:
    HAS_TIKTOKEN = False


class SegmentType(Enum):
    CODE = "code"
    PATH = "path"
    ERROR = "error"
    INSTRUCTION = "instruction"
    DISCUSSION = "discussion"
    TOOL_RESULT = "tool_result"


class Level(Enum):
    LIGHT = "light"
    MEDIUM = "medium"
    AGGRESSIVE = "aggressive"


@dataclass
class Segment:
    type: SegmentType
    content: str
    pinned: bool = False
    compressed: bool = False
    language: str = ""
    turn_index: int = 0


COMPRESSED_SENTINEL = "<!-- compressed -->"

FILLER_PHRASES = [
    r"^(ok|okay|got it|i see|sure|thanks|thank you|understood|right|alright|yes|yep|yeah)\s*[.!]?\s*$",
    r"^(let me|i'll|i will)\s+(check|look|see|try|do)\s+that\s*[.!]?\s*$",
    r"^(sounds good|makes sense|perfect|great)\s*[.!]?\s*$",
]
FILLER_RE = re.compile("|".join(FILLER_PHRASES), re.IGNORECASE)

ERROR_PATTERNS = [
    r"^(error|exception|traceback|fatal|fail|panic|warning|warn)\b",
    r"(Error|Exception|Traceback)\s*[:(\[]",
    r"^\s*at\s+\S+\s+\(",  # stack trace lines
    r"^(FAIL|FAILED|ERROR):",
]
ERROR_RE = re.compile("|".join(ERROR_PATTERNS), re.IGNORECASE)

INSTRUCTION_PATTERNS = [
    r"^(please|do not|don't|make sure|ensure|always|never|must|should|important|note:)",
    r"(you (should|must|need to)|remember to|keep in mind)",
]
INSTRUCTION_RE = re.compile("|".join(INSTRUCTION_PATTERNS), re.IGNORECASE)

PATH_RE = re.compile(
    r"(?:^|\s)(?:/[\w./-]+(?:\.\w+)?|[A-Z]:\\[\w.\\-]+|https?://\S+)"
)

MESSAGE_BOUNDARY_RE = re.compile(
    r"^(Human|Assistant|User|System)\s*:", re.MULTILINE
)

BASE64_RE = re.compile(r"[A-Za-z0-9+/=]{100,}")


def count_tokens(text: str, encoding_name: str = "cl100k_base") -> int:
    if HAS_TIKTOKEN:
        try:
            enc = tiktoken.get_encoding(encoding_name)
            return len(enc.encode(text))
        except Exception:
            pass
    return len(text.split())


def parse_segments(text: str) -> list[Segment]:
    """Split input text into typed segments."""
    segments: list[Segment] = []
    turn_index = 0

    lines = text.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]

        # Check for compressed sentinel
        if COMPRESSED_SENTINEL in line:
            # Find the end of this compressed block
            block_lines = [line]
            i += 1
            while i < len(lines) and COMPRESSED_SENTINEL not in lines[i]:
                block_lines.append(lines[i])
                i += 1
            if i < len(lines):
                block_lines.append(lines[i])
                i += 1
            segments.append(Segment(
                type=SegmentType.DISCUSSION,
                content="\n".join(block_lines),
                compressed=True,
                turn_index=turn_index,
            ))
            continue

        # Fenced code block
        if line.strip().startswith("```"):
            lang = line.strip()[3:].strip()
            block_lines = [line]
            i += 1
            while i < len(lines):
                block_lines.append(lines[i])
                if lines[i].strip().startswith("```") and len(block_lines) > 1:
                    i += 1
                    break
                i += 1
            segments.append(Segment(
                type=SegmentType.CODE,
                content="\n".join(block_lines),
                language=lang,
                turn_index=turn_index,
            ))
            continue

        # Tool result blocks
        if "<tool_result>" in line or "<tool_use>" in line:
            block_lines = [line]
            i += 1
            while i < len(lines):
                block_lines.append(lines[i])
                if "</tool_result>" in lines[i] or "</tool_use>" in lines[i]:
                    i += 1
                    break
                i += 1
            segments.append(Segment(
                type=SegmentType.TOOL_RESULT,
                content="\n".join(block_lines),
                turn_index=turn_index,
            ))
            continue

        # Message boundary — increment turn
        if MESSAGE_BOUNDARY_RE.match(line):
            turn_index += 1

        # Classify single/multi-line text segments
        # Collect consecutive non-special lines
        block_lines = [line]
        i += 1
        while i < len(lines):
            next_line = lines[i]
            if (next_line.strip().startswith("```")
                    or "<tool_result>" in next_line
                    or "<tool_use>" in next_line
                    or MESSAGE_BOUNDARY_RE.match(next_line)
                    or COMPRESSED_SENTINEL in next_line):
                break
            block_lines.append(next_line)
            i += 1

        block_text = "\n".join(block_lines)
        if not block_text.strip():
            segments.append(Segment(
                type=SegmentType.DISCUSSION,
                content=block_text,
                turn_index=turn_index,
            ))
            continue

        seg_type = classify_text(block_text)
        segments.append(Segment(
            type=seg_type,
            content=block_text,
            turn_index=turn_index,
        ))

    return segments


def classify_text(text: str) -> SegmentType:
    """Classify a text block into a segment type."""
    stripped = text.strip()
    if not stripped:
        return SegmentType.DISCUSSION

    if ERROR_RE.search(stripped):
        return SegmentType.ERROR

    if INSTRUCTION_RE.search(stripped):
        return SegmentType.INSTRUCTION

    # If the block is predominantly paths
    path_matches = PATH_RE.findall(stripped)
    non_ws_chars = len(stripped.replace(" ", "").replace("\n", ""))
    if path_matches and non_ws_chars > 0:
        path_chars = sum(len(p.strip()) for p in path_matches)
        if path_chars / non_ws_chars > 0.6:
            return SegmentType.PATH

    return SegmentType.DISCUSSION


def apply_pins(segments: list[Segment], pin_terms: list[str]) -> list[str]:
    """Mark segments containing pin terms as pinned. Returns unmatched terms."""
    unmatched = []
    for term in pin_terms:
        found = False
        for seg in segments:
            if term.lower() in seg.content.lower():
                seg.pinned = True
                found = True
        if not found:
            unmatched.append(term)
    return unmatched


def compress_light(segments: list[Segment]) -> list[Segment]:
    """Light compression: remove exact duplicates and redundant filler."""
    seen_contents: set[str] = set()
    result: list[Segment] = []

    for seg in segments:
        if seg.pinned or seg.compressed:
            result.append(seg)
            continue

        if seg.type in (SegmentType.CODE, SegmentType.PATH,
                        SegmentType.ERROR, SegmentType.INSTRUCTION):
            result.append(seg)
            continue

        # For discussion and tool_result, remove duplicates
        content_key = seg.content.strip()
        if content_key and content_key in seen_contents:
            continue
        if content_key:
            seen_contents.add(content_key)

        # Remove filler lines from discussion
        if seg.type == SegmentType.DISCUSSION:
            filtered_lines = []
            for line in seg.content.split("\n"):
                if not FILLER_RE.match(line.strip()):
                    filtered_lines.append(line)
            new_content = "\n".join(filtered_lines)
            if new_content.strip():
                seg.content = new_content
                result.append(seg)
        else:
            result.append(seg)

    return result


def compress_medium(segments: list[Segment]) -> list[Segment]:
    """Medium compression: summarize discussion, truncate long tool results."""
    result: list[Segment] = []

    for seg in segments:
        if seg.pinned or seg.compressed:
            result.append(seg)
            continue

        if seg.type in (SegmentType.CODE, SegmentType.PATH,
                        SegmentType.ERROR, SegmentType.INSTRUCTION):
            result.append(seg)
            continue

        if seg.type == SegmentType.TOOL_RESULT:
            lines = seg.content.split("\n")
            if len(lines) > 20:
                head = lines[:10]
                tail = lines[-5:]
                omitted = len(lines) - 15
                new_content = "\n".join(head) + f"\n[... {omitted} lines omitted ...]\n" + "\n".join(tail)
                seg.content = f"{COMPRESSED_SENTINEL}\n{new_content}\n{COMPRESSED_SENTINEL}"
                seg.compressed = True
            result.append(seg)
            continue

        if seg.type == SegmentType.DISCUSSION:
            # Remove filler
            lines = seg.content.split("\n")
            filtered = [l for l in lines if not FILLER_RE.match(l.strip())]

            # Remove duplicate consecutive lines
            deduped: list[str] = []
            for line in filtered:
                if not deduped or line.strip() != deduped[-1].strip():
                    deduped.append(line)

            # If block is long, summarize by keeping first and last lines
            if len(deduped) > 10:
                key_lines = deduped[:3] + [f"[... {len(deduped) - 6} lines summarized ...]"] + deduped[-3:]
                new_content = "\n".join(key_lines)
                seg.content = f"{COMPRESSED_SENTINEL}\n{new_content}\n{COMPRESSED_SENTINEL}"
                seg.compressed = True
            elif deduped:
                seg.content = "\n".join(deduped)

            if seg.content.strip():
                result.append(seg)
            continue

        result.append(seg)

    return result


def compress_aggressive(segments: list[Segment], max_turn: int) -> list[Segment]:
    """Aggressive compression: summarize everything except pinned + latest turns."""
    result: list[Segment] = []
    recent_turn_threshold = max(0, max_turn - 3)

    for seg in segments:
        if seg.pinned or seg.compressed:
            result.append(seg)
            continue

        is_recent = seg.turn_index >= recent_turn_threshold

        if seg.type == SegmentType.CODE:
            if is_recent:
                result.append(seg)
            else:
                line_count = seg.content.count("\n") + 1
                lang = seg.language or "unknown"
                summary_inner = f"[code block: {lang}, {line_count} lines]"
                if len(summary_inner) < len(seg.content):
                    result.append(Segment(
                        type=SegmentType.CODE,
                        content=f"{COMPRESSED_SENTINEL}\n{summary_inner}\n{COMPRESSED_SENTINEL}",
                        compressed=True,
                        turn_index=seg.turn_index,
                    ))
                else:
                    result.append(seg)
            continue

        if seg.type == SegmentType.ERROR:
            if is_recent:
                result.append(seg)
            else:
                first_line = seg.content.strip().split("\n")[0][:80]
                summary_inner = f"[error: {first_line}]"
                if len(summary_inner) < len(seg.content):
                    result.append(Segment(
                        type=SegmentType.ERROR,
                        content=f"{COMPRESSED_SENTINEL}\n{summary_inner}\n{COMPRESSED_SENTINEL}",
                        compressed=True,
                        turn_index=seg.turn_index,
                    ))
                else:
                    result.append(seg)
            continue

        if seg.type in (SegmentType.PATH, SegmentType.INSTRUCTION):
            result.append(seg)
            continue

        if seg.type == SegmentType.TOOL_RESULT:
            lines = seg.content.split("\n")
            if is_recent and len(lines) <= 20:
                result.append(seg)
            else:
                last_line = lines[-1].strip() if lines else ""
                summary_inner = f"[tool output: {len(lines)} lines, last: {last_line[:60]}]"
                if len(summary_inner) < len(seg.content):
                    result.append(Segment(
                        type=SegmentType.TOOL_RESULT,
                        content=f"{COMPRESSED_SENTINEL}\n{summary_inner}\n{COMPRESSED_SENTINEL}",
                        compressed=True,
                        turn_index=seg.turn_index,
                    ))
                else:
                    result.append(seg)
            continue

        if seg.type == SegmentType.DISCUSSION:
            if is_recent:
                # Still remove filler
                lines = [l for l in seg.content.split("\n") if not FILLER_RE.match(l.strip())]
                seg.content = "\n".join(lines)
                if seg.content.strip():
                    result.append(seg)
            else:
                stripped = seg.content.strip()
                if stripped:
                    # Only compress if summary is shorter than original
                    first_line = stripped.split("\n")[0][:80]
                    summary = f"[discussion: {first_line}...]"
                    if len(summary) < len(stripped):
                        result.append(Segment(
                            type=SegmentType.DISCUSSION,
                            content=f"{COMPRESSED_SENTINEL}\n{summary}\n{COMPRESSED_SENTINEL}",
                            compressed=True,
                            turn_index=seg.turn_index,
                        ))
                    else:
                        # Keep original, it's already short
                        result.append(seg)
            continue

        result.append(seg)

    return result


def handle_binary(segments: list[Segment]) -> list[Segment]:
    """Replace large base64/binary blobs with placeholders."""
    for seg in segments:
        if seg.pinned or seg.compressed:
            continue
        if BASE64_RE.search(seg.content):
            tokens = count_tokens(seg.content)
            if tokens > 200:
                seg.content = f"[binary content removed, {tokens} tokens]"
                seg.compressed = True
    return segments


def compress(text: str, level: Level, pin_terms: list[str],
             encoding: str = "cl100k_base") -> tuple[str, dict]:
    """Main compression pipeline. Returns (compressed_text, stats_dict)."""
    tokens_before = count_tokens(text, encoding)

    if tokens_before < 500:
        stats = {
            "tokens_before": tokens_before,
            "tokens_after": tokens_before,
            "compression_ratio": 1.0,
            "reduction_percent": 0.0,
            "level": level.value,
            "skipped": True,
            "message": "Nothing to compress (under 500 tokens)",
        }
        return text, stats

    # Stage 1-2: Parse and classify
    segments = parse_segments(text)

    # Handle binary content
    segments = handle_binary(segments)

    # Stage 3: Pin
    unmatched_pins = apply_pins(segments, pin_terms)

    # Stage 4: Compress
    max_turn = max((s.turn_index for s in segments), default=0)

    if level == Level.LIGHT:
        segments = compress_light(segments)
    elif level == Level.MEDIUM:
        segments = compress_light(segments)  # light first
        segments = compress_medium(segments)
    elif level == Level.AGGRESSIVE:
        segments = compress_light(segments)
        segments = compress_medium(segments)
        segments = compress_aggressive(segments, max_turn)

    # Stage 5: Reassemble and report
    compressed_text = "\n".join(seg.content for seg in segments)
    tokens_after = count_tokens(compressed_text, encoding)

    ratio = tokens_after / tokens_before if tokens_before > 0 else 1.0
    reduction = (1 - ratio) * 100

    stats = {
        "tokens_before": tokens_before,
        "tokens_after": tokens_after,
        "tokens_saved": tokens_before - tokens_after,
        "compression_ratio": round(ratio, 3),
        "reduction_percent": round(reduction, 1),
        "level": level.value,
        "segments_total": len(segments),
        "segments_compressed": sum(1 for s in segments if s.compressed),
        "segments_pinned": sum(1 for s in segments if s.pinned),
        "skipped": False,
    }

    if unmatched_pins:
        stats["warnings"] = [f"Pin term '{t}' matched no segments" for t in unmatched_pins]

    return compressed_text, stats


def main():
    parser = argparse.ArgumentParser(
        description="Compress conversation context to reduce token usage"
    )
    parser.add_argument(
        "--level", choices=["light", "medium", "aggressive"],
        default="medium", help="Compression aggressiveness (default: medium)"
    )
    parser.add_argument(
        "--pin", action="append", default=[],
        help="Pin segments containing this term (repeatable)"
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Report stats only, don't output compressed text"
    )
    parser.add_argument(
        "--encoding", default="cl100k_base",
        help="tiktoken encoding for token counting (default: cl100k_base)"
    )

    args = parser.parse_args()

    text = sys.stdin.read()
    if not text.strip():
        stats = {"error": "No input provided", "tokens_before": 0, "tokens_after": 0}
        print(json.dumps(stats), file=sys.stderr)
        sys.exit(0)

    level = Level(args.level)
    compressed_text, stats = compress(text, level, args.pin, args.encoding)

    print(json.dumps(stats, indent=2), file=sys.stderr)

    if not args.dry_run:
        print(compressed_text)


if __name__ == "__main__":
    main()
