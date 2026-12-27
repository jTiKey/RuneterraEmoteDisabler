# Runeterra Emote Disabler

Automatically mutes your opponent's emotes at the start of every Legends of Runeterra match.

The game does not seem to have a setting that mutes emotes for good, only a button that has to be clicked in each match. This app clicks it for you.

**[Download EmoteDisabler.exe](https://github.com/jTiKey/RuneterraEmoteDisabler/releases/download/1.0/EmoteDisabler.exe)** (version 1.0, Windows, no installation needed)

![The app window showing that the opponent is muted](screenshot.png)

## Before you start

> **Important:** the app needs the game's local API, which is on by default. If it was turned off, the app cannot tell when a match starts.

To check it in the game, open **Options > Third party tools**, make sure **Enable third party endpoints** is on and that the port is **21337**. The app does not support other ports.

If the game has been open for 30 seconds and its API still does not respond, the app shows "The game API is off".

## Usage

[Download](https://github.com/jTiKey/RuneterraEmoteDisabler/releases/download/1.0/EmoteDisabler.exe) and open `EmoteDisabler.exe`, then leave it running, minimized if you like. You can start it before or after the game, or in the middle of a match.

- The opponent is muted 10 to 15 seconds after a match starts.
- **Pause** stops the app from clicking until you press **Resume**.
- Closing the window stops the app.

To mute, the app brings the game to the front and briefly takes over your mouse, normally once per match.

The `.exe` is not signed, so Windows or your antivirus may warn about it.

## How it works

1. It asks the game's local API (`http://127.0.0.1:21337/positional-rectangles`) whether a match is in progress.
2. It captures the game window and checks the color of the emote icon. The button is a toggle, so it is clicked only if the opponent is not muted yet.
3. After the click it checks the icon again, and retries if the opponent is still not muted.

It does not change the game's files or memory.

The button position is calculated from the window size. It was checked in windowed mode from 1024x600 to 3500x984, including narrow and ultrawide windows. Exclusive fullscreen has not been tested.

## Running from source

Requires Windows and Python 3 (developed with 3.13).

```bat
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python ui.py
```

To run it in the console without a window, use `main.py` instead of `ui.py` and stop it with Ctrl+C.

## Building the .exe

With the `.venv` from the previous step in place, close the app and run:

```bat
build.bat
```

The result is `output\EmoteDisabler.exe`.

## Troubleshooting

The window shows the last few events. The log has the details; press **Open log file** in the window or find it here:

- `.exe` and `ui.py`: `%LOCALAPPDATA%\RuneterraEmoteDisabler\log.txt`
- `main.py`: `log.txt` in the current folder

| Log message | Meaning |
|---|---|
| `game state: API is off` | The game is running, but its API does not respond on port 21337. See [Before you start](#before-you-start). |
| `emote disabled` | The opponent was muted, and the icon confirms it. |
| `emote already disabled` | The opponent was muted before, so nothing was clicked. |
| `emote button is not visible yet` | The icon was not recognized. It is normal for a moment, but if it keeps repeating, the game's layout may have changed. |
| `clicked, but the emote is not disabled` | The click had no effect. The app tries again in 5 seconds. |
| `could not disable emote: ...` | Something got in the way, such as a locked PC or a closed game. The app tries again if the match is still on. |

If the layout changes after a game update, adjust `BUTTON_POSITION` and the values next to it in `main.py`.

## Files

| File | Purpose |
|---|---|
| `main.py` | Finds and clicks the button; console version |
| `ui.py` | The app window |
| `build.bat`, `EmoteDisabler.spec` | Build the `.exe` |
| `icon.ico` | App icon |

This is an unofficial tool, not affiliated with or endorsed by Riot Games.
