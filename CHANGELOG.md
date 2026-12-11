# Changelog

## [0.13.0] - 2026-12-11

### Added

- **Both flavors:** Include Proton Lumo Desktop 0.5.12, with Proton Mail attachment reading and sender-address selection, additional Chromium-based browser choices, and Linux undo/redo and file drop/paste fixes.

### Changed

- Move both flavors to the supported GNOME 51 SDK runtime, retaining the built-in desktop development tools and optional Node 24 and Rust extensions.
- Connect the standard Chrome DevTools connector to external Chrome in debug mode on the local port 9222 by default, without a custom MCP entry.
- The icons and artwork have been updated.

### Fixed

- Prevent blank-window startup hangs when system font caches contain WOFF/WOFF2 entries without family names.
- Correctly report unavailable secure storage when the Secret portal is absent, without prompting to unlock the keyring.
- Automatically discover installed SDK extension commands, including Node's npm and npx, and pass their paths to connector processes without manual PATH setup.

### Security

- Update oo7 to 0.7.3 and explicitly require portal-backed encrypted credential storage. A missing or failing Secret portal reports secure storage unavailable instead of attempting host-keyring fallback.

## [0.12.0] - 2026-12-08

### Security

- **Both flavors:** specKitten no longer has access to your system keyring. Connector credentials are encrypted in specKitten's own storage, using a key your desktop keyring provides through the Secret portal, so the sandbox cannot read other keyring entries.

### Changed

- **Breaking:** Connector credentials saved by earlier versions are not imported; enter them again once. The old entries stay in your system keyring until you remove them; search for `io.github.specarchitect.speckitten` in Passwords and Keys or KWalletManager.
- Saving connector credentials requires the Secret portal, available with
  GNOME Keyring on GNOME or KWallet on KDE Plasma. On tiling window
  managers, `oo7-portal` can provide it. Without the portal, connectors
  that need credentials report that secure storage is unavailable.

## [0.11.1] - 2026-12-03

### Changed

- Build and test both Flatpak flavors on GitHub before publishing their packages and SHA-256 files. (`20b27d4`)
- Show live release test and build status in the README instead of static passing labels. (`20b27d4`)

## [0.11.0] - 2026-12-03

### Changed

- **Breaking package identity:** Both flavors use `io.github.specarchitect.speckitten` for packaging, configuration, application data and keychain storage. Install the new package separately; previous settings and sessions are not imported or deleted.
- Use the exact name **specKitten** in the launcher, app metadata, windows, sign-in page, settings, tray and About dialogs. New bundles use the `specKitten-` filename prefix.
- Build Extended with `io.github.specarchitect.speckitten.yml` or Vanilla with `io.github.specarchitect.speckitten.vanilla.yml`; desktop metadata, icons and single-instance coordination use the new package namespace.
- **Both flavors:** Use the Curious Bubble logo for desktop and window icons, theme-aware tray icons and the bundled sign-in, Settings and Quick Ask images.
- Reissue the Vanilla and Extended 0.11.0 bundles with the new artwork under the same filenames. The replacement bundles have new SHA-256 checksums.
- Document separate artwork permissions in `BRANDING.md`: original logos and icons are all rights reserved; code remains GPL-3.0-only.

## [0.10.0] - 2026-12-02

### Added

- **Both flavors:** Include upstream's native PDF export on Linux.

### Changed

- Update both flavors from Proton Lumo Desktop 0.5.9 to 0.5.11, with refreshed offline dependency sources.
- Adapt the shared and extended patches to the updated desktop code while preserving sandbox permissions, single-instance routing, and extended features.

## [0.9.0] - 2026-11-29

### Added

- **Extended:** Coalesce overlapping connector refreshes in hosted views and Desktop Settings, preserving later changes, recovery and signed-out gating without publishing stale snapshots.
- **Extended:** Avoid repeatedly cloning MCP tool catalogs while building manifests with saved approvals, retaining metadata-change approval expiry and live authorization checks.

### Fixed

- **Extended:** Keep pending Ctrl+Enter steering tied to its original conversation, account, composer and draft. Cancel changed or expired attempts without sending the current draft.
- **Extended:** Inspect only changed disclaimer text and newly inserted content during interface updates, avoiding repeated scans of unchanged text while preserving disclaimer hiding.
- **Extended:** Reuse one origin-scoped secondary-window permission grant instead of accumulating grants as windows open and close.

## [0.8.0] - 2026-11-28

### Changed

- **Breaking build workflow:** Both flavors build from Git `main`, with extended as the default. Use `me.proton.Lumo.vanilla.yml` for vanilla instead of switching branches. Flatpak refs are `extended` and `main`; app identity and existing data are unchanged. (`139a8a7`, `ae5d23b`)
- **Vanilla channel change:** Existing vanilla installations on the previous channel do not switch automatically. Install the new vanilla bundle and launch with `flatpak run --branch=main me.proton.Lumo`; the previous channel has no compatibility alias. (`ae5d23b`)
- Rebuilt bundles retain project version `0.8.0` and the same flavor filenames, with updated SHA-256 checksums. (`ae5d23b`)
- Release bundle names now include upstream version, flavor and project version: `Lumo-<upstream-version>-<flavor>-<project-version>.flatpak`. (`139a8a7`)
- Preserve the existing extended menus, secondary windows, shortcuts, composer controls, appearance and guest opt-in. Vanilla still excludes the entire extended patch series. (`139a8a7`)

## [0.7.3] - 2026-11-28

### Fixed

- **Extended:** Prepare secondary-window permissions and live registration before the hosted interface loads, and clean up failed creation attempts. (`fd80d79`)
- **Extended:** Destroy secondary windows when closed through the window manager or Window > Close, instead of leaving hidden webviews running. Primary-window close still hides Lumo to the tray. (`fd80d79`)
- **Extended:** Keep the disclaimer hidden when the interface updates an existing text node, without hiding surrounding chat content. (`fd80d79`)

## [0.7.2] - 2026-11-28

### Fixed

- Use the Flatpak application's permitted D-Bus namespace for single-instance coordination in both flavors, preserving second-launch and `proton-lumo://` argument forwarding without broadening sandbox permissions or changing the upstream application identity. (`3c52b08`, `e4bd78b`)

## [0.7.1] - 2026-11-23

### Fixed

- **Extended:** Keep the File, View, Window and Help menubar visible from startup in both primary and secondary windows. Bare Alt no longer detaches the menu, avoiding the recurring hide/show focus problem. (`0626e50`)

### Changed

- Refresh the vanilla package overview, installation and sandbox documentation, and correct the extended patch inventory to nine patches. (`66bd5d3`, `23d5600`)

## [0.7.0] - 2026-11-22

### Added

- **Extended:** Add `Alt+R` to expand or collapse the current response's outer work-stream disclosure without toggling its nested Reasoning section. (`bbfbfc2`)
- **Extended:** Add `Alt+M` to open or close the model chooser. (`bbfbfc2`)

### Fixed

- **Extended:** Prevent focus changes during an Alt shortcut from making its key release toggle the menubar unexpectedly. (`bbfbfc2`)

## [0.6.0] - 2026-11-21

### Added

- **Extended:** Use `Ctrl+Enter` with composed text to stop a running response, wait for the send control to return, and submit the text as the next turn. While idle, the same shortcut submits normally. (`5d90569`)

### Fixed

- **Extended:** Correct composer and send/stop detection for the textarea-based interface, replacing the ineffective earlier stop heuristic. Avoid duplicate steering actions and leave text unsent if the stop-to-send transition times out. (`5d90569`)

## [0.5.0] - 2026-11-21

### Added

- **Extended:** Add Window > New Window and `Ctrl+N` for secondary Lumo windows sharing the application's web session and desktop bridges. (`6ceaa76`)
- **Extended:** Deliver the extended navigation, composer, appearance and menu shortcuts in secondary windows as well as the primary window. (`1f50c49`)

### Fixed

- **Extended:** Route reload, zoom, fullscreen, minimize and close menu actions to the focused window rather than always targeting the primary window. (`1f50c49`)

### Limitations

- Secondary windows hide on close rather than being destroyed. Settings, tray actions and sign-in/deep-link routing remain primary-window-oriented. (`6ceaa76`, `1f50c49`)

## [0.4.1] - 2026-11-20

### Fixed

- **Extended:** Make `Alt+B` and `Alt+F` use the interface's own pane controls where available, preserving normal hide/restore behavior and avoiding left/right pane collisions. (`ae8dc85`, `3cf91ef`)
- **Extended:** Remove unwanted horizontal composer overflow while preserving scrolling in code blocks elsewhere. (`ae8dc85`)
- **Extended:** Improve Quick-Ask overlay behavior on Linux with a utility-window hint and squared search-window controls. (`50bf8ff`)

### Changed

- **Extended:** Hide the repeated chat disclaimer without hiding surrounding conversation content. (`ae8dc85`)

### Limitations

- Quick-Ask floating/always-on-top behavior on awesomeWM still requires a user-managed window rule; the utility-window hint alone is insufficient. (`50bf8ff`, `cbd85f7`)

## [0.4.0] - 2026-11-19

### Added

- **Extended:** Allow explicit guest navigation with `LUMO_QA_GUEST=1` at the configured Lumo origin. Vanilla and launches without that opt-in retain their existing navigation behavior. (`f477d96`)

### Fixed

- **Extended:** Restore `Alt+B`, `Alt+F`, `Alt+N` and `Alt+G` for pane and chat actions, including while the composer has focus. Recognize the shifted comma key for `Ctrl+Shift+,` web settings. (`f477d96`)
- **Extended:** Apply squared-corner and scrollbar styling to the Settings and Quick-Ask views using constructed stylesheets without relaxing the content security policy. (`f477d96`)
- **Extended:** Distinguish bare Alt taps from shortcut chord releases so normal shortcuts do not also toggle the menubar. (`f477d96`)

## [0.3.0] - 2026-11-18

### Added

- Use the GNOME 49 SDK as the runtime in both flavors, making runtime-provided Git and standard development tools available inside the sandbox. (`f15bcfe`, `c5f0404`)

### Changed

- Replace the Node 22 build extension and paths with Node 24. Node and Rust SDK extensions remain optional for application use rather than required installation dependencies. (`f15bcfe`, `c5f0404`)
- Accept the larger SDK runtime in place of the smaller Platform runtime to provide the in-sandbox tools. (`f15bcfe`, `c5f0404`)

## [0.2.0] - 2026-11-18

### Added

- Introduce a separately built **Extended** flavor with an ordered, Cargo-feature-gated patch series; vanilla excludes the extended feature code. (`8d93737`, `4d90719`)
- **Extended:** Add the native File, View, Window and Help menu with reload, zoom, fullscreen and window controls. At this milestone the menu is hidden by default and revealed with Alt; version `0.7.1` replaces that behavior with an always-visible menu. (`8d93737`)
- **Extended:** Add squared interface corners, compact transparent scrollbars, and initial navigation shortcuts for the sidebar, chats, incognito mode, web settings and fullscreen. (`8d93737`, `579be9d`, `e5042d9`)

### Fixed

- Supply the tray indicator dependency and explicitly select the production Lumo origin in the build. Keep updater configuration present while clearing its configured feed endpoints. (`2869d6c`)
- **Extended:** Reapply interface styling after navigation, include pseudo-elements, and stop forcing horizontal scrollbars on empty composers. (`29f74e2`, `e5042d9`)
- **Extended:** Declare the correct Flatpak branch and restore application metadata to the upstream `0.5.9` version instead of the temporary extended-specific suffix. (`1650219`)

## [0.1.0] - 2026-11-17

### Added

- Add the initial Flatpak recipe for Proton Lumo Desktop `0.5.9`, pinned to its upstream source commit with checksummed Cargo and npm dependency sources for offline compilation. (`2a97d86`)
- Include desktop and application metadata, icons, the `proton-lumo://` handler registration, and an initial patch removing the configured upstream update feed. (`2a97d86`)

### Security

- Define a sandbox without broad home-filesystem or host-command-spawning grants, retaining narrowly named desktop services and portal-oriented file access. (`2a97d86`)
