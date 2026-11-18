# Lumo Desktop — Flatpak (unofficial community packaging)

Unofficial Flatpak packaging for [Lumo](https://proton.me/lumo), Proton's private AI
assistant, built from Proton's published desktop source
([ProtonLumo/lumo-desktop](https://github.com/ProtonLumo/lumo-desktop), GPL-3.0-only).

**Status:** local development — not yet published to Flathub. This is an
unofficial community package, not an official Proton product.

## What this builds

A native Flatpak of the Lumo Desktop app — a Tauri 2 application (Rust core, system
WebKitGTK webview, React frontend). No bundled Chromium, no Electron: the app weighs
a few megabytes and uses the platform webview provided by the GNOME 49 runtime.

The build is **fully offline and reproducible**: all Rust crates and npm dependencies
are vendored and checksummed in generated source lists; no network access occurs during
compilation.

## Security posture

The Flatpak sandbox is intentionally **tighter than upstream's .deb**:

- **No host filesystem access.** The app sees no `~` directory. File access (uploads,
  PDF export) goes through XDG desktop portals, so every file the app touches is
  user-selected, per-file, and auditable by the desktop's portal UI.
- **No `flatpak-spawn`.** The `--talk-name=org.freedesktop.Flatpak` grant is deliberately
  absent: the sandboxed app cannot spawn commands on the host, even though upstream's
  settings UI offers shell/bash tooling. Enabling tools that execute shell commands inside
  the sandbox is possible in principle (via the `filesystem_allowed_roots` /
  `bash_enabled` settings); spawning outside the sandbox is not possible at all.
- **Self-updater disabled.** The upstream auto-update mechanism (a signed manifest served
  from Proton's CDN) is removed at build time via a minimal patch. Updates arrive only
  through Flathub's reviewed pipeline — the update channel is therefore subject to the
  same review process as the app itself. The patch is config-only and documented.
- **Minimal D-Bus surface.** Talk-names granted: `org.freedesktop.Notifications`
  (desktop notifications), `org.kde.StatusNotifierWatcher` (system tray), and
  `org.freedesktop.secrets` (credential storage — the app stores connector API keys in
  the user's keyring, never on disk in plaintext).
- **GPU access restricted to rendering** (`--device=dri`), audio via PulseAudio socket,
  Wayland with X11 fallback.

What is deliberately **not** granted: SSH agent, CUPS/printing, location, host `/etc`
visibility, and any broad bus names. If the upstream app ever requires more, the delta
will be visible as a manifest diff in the update commit — grant changes never ride along
silently.

## Assumptions

- **App ID `me.proton.Lumo`** follows the Flathub namespace of Proton's other Linux
  packages (`me.proton.Mail`, `me.proton.Pass`). Upstream's internal bundle identifier
  (`me.proton.lumo-app`) is deliberately left untouched: the app uses it for keyring
  service names, notification identities, and config paths, and changing it would fork
  user data from native-package installs.
- **Runtime: GNOME 49 SDK.** Chosen because it ships WebKitGTK 4.1 (2.54), which the freedesktop
  runtime does not. The SDK (rather than the Platform) is used deliberately: the sandbox then
  includes standard development tools (git, gcc, make, python3) and honors the
  `FLATPAK_ENABLE_SDK_EXT` mechanism, so Node.js and Rust toolchains can be mounted from the
  official SDK extensions (`org.freedesktop.Sdk.Extension.node24`, `...rust-stable`) when they
  are installed on the host — optional, not required; the app runs fine without them.
  Note: the SDK runtime is larger than the Platform (~2.3 GB vs ~1.1 GB).
  Will track the current GNOME runtime at submission time.
- **Upstream pins.** Builds follow upstream release commits (`ProtonLumo/lumo-desktop`);
  the manifest pins an exact commit SHA. Upstream does not tag releases, so the pin is
  commit-based and the Flathub version mirrors the upstream `package.json` version.

## Building

Requirements: `flatpak` + `flatpak-builder`, GNOME 49 runtime and SDK, the `rust-stable`
and `node24` SDK extensions from Flathub (fetched automatically at build time; they are
build-only dependencies and are NOT required by end users at install time).

```bash
flatpak-builder --user --force-clean build-dir me.proton.Lumo.yml
```

All sources are vendored; no network is needed at build time.

## Licensing

The packaged application is GPL-3.0-only (upstream's license, installed under
`/app/share/licenses/`). This packaging metadata is provided in the same spirit;
see the manifest for source pins and checksums of every vendored dependency.

---

*Community packaging, not affiliated with or endorsed by Proton AG. "Lumo" and
"Proton" are trademarks of Proton AG.*
