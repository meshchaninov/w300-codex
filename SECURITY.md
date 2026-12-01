# Security and privacy

The phone microphone is sent to the configured Codex voice service through the
Mac during a call. Responses return over Bluetooth SCO. This is not an offline
assistant. Codex authentication stays in the user's local Codex installation.
No account tokens are stored in this repository.

Agent tasks use the chosen working directory with `workspace-write` and
`on-request` approvals. Additional access requests appear in the Mac UI; the
default is manual approval. The **“Разрешать инструменты автоматически”** checkbox
is off by default and persists locally. Once the user enables it, the bridge
accepts command/file approvals, requested permission grants (including access
outside the workspace), and empty MCP confirmation forms. Pending eligible
requests are also accepted; each automatic decision is logged. Permission grants
remain turn-scoped. Turning the checkbox off affects new requests, not actions
or grants already approved. Questions requiring data, MCP URL flows and unknown
methods are never answered automatically. macOS permissions remain separate. Tool availability depends on the local Codex account/configuration.

Local `build/voice/bluetooth-calls/` reports can contain transcripts, requested
commands, paths and errors. They are ignored by Git. Do not upload full reports
without reviewing them. Diagnostic research scripts can save audio/dumps;
those are not the normal live-call path.

The firmware experiment is specific to one MAIN revision and CID. Retain your
own verified GDFS and flash backups. Do not use another handset's GDFS. Stop
when an original-image or restoration guard fails; never bypass it to connect.

Report vulnerabilities through GitHub private vulnerability reporting if enabled;
otherwise open an issue containing only a minimal non-sensitive description.
Do not include credentials or personal recordings in a public issue.
