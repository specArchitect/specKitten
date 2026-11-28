<div align="center">

# Lumo Desktop — Flatpak Edition

**Proton's private AI assistant, hardened: a sandboxed Flatpak build
of [Lumo Desktop](https://proton.me/lumo).**

![License](https://img.shields.io/badge/license-GPL--3.0--only-blue)
![Runtime](https://img.shields.io/badge/runtime-GNOME%2049%20SDK-4a86cf)
![Stack](https://img.shields.io/badge/stack-Tauri%20v2%20%C2%B7%20Rust%20%C2%B7%20WebKitGTK-e37352)
![No Electron](https://img.shields.io/badge/no%20Electron-no%20bundled%20Chromium-3fb950)

</div>

Unofficial community packaging of Proton's published desktop source
([ProtonLumo/lumo-desktop](https://github.com/ProtonLumo/lumo-desktop), GPL-3.0-only).
Local development; not yet published to Flathub.

---

## Why this package

Lumo Desktop is a good citizen as desktop apps go: a native Tauri 2 application
(Rust core, system WebKitGTK webview, React frontend) with no bundled
Chromium. But as an AI assistant it runs connector tools, holds
credential-backed integrations, and mediates OAuth flows — which makes it exactly
the kind of software that deserves a stronger containment story than a
loosely-sandboxed system package can offer. This Flatpak provides one, in two parts:

**Containment by design.** The sandbox is deliberately tighter than
upstream's `.deb`: the app sees no home directory at all. Every file it touches —
uploads, PDF exports — goes through XDG desktop portals, so each file is
user-selected, per-file, and auditable in the desktop's portal UI. Credentials
live only in the user's keyring (`org.freedesktop.secrets`), never in plaintext
on disk. GPU access is restricted to rendering; the D-Bus surface is three
talk-names and nothing more.

**A single, reviewable update channel.** The upstream self-updater — a signed
manifest served from Proton's CDN — is removed at build time by a minimal,
documented patch. Updates flow exclusively through the Flatpak channel, so a
permission or code change can never ride along silently: every grant change is
visible as a manifest diff. Builds are fully offline and reproducible: all
1,441 crates and 146 npm packages are vendored, pinned, and checksummed in
generated source lists; no network access occurs during compilation.

Both flavors use upstream commit `bd5e2c6`, version `0.5.9`. The default
extended flavor retains native menus, keyboard shortcuts, shared-session
secondary windows and appearance changes documented in [extended/README.md](extended/README.md).
Vanilla retains only the updater configuration and sandbox-compatible
single-instance patches, without the extended series or Cargo feature.

## What this package changes

### Hardening vs the upstream `.deb`

| Area | Upstream `.deb` | This Flatpak |
|---|---|---|
| Confinement | none (regular system package) | Flatpak sandbox, minimal grants |
| Filesystem | full `$HOME` visible | no home access — XDG portals only, per-file, auditable |
| Host command execution | unrestricted | **impossible** — no `org.freedesktop.Flatpak` bus grant; shell tooling stays inside the sandbox |
| Update channel | built-in self-updater | removed at build time; Flatpak channel only |
| D-Bus surface | unrestricted | `Notifications`, `StatusNotifierWatcher`, `secrets` — only |
| GPU / display / audio | full system access | `--device=dri` (render only), Wayland + X11 fallback, PulseAudio socket |

Deliberately **not granted**: SSH agent, CUPS/printing, location, host `/etc`
visibility, any broad bus names, and `flatpak-spawn`. If a future upstream
feature requires more, the delta appears as a manifest diff in the update
commit.

## Installation

Install from a release bundle (runtime and dependencies resolve automatically;
ensure the `flathub` remote is configured):

```bash
flatpak install --user Lumo-<upstream-version>-extended-<project-version>.flatpak
flatpak run --branch=extended me.proton.Lumo
```

## Sandbox & runtime defaults

The complete sandbox contract, from the manifest:

| Element | Value | Rationale |
|---|---|---|
| App ID | `me.proton.Lumo` | matches Proton's Flathub namespace (`me.proton.Mail`, `me.proton.Pass`); upstream's internal bundle identifier `me.proton.lumo-app` is untouched (it anchors keyring, notifications, config paths) |
| Runtime | `org.gnome.Sdk` 49 — **SDK as runtime, deliberate** | ships WebKitGTK 4.1 (2.54.1), which the freedesktop runtime lacks; the sandbox therefore includes standard dev tools and honors `FLATPAK_ENABLE_SDK_EXT` mount points (precedent: GNOME Builder) |
| SDK extensions | `org.freedesktop.Sdk.Extension.rust-stable`, `node24` | build-time only — auto-fetched during build, **not** required at install time |
| IPC / network | `--share=ipc`, `--share=network` | windowed app hosting the Lumo web app |
| Display | `--socket=wayland`, `--socket=fallback-x11` | modern graphics stack with X11 fallback |
| GPU | `--device=dri` | rendering acceleration only |
| Audio | `--socket=pulseaudio` | voice input |
| D-Bus | `--talk-name=org.freedesktop.Notifications`, `--talk-name=org.kde.StatusNotifierWatcher`, `--talk-name=org.freedesktop.secrets` | desktop notifications, system tray, user keyring |
| App origin | `LUMO_URL=https://lumo.proton.me` | single env knob for the hosted web app |
| Dependencies | 1,441 crates + 146 npm packages, vendored & checksummed | offline, reproducible builds |

## Building from source

Prerequisites: `flatpak` + `flatpak-builder`. The GNOME 49 runtime/SDK and the
`rust-stable`/`node24` SDK extensions are fetched automatically per the
manifest.

```bash
flatpak-builder --user --force-clean build-dir me.proton.Lumo.yml
```

Both recipes live on Git `main`; no checkout switch is needed. The default
`me.proton.Lumo.yml` builds extended on Flatpak ref `extended`. To build vanilla
on Flatpak ref `main`, use `me.proton.Lumo.vanilla.yml` instead. Run builds
sequentially because they share `build-dir`. Vanilla does not apply any patch
from `extended/` or enable the `extended` Cargo feature.

Bundle filenames identify upstream version, flavor and the project version in
`VERSION`: `Lumo-<upstream-version>-<flavor>-<project-version>.flatpak`.
Vanilla installation uses the corresponding `vanilla` filename and
`flatpak run --branch=main me.proton.Lumo`. Existing vanilla installations on the
previous channel do not switch automatically: install the new vanilla bundle
and select `--branch=main` when launching. Both flavors share the app identity
and account data; they are not separate account profiles.

All sources are vendored — no network is needed during compilation. The
manifest pins upstream by commit SHA. Both flavors use the same GNOME SDK
runtime and sandbox grants. Optional Node 24 and Rust runtime extensions can
be enabled with `FLATPAK_ENABLE_SDK_EXT`; they are not needed to run Lumo.
The SDK runtime is larger than the Platform runtime because it includes
development tools.

## License & provenance

The packaged application is GPL-3.0-only, inherited from upstream
([ProtonLumo/lumo-desktop](https://github.com/ProtonLumo/lumo-desktop));
this packaging metadata follows the same license. "Lumo" and "Proton" are
trademarks of Proton AG — this is an independent project, not affiliated with or
endorsed by Proton AG.
