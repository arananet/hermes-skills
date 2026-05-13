# hermes-skills

![Python](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white) ![OpenSpec](https://img.shields.io/badge/OpenSpec-enforced-blueviolet) ![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)

> Community skill collection for Hermes Agent, adding OpenAI Realtime API voice capabilities

---

## Quick start

```bash
# 1. Clone and install
git clone https://github.com/arananet/hermes-skills.git
cd hermes-skills
bash setup.sh

# 2. Install a skill into Hermes
hermes skills tap add arananet/hermes-skills
hermes skills install arananet/hermes-skills/realtime-voice-2

# 3. Run tests
pytest
```

---

## Skills

### realtime-voice-2

Add OpenAI's Realtime API to Hermes Agent — live voice conversation, speech translation, and streaming transcription.

```bash
/realtime-voice-2 talk          # voice agent with Hermes personality
/realtime-voice-2 translate es  # live Spanish interpreter
/realtime-voice-2 transcribe    # streaming captions
/realtime-voice-2 stop          # end the session
```

| Feature | Voice agent | Translation | Transcription |
|---|---|---|---|
| Speech in | ✓ | ✓ | ✓ |
| Speech out | ✓ | ✓ | — |
| Hermes personality (SOUL.md) | ✓ | — | — |
| Hermes tool dispatch | ✓ | — | — |
| Saved to session history | ✓ | ✓ | ✓ |
| FTS5-searchable | ✓ | ✓ | ✓ |

See [`realtime-voice-2/README.md`](realtime-voice-2/README.md) for full docs.

---

## Usage

```bash
# Install directly from this repo (single-file, for testing):
hermes skills install https://raw.githubusercontent.com/arananet/hermes-skills/main/realtime-voice-2/SKILL.md

# Install from tap (recommended — pulls references and scripts too):
hermes skills tap add arananet/hermes-skills
hermes skills install arananet/hermes-skills/realtime-voice-2
```

You'll be prompted for `OPENAI_API_KEY` on first load (must have Realtime API access).

---

## Contributing

This project uses **OpenSpec** for spec-driven development — every feature
or bugfix starts with a spec file under `.openspec/specs/`. See
[`docs/OPENSPEC.md`](docs/OPENSPEC.md) for the full workflow, or
[`CONTRIBUTING.md`](CONTRIBUTING.md) for the contributor checklist.

---

## Documentation

| Topic | Where |
|---|---|
| Spec-driven workflow | [`docs/OPENSPEC.md`](docs/OPENSPEC.md) |
| Branch protection setup | [`docs/BRANCH_PROTECTION.md`](docs/BRANCH_PROTECTION.md) |
| Security policy | [`SECURITY.md`](SECURITY.md) |
| Support channels | [`SUPPORT.md`](SUPPORT.md) |
| Release history | [`CHANGELOG.md`](CHANGELOG.md) |

---

## License

[MIT](LICENSE)

---

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/H2H51MPWG)
