# W300 Codex

A Sony Ericsson W300i as a Bluetooth voice terminal for Codex on a Mac.
Native handset code connects its microphone and earpiece to SCO; a macOS menu-bar
app bridges audio to realtime voice and routes tool requests to a local Codex
App Server with manual approvals by default and an opt-in, persistent
“Разрешать инструменты автоматически” checkbox for automatic tool approvals.
Data-entry questions and macOS permissions remain manual.

[Main README / screenshots](../README.md) · [Installation](INSTALL.md) ·
[Architecture](ARCHITECTURE.md) · [Phone requirements](PHONE.md)

**Experimental source release.** Duplex Bluetooth voice and repeated calls were
confirmed on an earlier RAM build. Permanent v5 direct menu/ringback were confirmed;
v6 was flashed and read back, with 10 ARM emulation tests passing, but its final
ringback-to-live-call transition has not yet been confirmed on hardware.

The Mac app builds from source. A stock phone cannot yet be installed from this
repository alone: firmware/service loaders, device backups and DSP-derived
bundles are intentionally excluded. An existing compatible phone requires the
owner's verified local bundle. There is no public one-click phone installer.

Tested handset: W300i / R4EA031 / GENERIC_JE / RED49. Apple Silicon Mac; Codex CLI
0.165.0 in the development environment. Experimental realtime API/account access
is required; normal Codex authentication does not guarantee voice access.

```sh
git clone https://github.com/meshchaninov/w300-codex.git
cd w300-codex
python3.11 scripts/setup_macos.py --install
python3.11 scripts/doctor.py
```

The last command is expected to report missing phone bundle/target on a fresh
clone. Follow INSTALL for importing your own artifacts and pairing. Setup never
flashes or starts a microphone. Build paths remain local; this is not a portable,
notarized binary distribution.

Screenshots use the actual AppKit app in labelled offline preview with synthetic
text. No phone photograph or fabricated successful hardware result is presented.
MIT for original source; see NOTICE for exclusions and third-party components.

## Development story

[Detailed engineering article (Russian)](RESEARCH.md): firmware/menu patching,
recorder lifecycle, RAM loading, native Bluetooth events, PCM/DSP routing,
realtime voice, agent tools and the remaining permanent-client validation.
