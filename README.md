<p align="center"><img src="docs/banner.svg" alt="Sonivo Lyrics" width="100%"></p>

Animated lyrics on your Mac screen for the song that is playing, with a small app to control playback and manage your `.lrc` files.

> **Early version.** Server checks run on Linux. On a Mac, an earlier build opened, read a song title and saved a share card. The current overlay, controls, shortcuts, installer and build script are **not fully tested yet**.

![The lyric overlay animating a sample line](docs/overlay.gif)

*The screenshots and animation show the app's real pages with a made-up sample song, rendered in a browser on Linux. Fonts and details will differ on a Mac. The sample has no album art.*

![Now playing](docs/now-playing.png)

| My lyrics | Appearance |
|---|---|
| ![Saved lyric files](docs/lib.png) | ![Appearance settings](docs/look.png) |

## What it does
- Shows timed lyrics over your screen, with several animations and color moods. Enhanced LRC files highlight word by word.
- Reads Spotify, Music, Safari and Chromium-based browsers.
- Controls playback. For players it can't read, it sends the Mac's media keys (play/pause, next, previous).
- Lets you pick another lyric match, write and time your own, and manage saved files.
- Optional Chinese translation when NetEase has one, a sleep timer and share cards.

## Install
Download from **Releases**.

**Mac** (10.15 Catalina or newer, Intel and Apple Silicon)
1. Open the `.dmg` and drag `Sonivo Lyrics` to Applications.
2. The app is **not notarized**. If macOS blocks it, go to System Settings › Privacy & Security and click **Open Anyway** (on older macOS, right-click the app and choose **Open**).
3. Follow the in-app setup to allow Automation, JavaScript from Apple Events and (for shortcuts and media keys) Accessibility.

**Windows** (Windows 10 version 1809 or newer, and Windows 11; 64-bit)
1. Run the `Setup.exe`.
2. The installer is **not signed**. If SmartScreen appears, click **More info** › **Run anyway**.

Windows 7 and 8 are not supported. The Windows version is new and has not been tested on a real PC yet. Shortcuts use Ctrl+Alt instead of ⌃⌥.

## Publish a release
Push a tag such as `v0.1.0`. GitHub Actions builds the `.dmg` and `Setup.exe` and puts them in a **draft** release. Try both files, then press **Publish release**.

## Build it yourself (Mac)
You need Python 3 (from [python.org](https://www.python.org/downloads/)) and an internet connection. Download this repository, open Terminal, type `cd ` (with a space), drag the folder into the window, press Return, then run:

```sh
sh build_mac.sh
open build/dist
```

Your app is `build/dist/Sonivo Lyrics.app`.

To zip it for a release:

```sh
ditto -c -k --keepParent "build/dist/Sonivo Lyrics.app" SonivoLyrics.zip
```

If you have an Apple Developer account, a Developer ID certificate and a saved `notarytool` profile, this makes a signed and notarized `build/dist/SonivoLyrics.dmg`:

```sh
DEV_ID="Developer ID Application: Your Name (TEAMID)" PROFILE=notary-profile sh build_mac.sh
```

> The build script has **not been run on a Mac yet**. If it fails, please open an issue with the last 20 or so lines of output.

## Shortcuts

| Shortcut | Action |
|---|---|
| ⌃⌥L | Show or hide lyrics |
| ⌃⌥Space | Play or pause |
| ⌃⌥← / ⌃⌥→ | Previous / next |

## Known issues (not fixed yet, working on it)
- Not fully tested on a real Mac.
- Unsigned, so macOS shows a warning. No auto-update.
- Browsers have to be polled, so song changes there can take a few seconds to show.
- Spotify web only reports whole seconds, so timing may drift slightly.
- Arc, Vivaldi, Opera and Chromium support is unconfirmed. Firefox lyrics are not supported.
- "Reset Automation permission" may not work if macOS lists the permission under Python.
- The overlay appears on one screen only.
- A lyric file named with only a title can match another artist's song with the same title.
- Some YouTube video titles are split into artist and song wrongly.
- A self-built app may only run on the same chip type (Apple Silicon or Intel) it was built on.

## Tests
```sh
python3 tests/test_server.py
```
GitHub Actions runs this and tries a Mac build on every push. A passing build does not test playback or permissions.

## Privacy
Song titles and artists are sent to [LRCLIB](https://lrclib.net), NetEase and Apple's iTunes search to find lyrics and artwork. Settings and lyric files stay in `~/Library/Application Support/Sonivo`.

## Credits
Made by [Knowhow](https://github.com/KnowhowOrg). Lyrics belong to their respective owners.
