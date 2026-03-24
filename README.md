# context-compress

![Audit](https://img.shields.io/badge/audit%3A%20PASS-brightgreen) ![License](https://img.shields.io/badge/license-MIT-blue) ![OpenClaw](https://img.shields.io/badge/OpenClaw-skill-orange)

> Automatically compresses and optimizes conversation context to reduce token usage per session and per interaction

## Usage

```
/context-compress [--level light|medium|aggressive] [--pin "search term"] [--dry-run]
```

## Configuration

- `--level` (default: `medium`) — Controls compression aggressiveness
  - `light` — Remove redundancy only (duplicate lines, repeated greetings)
  - `medium` — Summarize discussion, keep all code and errors verbatim
  - `aggressive` — Summarize everything except pinned segments and the latest turn
- `--pin "term"` — Marks segments containing the search term as pinned (never compressed); repeatable
- `--dry-run` — Shows token savings without applying compression
- `--encoding` (default: `cl100k_base`) — tiktoken encoding for token counting

## Examples

```bash
# Default medium compression
/context-compress

# Aggressive compression, pin a critical function
/context-compress --level aggressive --pin "handleAuth" --pin "migration SQL"

# Preview savings without compressing
/context-compress --dry-run

# Light pass — only remove redundancy
/context-compress --level light
```

## Installation

### OpenClaw (recommended)

Copy the skill into your OpenClaw skills directory:

```bash
git clone https://github.com/NeoSkillFactory/context-compress.git
cp -r context-compress ~/.openclaw/skills/context-compress
```

### Standalone

```bash
git clone https://github.com/NeoSkillFactory/context-compress.git
cd context-compress
npm install
```

## License

MIT © NeoSkillFactory
