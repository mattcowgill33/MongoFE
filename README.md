# MongoFE

Full-screen desktop launcher for Windows (pywebview): PS5-style ambient UI on the main monitor, live dashboard on a second monitor if there is one.

![MongoFE home screen](docs/screenshot.png)

- Open: Win+Alt+Space, the MongoFE shortcut, or the top-left hot corner while the desktop is focused
- Categories follow the desktop icon columns: shortcuts, programs and folders (named in `config.json` → `layout.columns`)
- **Recent** (last 6 launched) comes first on Home
- **Library**: installed Steam and Epic games show up even without a desktop shortcut (Steam cover art, read locally)
- Focusing a Steam game fades its hero art in behind everything
- Quit a game and MongoFE comes back by itself, with that game first and how long you played. Steam and Epic games count right away, and so do games in a desktop column named Games; anything else counts once it has been full screen for 5 minutes. Wrong guess? Press **Not a game**. It stays away if you click or type first.
- Leave the PC for 5 minutes (`awayMinutes` in config.json) and the clock fades in, never over a game, a video or a call. Mouse or keyboard puts everything back as it was; a controller opens Home.
- Both can be switched off in the quick menu
- Couch mode: once a controller is used, tiles get bigger and the widgets step back; the mouse brings the compact layout back
- Quick menu → Look: accent colour (6 presets) and background (light ribbons, soft glow, stars, plain), also on the dashboard
- The dock shows the controller's battery level (pads that report it)
- Checks GitHub for a newer release twice a day and offers it in the quick menu (nothing installs on its own)
- Icons are generated on first run (needs Windows PowerShell 5.1)

## Install (any PC, no Python needed)

Run `MongoFE-Setup-<version>.exe`. It installs for the current user only (no admin), adds Desktop + Start menu shortcuts, and optionally starts hidden at sign-in.
**Updates:** run the newer Setup.exe. Your `config.json` (links, layout, hotkey) is kept.
If something looks wrong on a new PC: close the launcher, run `MongoFE.exe --selftest` in its folder (`%LOCALAPPDATA%\Programs\MongoFE`) and read `selftest.txt`.

## Build the installer

Bump `VERSION`, then `powershell -ExecutionPolicy Bypass -File build.ps1` → `installer\MongoFE-Setup-<version>.exe`. Add `-Release` (after committing) to publish it as the latest GitHub release. Builds start from an empty `dist`, so no local config, test output or caches get packed.
Needs PyInstaller in `.venv` and Inno Setup 6 (`winget install JRSoftware.InnoSetup`). New installs start from `config.default.json`.

## Run from source

Needs Python 3 (`winget install Python.Python.3.12`) and Windows 11.

```powershell
git clone https://github.com/mattcowgill33/MongoFE
cd MongoFE
powershell -ExecutionPolicy Bypass -File setup.ps1          # add -NoStartup to skip starting at login
```

Setup creates the Python environment, adds Desktop + Start menu shortcuts, sets login start, and starts the launcher hidden.

## Make it yours

Link folders (e.g. a "Work" folder of web apps and sheets): quick menu (sliders button or controller Menu) → **Link folders**. Add as many folders and links as you like; each folder shows as a category, first on the home screen. Desktop apps: quick menu → **Organize desktop**: drag between categories, **+ Add app** puts any Start-menu app on the desktop, **×** sends a desktop shortcut to the Recycle Bin (the app stays installed).

Edit `config.json` (created from `config.default.json` on first run; it is per-PC and not in git):
- `layout.columns`: your desktop icon columns, left to right (about 12 icons per column on a 1440p screen). Same name twice in a row = one launcher category.
- `layout.add`: Start-menu apps to put on the desktop first (name → app ID from `Get-StartApps`).
- `linkGroups`: the link folders (edited from the launcher).
- `"claudeWidget": false` hides the Claude Code usage widget on Home and the dashboard (also a switch in the quick menu).
- `"dashboard": false` turns off the second-screen dashboard (it never shows with only one monitor).
- Controller: any XInput pad works, even when MongoFE doesn't have focus; hold **View + Menu** to open or close MongoFE from anywhere (B never closes it). **D-pad down** reaches the dock (search, open windows, Big Picture, desktop, quick menu); Up or B goes back. Hold a direction to scroll; after a second it speeds up. The pad gives a short buzz on launch and at the end of a row. With a controller, UI sounds are always on; the quick menu switch covers mouse and keyboard. Organize desktop and Link folders work on the controller too: D-pad moves, **A** selects (on an app: pick it up, move it with the D-pad, **A** to drop; on a text field: on-screen keyboard), **X** removes an app, **Menu** saves, **B** backs out. Button hints show Xbox glyphs; `"padGlyphs": "playstation"` switches them to PlayStation shapes.
- `desktop`: leave empty to auto-detect.

Then arrange the desktop to match:

```powershell
powershell -ExecutionPolicy Bypass -File desktop-layout.ps1
```

The launcher re-reads the desktop each time it opens, so moving icons by hand works too.

## License

MIT, see [LICENSE](LICENSE).
