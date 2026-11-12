# AI tool use

| Date | Who | Tool | What for | What the human changed |
|---|---|---|---|---|
| 2026-11-11 | Francesca | Claude Code (Opus 5.5) | Planned the Monitor and alerts workstream; Step 0 setup (requirements lines, test conftest, docs templates) | Changed setup to respect Rodrigo's ownership; chose Python 3.13; chose quiet-hours and speed-test data approach |
| 2026-11-11 | Francesca | Claude Code (Sonnet 5.5) | Phase 1: wrote the 115 contract tests and fixtures first, then the 9 Pydantic models, JSON Schema export, CHANGELOG and docs/contracts.md | (fill in after review) |
| 2026-11-10 | Hussain | Claude Code (Opus 5.5) | Data and tools step-by-step setup: API keys and `.env`; RIDB and NPS download scripts; clean campground and campsite tables with sources (#2) | Chose the 4 campgrounds and what to share with the team; checked the field report; decided to fill stay limits by hand from the official pages |
| 2026-11-11 | Hussain | Claude Code (Opus 5.5) | Reviews of #4 and #5 (checked against my data, ran tests); 30 curated trails with OSM routes, USGS elevation and NPS comparison (#7); offline tests and ruff fixes | Picked the 30 trails; chose the cautious difficulty rule (never easier than NPS); decided which trails to flag for review |
| 2026-11-12 | Hussain | Claude Code (Opus 5.5) | Review follow-ups (#8): trail seasons, cliff and storm exposure, overlaps, hazards from NPS text, peak-season dates; MCP tool spec (#17) and its update after review; placeholder tools (#25); switch to Python 3.13 with uv; replies on #4, #9 and #21 | Approved what counts as closed, icy and exposed; chose the tool list, the rest allowance, the hourly-weather proposal and what is real vs sample in the placeholders |
