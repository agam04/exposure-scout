# CLAUDE.md

@AGENTS.md
@SOUL.md
@PLAN.md

Assignment spec: `docs/Assignment_4_Description.pdf` (13 pages, read it with the `pages` parameter). Course map template: `docs/Capability-to-Code-Map_course_sample.md`.

## How to work

- One phase of `PLAN.md` at a time, starting at C0. Stop after each phase and report what you verified on the deployed service.
- Run `make check` before every commit. Small commits, plain messages.
- Run `python scripts/capmap.py` after touching code with `CAPMAP` markers.
- Never write content in `PROCESS_LOG.md`. Log raw facts in `docs/DEV_NOTES.md`.
- Never print, log or commit secrets.

## Commands (fill in as they land, keep them accurate)

```
install:   pip install -r requirements.txt
run:       uvicorn scout.web.app:app --reload
test:      make check
deploy:    ./deploy/deploy.sh
evals:     python -m evals.harness --suite quality --mode agent --runs 3
attacks:   python -m evals.adversarial.run_attacks
demo:      python scripts/demo_check.py --url $SCOUT_URL
```
