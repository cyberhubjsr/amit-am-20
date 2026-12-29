# WiseBuyer Studio Project Index

## Project

WiseBuyer Studio is a local production pipeline for four YouTube product-review channels. It includes a FastAPI dashboard, Python tools for research and media production, browser extensions, channel and affiliate configuration, queued rounds, and archived production outputs.

## Start here

- [AGENT_PLAYBOOK.md](AGENT_PLAYBOOK.md) — channel rules, production stages, quality requirements, and publishing workflow. Read before changing production behavior.
- [AGENT_WORKFLOW_DOC.md](AGENT_WORKFLOW_DOC.md) — workflow and style reference.
- [CHANNEL_NICHES.md](CHANNEL_NICHES.md) — channel boundaries and topic history.
- [TODO.md](TODO.md) — current operational task list and completed session notes.
- [Start_Studio.bat](Start_Studio.bat) — starts the local dashboard at `http://127.0.0.1:8765`.

## Repository map

| Path | Purpose |
| --- | --- |
| `dashboard/` | FastAPI app, static UI, persisted state, affiliate validation, and pipeline orchestration. Entry point: `dashboard/app.py`; state: `dashboard/state.py`; runner: `dashboard/runner.py`. |
| `scripts/` | CLI tools for product research/import, media audit, TTS, rendering, thumbnails, Shorts, quality checks, Drive backup, YouTube publishing, and channel setup. |
| `queue/` | Planned rounds and ready-to-produce channel batches. Treat the product JSON and associated media here as production inputs. |
| `archive/` | Completed batch deliverables and metadata, typically organized by round/channel/topic. |
| `batches/` | Batch-specific working data and generated assets. |
| `assets/`, `audio/`, `output/`, `tmp_refs/` | Current working media, narration/subtitles, rendered deliverables, and temporary render references. Treat as production data. |
| `templates/`, `STYLE_ASSETS/` | Intro stingers, thumbnail backdrops/rotation, script guidance, branding assets, and fonts. |
| `chrome_extension/` | Collects product media and product metadata from Amazon pages. |
| `sitestripe_linker_extension/` | Affiliate link workflow extension and its queue. |
| `studio_linker_extension/` | YouTube Studio link workflow extension and queues. |
| `studio_uploader_extension/` | Browser-assisted YouTube Studio upload workflow. |
| `.github/workflows/` | Automation for rendered round delivery and artifact upload. |
| Root JSON files | Current product/channel/style and affiliate configuration. Avoid exposing credentials or private tokens. |

## Common code paths

- Dashboard API and UI: `dashboard/app.py`, `dashboard/static/index.html`.
- Dashboard paths and state: `dashboard/state.py`.
- Dashboard batch execution: `dashboard/runner.py`.
- Affiliate link checks: `dashboard/affiliate_validator.py`.
- Full production CLI: `scripts/run_batch.py`; inspect its called scripts before changing arguments or output paths.
- Media quality gate: `scripts/quality_gate.py`, invoked before and after rendering in `.github/workflows/render_round.yml`.
- Product media collection: `chrome_extension/manifest.json`, then `popup.js`.
- Link and upload browser flows: each extension's `manifest.json`, then its popup/background/content scripts.

## Operating guidance

- Preserve channel-specific settings and quality rules in `AGENT_PLAYBOOK.md`.
- Treat `queue/`, `batches/`, `archive/`, `assets/`, `audio/`, `output/`, and generated media as production data. Avoid broad cleanup or regeneration.
- Check a script's CLI and callers before changing pipeline arguments, stage order, or output locations.
- Keep OAuth tokens, client secrets, and other credentials out of source changes and logs.
