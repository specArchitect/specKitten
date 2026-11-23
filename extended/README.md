# Extended flavor patches

Patches for `ProtonLumo/lumo-desktop` (GPL-3.0), targeting the upstream
commit pinned in `me.proton.Lumo.yml`. Apply in numeric order with
`patch -p1`. Extended functionality is gated by the `extended` Cargo
feature; vanilla builds do not enable it.

| Patch | Content |
|---|---|
| `0001-cargo-feature-extended.patch` | Cargo feature gate and dynamic runtime capabilities |
| `0002-ext-module.patch` | Extended Rust module declarations |
| `0003-ext-menu.patch` | Native File, View, Window and Help menus and the Alt-key bridge |
| `0004-ext-bridges.patch` | Navigation and appearance bridges, plus composer controls |
| `0005-build-entries.patch` | Webview bridge build entries |
| `0006-ext-permissions.patch` | Extended command permissions and capabilities |
| `0007-rust-integration.patch` | Application, window and Quick-Ask integration |
| `0008-ext-secondary-window.patch` | Secondary windows sharing the application session and desktop bridges |
| `0009-ext-label-gates.patch` | Desktop IPC label gates for registered secondary windows |

## Behavior

- The native menubar stays visible in every supported window. Bare Alt
  cannot detach it.
- Navigation shortcuts operate on web-app controls. Missing selectors
  log a diagnostic and leave the page unchanged.
- Alt+R toggles the latest outer work-stream disclosure; Alt+M opens
  or closes the model chooser.
- Ctrl+Enter with text stops an active response, waits for the send
  control, and submits the composed text. While idle it submits normally.
- Extended appearance rules square corners and adjust scrollbars.
- The repeated chat disclaimer is hidden by matching its text.
- LUMO_QA_GUEST=1 opts extended launches into guest navigation at the
  configured Lumo origin; ordinary and vanilla routing is unchanged.
- Window > New Window (Ctrl+N) opens a shared-session secondary window.
  Secondary windows hide on close; settings, tray Show and sign-in/deep-link
  routing remain primary-window-oriented.
- Secondary windows receive all four extended bridges and menu shortcuts;
  window-scoped actions target the focused window.
- Quick-Ask uses a Linux utility-window hint and squared controls. A
  tiling window manager may still require a user-managed floating rule.
- Authenticated external Proton windows are not included. No additional
  performance changes are included.

## Checking the series

Reapply the complete series to the pinned upstream source, then check
Rust with and without `--features extended`. Build the webview entries
and exercise affected controls in each supported window.
