# WiseBuyer Studio Project Index

Local production system for researching, producing, auditing, and distributing product review videos for four YouTube channels. Start with [AGENT_PLAYBOOK.md](AGENT_PLAYBOOK.md) for production rules and [AGENT_WORKFLOW_DOC.md](AGENT_WORKFLOW_DOC.md) for workflow details.

## System map

| Area | Entry points | Role |
| --- | --- | --- |
| Local dashboard | `Start_Studio.bat`, `dashboard/app.py`, `dashboard/static/index.html` | FastAPI UI and API for channel status and production controls. |
| Dashboard orchestration | `dashboard/runner.py`, `dashboard/state.py`, `dashboard/affiliate_validator.py` | Runs channel stages, persists job state, checks affiliate links, and manages extension handoff. |
| Batch pipeline | `scripts/run_batch.py` | CLI orchestration for TTS, render, thumbnail, Shorts, Drive backup, and YouTube upload. Read its callers before changing stage order or arguments. |
| Media and publishing tools | `scripts/` | Research/import, media audits, TTS, rendering, thumbnail/Shorts generation, quality checks, backup, upload, and channel maintenance. |
| Planned batches | `dashboard/inbox/round10_plan.json`, `queue/`, `batches/` | Round plans and production inputs. Treat as production data. |
| Deliverables | `output/`, `archive/` | Current outputs and completed batch records. Treat as production data. |
| Brand and guidance | `templates/`, `STYLE_ASSETS/`, `STYLE_LIBRARY.json`, `CHANNEL_NICHES.md` | Channel graphics, thumbnail backdrops, style settings, and topic boundaries. |
| Browser workflows | `chrome_extension/`, `sitestripe_linker_extension/`, `studio_linker_extension/`, `studio_uploader_extension/` | Product media capture, affiliate link queue, Studio link queue, and upload assistance. |
| Automation | `.github/workflows/` | Render/quality gate and artifact-based upload workflows. |
| Pinterest export | `scripts/export_pinterest_csv.py` | Reads channel YouTube data and writes per-channel Pinterest Bulk Create CSVs to `output/pinterest/` by default. Requires channel OAuth token files. |

## Production flow

1. Check channel constraints and prior topics in `CHANNEL_NICHES.md`.
2. Prepare product inputs and media; inspect audit grids and source video frames.
3. Write the review script and generate narration/subtitles with `scripts/generate_tts.py`.
4. Render the long video, thumbnail, and three Shorts with `scripts/render_video.py`, `scripts/make_thumbnail.py`, and `scripts/make_shorts.py`.
5. Run the quality gate and review its reports/contact sheets.
6. Back up and publish through the approved workflow; update archive and queue records.

Use `scripts/run_batch.py` or the dashboard for the integrated path. The GitHub render workflow is defined in `.github/workflows/render_round.yml`.

## Channel and data notes

- Channel keys: `wisebuyer`, `desktech`, `homelab`, `gearlab`.
- Channel-specific niches, brand rules, and covered topics: `CHANNEL_NICHES.md` and `AGENT_PLAYBOOK.md`.
- Current planned Round 10 batch definitions: `dashboard/inbox/round10_plan.json`.
- Generated media and state can be large or operationally sensitive; avoid broad cleanup or regeneration.
- Keep OAuth tokens and private affiliate credentials out of documentation, source changes, and logs.

## Useful commands

```powershell
Start_Studio.bat
python scripts/run_batch.py --help
python scripts/export_pinterest_csv.py --help
```

`PROJECT_INDEX.md` describes the repository layout; it does not replace the production rules in `AGENT_PLAYBOOK.md`.
