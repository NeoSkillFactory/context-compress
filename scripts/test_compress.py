#!/usr/bin/env python3
"""Tests for the context compression engine."""

import json
import subprocess
import sys

SCRIPT = "scripts/compress.py"


def run_compress(input_text, args=None):
    """Run compress.py and return (stdout, stderr, returncode)."""
    cmd = [sys.executable, SCRIPT] + (args or [])
    proc = subprocess.run(cmd, input=input_text, capture_output=True, text=True)
    return proc.stdout, proc.stderr, proc.returncode


def parse_stats(stderr):
    """Parse the JSON stats from stderr."""
    return json.loads(stderr)


def test_empty_input():
    stdout, stderr, rc = run_compress("")
    assert rc == 0
    stats = parse_stats(stderr)
    assert stats["tokens_before"] == 0


def test_small_input_skipped():
    stdout, stderr, rc = run_compress("Hello world")
    assert rc == 0
    stats = parse_stats(stderr)
    assert stats["skipped"] is True
    assert "Hello world" in stdout


def test_code_preserved_medium():
    """Code blocks must survive medium compression verbatim."""
    lines = []
    # Generate enough content to exceed 500 tokens
    for i in range(40):
        lines.append(f"Human: Discussion message number {i} with extra words to pad tokens")
        lines.append(f"Assistant: Response {i} with some explanation text here")
    lines.append("```python")
    lines.append("def important_function():")
    lines.append("    return 42")
    lines.append("```")
    text = "\n".join(lines)

    stdout, stderr, rc = run_compress(text, ["--level", "medium"])
    assert rc == 0
    assert "def important_function():" in stdout
    assert "return 42" in stdout


def test_filler_removed():
    """Filler phrases should be removed."""
    lines = []
    for i in range(40):
        lines.append(f"Human: Task {i} needs attention and work done on it")
        lines.append("Ok.")
        lines.append("Got it.")
        lines.append("Sure.")
        lines.append(f"Assistant: Working on task {i} now with some details")
    text = "\n".join(lines)

    stdout, stderr, rc = run_compress(text, ["--level", "light"])
    assert rc == 0
    stats = parse_stats(stderr)
    assert stats["tokens_saved"] > 0
    # Filler should be removed
    assert stdout.count("\nOk.\n") < text.count("\nOk.\n")


def test_pin_preserves_content():
    """Pinned segments should not be compressed."""
    lines = []
    for i in range(40):
        lines.append(f"Human: Message {i} about general topic discussion")
        lines.append(f"Assistant: Reply {i} with explanation text here")
    lines.append("Human: CRITICAL_FUNCTION must not be changed ever")
    text = "\n".join(lines)

    stdout, stderr, rc = run_compress(text, ["--level", "aggressive", "--pin", "CRITICAL_FUNCTION"])
    assert rc == 0
    assert "CRITICAL_FUNCTION" in stdout
    stats = parse_stats(stderr)
    assert stats["segments_pinned"] >= 1


def test_unmatched_pin_warning():
    """Unmatched pin terms should produce a warning."""
    lines = [f"Human: Line {i} of conversation text here" for i in range(60)]
    text = "\n".join(lines)

    stdout, stderr, rc = run_compress(text, ["--pin", "NONEXISTENT_TERM_XYZ"])
    assert rc == 0
    stats = parse_stats(stderr)
    assert "warnings" in stats
    assert any("NONEXISTENT_TERM_XYZ" in w for w in stats["warnings"])


def test_dry_run_no_output():
    """Dry run should produce stats but no compressed output."""
    lines = [f"Human: Conversation line {i} with words" for i in range(60)]
    text = "\n".join(lines)

    stdout, stderr, rc = run_compress(text, ["--dry-run"])
    assert rc == 0
    assert stdout.strip() == ""
    stats = parse_stats(stderr)
    assert stats["tokens_before"] > 0


def test_aggressive_compression_ratio():
    """Aggressive mode should achieve significant compression on long conversations."""
    lines = []
    for i in range(50):
        lines.append(f"Human: I need help with feature {i}. The requirement is to add a new endpoint that handles user data processing and validation.")
        lines.append(f"Assistant: I'll implement feature {i}. Let me create the endpoint with proper validation, error handling, and testing. Here's my approach:")
        lines.append("```python")
        for j in range(5):
            lines.append(f"    # Step {j}")
            lines.append(f"    result = process_step_{j}(data)")
        lines.append("```")
    text = "\n".join(lines)

    stdout, stderr, rc = run_compress(text, ["--level", "aggressive"])
    assert rc == 0
    stats = parse_stats(stderr)
    assert stats["reduction_percent"] > 30


def test_idempotency():
    """Compressing twice should not significantly change the output."""
    lines = []
    for i in range(40):
        lines.append(f"Human: Discussion {i} about the project requirements and design")
        lines.append(f"Assistant: Response {i} with implementation suggestions and code review")
    text = "\n".join(lines)

    stdout1, stderr1, _ = run_compress(text, ["--level", "medium"])
    stdout2, stderr2, _ = run_compress(stdout1, ["--level", "medium"])

    stats1 = parse_stats(stderr1)
    stats2 = parse_stats(stderr2)

    # Second pass should save very few tokens (near-idempotent)
    if not stats2.get("skipped"):
        assert stats2["reduction_percent"] < 5


def test_error_preserved_medium():
    """Error messages should be preserved in medium compression."""
    lines = []
    for i in range(40):
        lines.append(f"Human: Working on task {i} with some discussion text")
        lines.append(f"Assistant: Response {i} about the task at hand")
    lines.append("Error: TypeError: cannot read property 'id' of undefined")
    text = "\n".join(lines)

    stdout, stderr, rc = run_compress(text, ["--level", "medium"])
    assert rc == 0
    assert "TypeError" in stdout


def test_levels():
    """All three levels should work without errors."""
    lines = [f"Human: Message {i} with content" for i in range(60)]
    text = "\n".join(lines)

    for level in ["light", "medium", "aggressive"]:
        stdout, stderr, rc = run_compress(text, ["--level", level])
        assert rc == 0
        stats = parse_stats(stderr)
        assert stats["level"] == level


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    passed = 0
    failed = 0
    for test in tests:
        try:
            test()
            print(f"  PASS: {test.__name__}")
            passed += 1
        except Exception as e:
            print(f"  FAIL: {test.__name__}: {e}")
            failed += 1
    print(f"\n{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
