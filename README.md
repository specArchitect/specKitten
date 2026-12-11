<div align="center">

<img src="branding/speckitten.svg" alt="specKitten logo" width="128" height="128">

# specKitten

(unofficial Lumo Desktop — Extended Edition)

**[Proton Lumo](https://proton.me/lumo), at home on your Linux desktop.**

[![Tests and build](https://github.com/specArchitect/specKitten/actions/workflows/release-validated.yml/badge.svg?branch=v0.13.0%2Bupstream.0.5.12&event=push)](https://github.com/specArchitect/specKitten/actions/workflows/release-validated.yml)
[![Release](branding/release.svg)](https://github.com/specArchitect/specKitten/releases/latest)
[![Code license](https://img.shields.io/badge/code_license-GPL--3.0--only-blue)](LICENSE)
![Platform](https://img.shields.io/badge/platform-Linux-yellow)

</div>

---

## Why this edition

Lumo with a desktop toolbox, not free rein over your computer. Built-in
development tools stay inside a Flatpak sandbox; Extended adds extra windows,
shortcuts and a cleaner look.

More features to come.

## Features

Both flavors include a tray icon, desktop notifications and Quick Ask.
They also share these additions:

| Shared feature | What you get |
|---|---|
| **Keyring security fix (0.12.0)** | Patches upstream Lumo so processes inside the Flatpak can no longer read other entries in your system keyring. Connector credentials use encrypted app storage and the Secret portal. [See how credentials are stored](#how-connector-credentials-are-stored-on-linux). |
| **Security hardening** | Sandbox isolation without broad home-folder access or host-command spawning. Share files through desktop pickers; the upstream self-updater is disabled. |
| **A desktop toolbox, included** | Git, GCC, Make and Python 3 available out of the box inside the sandbox, with optional SDK extensions for Node 24 and Rust. |

Choose **Extended** (the default) for the extras below, or **Vanilla** for
Proton's original interface with the same Flatpak sandbox.

| Extended feature | What you get |
|---|---|
| **More windows** | Open another Lumo window with `Ctrl+N`. All windows share your signed-in account. |
| **Menus that stay in reach** | Always-visible File, View, Window and Help menus, with reload, zoom, fullscreen and minimize controls. |
| **Keyboard-friendly navigation** | Panels: `Alt+B` / `Alt+F`. New chat: `Alt+N`. Incognito: `Alt+G`. Model chooser: `Alt+M`. Work stream: `Alt+R`. Web settings: `Ctrl+Shift+,`. |
| **Steer the conversation** | `Ctrl+Enter` sends your message—or stops the current reply, then sends your follow-up. |
| **A cleaner canvas** | Square corners, slim scrollbars and the repeated “Lumo can make mistakes” reminder hidden. |
| **Quick Ask, front and center** | A prompt near the center of your screen. Tiling window managers may need a floating rule. |

## Installation

Set up [Flatpak and Flathub](https://flathub.org/setup), download a bundle from
the [latest release](https://github.com/specArchitect/specKitten/releases/latest),
then open a terminal in the bundle's folder:

```bash
flatpak install --user ./specKitten-0.5.12-extended-0.13.0.flatpak
flatpak run --branch=extended io.github.specarchitect.speckitten
```

For Vanilla, install `specKitten-0.5.12-vanilla-0.13.0.flatpak` instead and
launch with `flatpak run --branch=main io.github.specarchitect.speckitten`.
Both flavors share app data, not separate profiles.

The launcher is named **specKitten**. Its configuration and data use
`io.github.specarchitect.speckitten` subdirectories inside its Flatpak profile.
It starts with a fresh local profile; previous settings and sessions are not
imported or deleted. Existing installations and their data are left untouched.

## Building from source

For a release's corresponding source, use its matching Git tag. It contains
the manifests, dependency source lists and patches; the manifests pin the
upstream Lumo Desktop source commit. The build downloads those sources and
applies the patches. GitHub's source archive contains this packaging repository,
not a copy of the complete upstream application tree.

Install `flatpak` and `flatpak-builder` using your distribution's package manager,
and enable Flathub as above. From this repository's folder, build and install
Extended:

```bash
flatpak-builder --user --install-deps-from=flathub --force-clean --install \
  build-dir io.github.specarchitect.speckitten.yml
flatpak run --branch=extended io.github.specarchitect.speckitten
```

For Vanilla, replace the recipe with `io.github.specarchitect.speckitten.vanilla.yml` and launch with
`--branch=main`. Both recipes live on Git `main`; build them one at a time because
they share `build-dir`.

The first build downloads the SDK, Rust/Node build tools and pinned sources.
Compilation runs offline; you do not need to set up Rust or Node on your system.

Release labels and tags come from `VERSION` and the pinned upstream version in
the package metainfo. After changing either, regenerate the README badge with
`python3 scripts/release-metadata.py --write`; release checks reject a stale badge.

## Sandbox & development tools

Both flavors use the same defaults:

| Area | What to expect |
|---|---|
| Your files | No blanket access to your home folder. Share files through the desktop file picker. |
| Your system | Shell commands and development tools run inside the sandbox, without permission to launch commands on the host. |
| Desktop integration | Internet, notifications and tray; Wayland with X11 fallback, graphics acceleration and audio for voice input. |
| Saved credentials | Connector credentials are encrypted in specKitten's own storage, using a key your desktop keyring provides through the Secret portal. specKitten cannot read your other keyring entries. Shell and MCP connectors run inside the sandbox and can read specKitten's saved credentials. |

### How connector credentials are stored on Linux

```mermaid
---
title: How connector credentials are stored on Linux
config:
  theme: base
  themeVariables:
    fontFamily: "Inter, Helvetica, Arial, sans-serif"
    fontSize: "15px"
    background: "#FFFFFF"
    primaryColor: "#FFFFFF"
    primaryTextColor: "#0F172A"
    primaryBorderColor: "#CBD5E1"
    lineColor: "#64748B"
    clusterBkg: "#F8FAFC"
    clusterBorder: "#E2E8F0"
    titleColor: "#334155"
    edgeLabelBackground: "#FFFFFF"
  flowchart:
    curve: basis
    nodeSpacing: 40
    rankSpacing: 60
    padding: 14
    wrappingWidth: 320
    htmlLabels: true
---
flowchart TB
    accTitle: Connector credential storage on Linux
    accDescr: Upstream Lumo stores connector credentials in the system keyring. In both specKitten Flatpaks, oo7 gets an app-specific secret from the Secret portal and uses it to unlock encrypted local storage.

    subgraph UP["<b>UPSTREAM</b> · Proton Lumo Desktop"]
        direction LR
        L("<b>Lumo Desktop</b><br/><span style='color:#64748B'>upstream app</span>")
        K("<b>keyring · dbus-secret-service</b><br/><span style='color:#64748B'>password libraries</span>")
        SK1("<b>System keyring</b><br/><span style='color:#64748B'>GNOME Keyring · KWallet</span>")
        N1("Connector credentials go straight<br/>into the system keyring.")
        L --> K --> SK1
        SK1 ~~~ N1
    end

    subgraph FK["<b>FORK</b> · specKitten · Vanilla and Extended"]
        direction LR
        S("<b>specKitten</b><br/><span style='color:#64748B'>Vanilla and Extended</span>")
        O("<b>oo7</b><br/><span style='color:#64748B'>password library</span>")
        P("<b>Secret portal</b><br/><span style='color:#64748B'>desktop service</span>")
        SK2("<b>System keyring</b><br/><span style='color:#64748B'>GNOME Keyring · KWallet</span>")
        E("<b>Encrypted keyring</b><br/><span style='color:#047857'>in specKitten's own data</span>")
        N2("Neither Flatpak flavor can read<br/>other system keyring entries.")
        S --> O
        SK2 -->|"Keeps and provides<br/>specKitten's secret"| P
        P -->|"Returns only the<br/>app-specific secret"| O
        O -->|"Unlocks local storage and<br/>saves connector credentials"| E
        E ~~~ N2
    end

    UP ~~~ FK

    classDef warn fill:#FFFBEB,stroke:#F59E0B,stroke-width:1.5px,color:#0F172A
    classDef noteWarn fill:#FFFBEB,stroke:#FDE68A,color:#92400E
    classDef secure fill:#ECFDF5,stroke:#10B981,stroke-width:1.5px,color:#065F46
    classDef portal fill:#FFFFFF,stroke:#6EE7B7,color:#0F172A
    classDef noteOk fill:#ECFDF5,stroke:#A7F3D0,color:#065F46

    class SK1 warn
    class N1 noteWarn
    class P portal
    class E secure
    class N2 noteOk

    linkStyle 0,1,3 stroke:#64748B,stroke-width:2px
    linkStyle 4,5,6 stroke:#059669,stroke-width:2.5px,color:#047857
```

Secure storage always requires the Secret portal. If it is unavailable or fails,
specKitten reports an error instead of switching to direct system-keyring access.

### Development tools

**Why include the SDK?** A desktop assistant should have a basic toolbox at hand.
We deliberately use the **GNOME 51 SDK as the app's runtime**, so Git, GCC, Make
and Python 3 are available during use—not just while building. WebKit and the
development tools make this a larger runtime than a typical Flatpak app.

**Add more tools:** install compatible SDK extensions for Node 24 or Rust.
Installed extensions are enabled automatically with the default
`FLATPAK_ENABLE_SDK_EXT=*`; connector command lookup and child processes include
their executable paths. Node 24 supplies Node.js, npm and npx. These extensions
are optional and are not installed by specKitten.

To select particular installed extensions, override `FLATPAK_ENABLE_SDK_EXT`
with a comma-separated list such as `node24,rust-stable`; an empty value disables
automatic SDK paths. Restart specKitten after installing an extension or changing
the selection.

**Chrome DevTools:** install the compatible Node 24 SDK extension, then start
your external Chrome with remote debugging on `127.0.0.1:9222` and a dedicated
non-default profile. In the standard Chrome DevTools connector, select external
Chrome in debug mode and click **Connect**. The app connects over the network;
it does not launch a host browser or require a custom MCP entry. Keep the
debugging endpoint private and do not use your personal browser profile.
The pinned MCP helper is obtained through npx and needs network access on its
first uncached run.

The app does not update itself; install a newer Flatpak bundle to update.

For the exact permissions, see the [Extended](io.github.specarchitect.speckitten.yml) and
[Vanilla](io.github.specarchitect.speckitten.vanilla.yml) recipes.

## License

specKitten's original code and modifications are licensed under
[GPL-3.0-only](LICENSE), except where otherwise stated.

Copyright (c) 2026 [alter.daemon](https://github.com/alterdaemon) ([specArchitect](https://github.com/specArchitect))

The original specKitten logo, application icons and social-preview artwork are
all rights reserved and are not covered by the code license. For use of the
specKitten name and artwork, see [Branding and artwork](BRANDING.md).

## Third-party notices

Based on [Proton's Lumo Desktop](https://github.com/ProtonLumo/lumo-desktop),
licensed GPL-3.0-only.

- [oo7](https://github.com/linux-credentials/oo7) — encrypted credential storage, MIT-licensed.
- [GNOME SDK](https://flathub.org/apps/org.gnome.Sdk) — shared runtime and development tools ([SDK contents](https://docs.flatpak.org/en/latest/available-runtimes.html#check-software-available-in-runtimes)).

specKitten is an independent project, not affiliated with, endorsed by,
sponsored by, or officially connected to Proton AG or the maintainers of
Lumo Desktop.

This list highlights the main additions, not every dependency. All third-party
software, including Lumo Desktop, retains its own licenses and copyright
notices. Product names, logos and trademarks belong to their respective owners.
This project's license applies to its original code and does not replace or
override third-party terms.
