# Extended flavor patches

Patches for `ProtonLumo/lumo-desktop` (GPL-3.0), targeting the upstream
commit pinned in `io.github.specarchitect.speckitten.yml`. Apply in numeric order with
`patch -p1`. Extended functionality is gated by the `extended` Cargo
feature. Both recipes live on Git `main`: `io.github.specarchitect.speckitten.yml` selects this
series and feature by default, while `io.github.specarchitect.speckitten.vanilla.yml` skips both.
Their Flatpak refs are `extended` and `main`, respectively.

| Patch | Content |
|---|---|
| `0001-cargo-feature-extended.patch` | Cargo feature gate and dynamic runtime capabilities |
| `0002-ext-module.patch` | Extended Rust module declarations |
| `0003-ext-menu.patch` | Native menus, focused-window actions, close routing and the Alt-key bridge |
| `0004-ext-bridges.patch` | Navigation and appearance bridges, plus composer controls |
| `0005-build-entries.patch` | Webview bridge build entries |
| `0006-ext-permissions.patch` | Extended command permissions and capabilities |
| `0007-rust-integration.patch` | Application, window and Quick-Ask integration |
| `0008-ext-secondary-window.patch` | Shared-session secondary windows, pre-load permissions and destruction cleanup |
| `0009-ext-label-gates.patch` | Desktop IPC label gates for registered secondary windows |
| `0010-connector-refresh.patch` | Coalesced bridge and Settings refreshes, with native tool-catalog reuse |

## Behavior

- The native menubar stays visible in every supported window. Bare Alt
  cannot detach it.
- Navigation shortcuts operate on web-app controls. Missing selectors
  log a diagnostic and leave the page unchanged.
- Alt+R toggles the latest outer work-stream disclosure; Alt+M opens
  or closes the model chooser.
- Ctrl+Enter with text stops an active response, waits for the send
  control, and submits the composed text. Pending steering cancels when its
  conversation, account, composer or draft changes, or after four seconds.
  While idle it submits normally.
- Extended appearance rules square corners and adjust scrollbars.
- The repeated chat disclaimer is hidden by matching its text.
- LUMO_QA_GUEST=1 opts extended launches into guest navigation at the
  configured Lumo origin; ordinary and vanilla routing is unchanged.
- Window > New Window (Ctrl+N) opens a shared-session secondary window.
  Closing a secondary through the window manager or Window > Close destroys
  it and removes its live/menu registration. Closing the primary still hides
  it to the tray; settings, tray Show and sign-in/deep-link routing remain
  primary-window-oriented.
- Secondary permissions and supported labels are registered before hosted
  scripts load. One origin-scoped grant is reused throughout the application
  instance. Failed creation is cleaned up, and labels are never reused.
- Secondary windows receive all four extended bridges and menu shortcuts;
  window-scoped actions target the focused window.
- Quick-Ask uses a Linux utility-window hint and squared controls. A
  tiling window manager may still require a user-managed floating rule.
- Connector refreshes retain changes received during an active refresh and
  publish coherent results independently in each view. Native manifests reuse
  their tool catalog without weakening approval checks.
- Authenticated external Proton windows are not included.

## Checking the series

Reapply the complete series to the pinned upstream source, then check
Rust with `--features extended`. Reconstruct vanilla independently using its
own manifest; disabling the feature on an extended-patched tree is not vanilla
because bridges, capabilities and styling also come from this series. Build the webview entries
and exercise affected controls in each supported window. Check immediate
desktop IPC, creation failure, both secondary close paths, repeated open/close,
primary hide-to-tray, menus, shortcuts, composer steering and timeout, scoped
disclaimer hiding, appearance and guest navigation with the opt-in enabled and
disabled. Guest and representative DOM fixtures do not certify authentication.
