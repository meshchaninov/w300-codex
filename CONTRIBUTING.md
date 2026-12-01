# Contributing

Start with [architecture](docs/ARCHITECTURE.md), [status](docs/STATUS.md) and
[development](docs/DEVELOPMENT.md). Host changes can be tested without a phone.
A mocked test is not evidence of hardware safety or acoustic quality.

Keep request sequencing, original-image guards, recorder stop acknowledgements,
DSP restoration and approval routing intact. Do not add automatic mutation
retries after a lost acknowledgement, arbitrary modem/flash commands, silent
approvals or automatic firmware updates.

Changes to phone code must state the exact MAIN/CID baseline, changed addresses,
backup/readback procedure, cancellation behavior and what was actually heard.
Do not upload Sony firmware, loaders, GDFS, recorded speech or personal logs.

PRs: describe the problem, final behavior, validation and remaining limitations.
Use `python scripts/check_public.py` on staged files before publishing.
