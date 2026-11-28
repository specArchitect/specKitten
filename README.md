<div align="center">

# Lumo Desktop — Flatpak Edition

**[Proton Lumo](https://proton.me/lumo), at home on your Linux desktop.**

![License](https://img.shields.io/badge/license-GPL--3.0--only-blue)
![No Electron](https://img.shields.io/badge/no%20Electron-no%20bundled%20Chromium-3fb950)

</div>

An unofficial, source-built Flatpak of
[Lumo Desktop](https://github.com/ProtonLumo/lumo-desktop).
Not yet available on Flathub.

---

## Why this package

More room for your chats, fewer trips to the mouse, and a sandbox that keeps
your home folder private unless you choose to share files. No bundled Chromium,
no separate self-updater—just Lumo with a few desktop comforts.

## Features

Both flavors include a tray icon, desktop notifications and Quick Ask.
Choose **Extended** (the default) for the extras below, or **Vanilla** for
Proton's original interface with the same Flatpak sandbox.

| Extended feature | What you get |
|---|---|
| More windows | Open another Lumo window with `Ctrl+N`. All windows share your signed-in account. |
| Menus that stay in reach | Always-visible File, View, Window and Help menus, with reload, zoom, fullscreen and minimize controls. |
| Keyboard-friendly navigation | Panels: `Alt+B` / `Alt+F`. New chat: `Alt+N`. Incognito: `Alt+G`. Model chooser: `Alt+M`. Work stream: `Alt+R`. Web settings: `Ctrl+Shift+,`. |
| Steer the conversation | `Ctrl+Enter` sends your message—or stops the current reply, then sends your follow-up. |
| A cleaner canvas | Square corners, slim scrollbars and the repeated “Lumo can make mistakes” reminder hidden. |
| Quick Ask, front and center | A prompt near the center of your screen. Tiling window managers may need a floating rule. |

## Installation

Set up [Flatpak and Flathub](https://flathub.org/setup) first. Already have a
bundle? Open a terminal in its folder and install it (current version shown):

```bash
flatpak install --user ./Lumo-0.5.9-extended-0.8.0.flatpak
flatpak run --branch=extended me.proton.Lumo
```

For Vanilla, install `Lumo-0.5.9-vanilla-0.8.0.flatpak` instead and launch with
`flatpak run --branch=main me.proton.Lumo`. Older Vanilla installations do not
switch channels automatically. Both flavors share app data, not separate profiles.

## Building from source

Install `flatpak` and `flatpak-builder` using your distribution's package manager,
and enable Flathub as above. From this repository's folder, build and install
Extended:

```bash
flatpak-builder --user --install-deps-from=flathub --force-clean --install \
  build-dir me.proton.Lumo.yml
flatpak run --branch=extended me.proton.Lumo
```

For Vanilla, replace the recipe with `me.proton.Lumo.vanilla.yml` and launch with
`--branch=main`. Both recipes live on Git `main`; build them one at a time because
they share `build-dir`.

The first build downloads the SDK, Rust/Node build tools and pinned sources.
Compilation runs offline; you do not need to set up Rust or Node on your system.

## Sandbox & runtime

Both flavors use the same defaults:

| Area | What to expect |
|---|---|
| Your files | No blanket access to your home folder. Share files through the desktop file picker. |
| Desktop integration | Internet access for Lumo, notifications, tray and system keyring access, plus graphics and audio for voice input. |
| Display | Wayland, with X11 fallback. |
| Runtime | GNOME 49 SDK, which supplies WebKit and includes development tools. It is larger than a typical app runtime; extra Rust/Node extensions are not needed to run Lumo. |
| Updates | The upstream self-updater is disabled. Install a newer Flatpak bundle to update. |

For the exact permissions, see the [Extended](me.proton.Lumo.yml) and
[Vanilla](me.proton.Lumo.vanilla.yml) recipes.

## License & provenance

Based on [Proton's Lumo Desktop](https://github.com/ProtonLumo/lumo-desktop),
licensed GPL-3.0-only. “Lumo” and “Proton” are trademarks of Proton AG.
This independent project is not affiliated with or endorsed by Proton AG.
