# rm2sprite

Convert reMarkable notebook pages into transparent sprite sheets and frames.

The tool reads notebooks from the reMarkable USB web interface. It renders each page to a transparent PNG. You set a grid layout, preview the cutout frames, preview the animation, and export a sprite sheet for Aseprite or a game engine. You do not need a reMarkable Connect account.

## Requirements

- [uv](https://docs.astral.sh/uv/)
- A reMarkable tablet with the USB web interface enabled
- A USB cable

Enable the interface on the tablet:

1. Open **Menu → Settings → Storage**.
2. Turn on **USB web interface**.

## Run

Install the environment:

```bash
uv sync
```

### Desktop GUI

```bash
uv run gui
```

This opens a standalone Tkinter window.

Options:

```bash
uv run gui --host http://10.11.99.1 --folder sprites --scale 2.573665480427046
```

### Browser GUI

```bash
uv run web
```

This starts a local server and opens `http://127.0.0.1:5057`.

Options:

```bash
uv run web --host 127.0.0.1 --port 5057 --no-browser
```

## Defaults

| Setting | Default | Meaning |
|---|---:|---|
| Tablet URL | `http://10.11.99.1` | USB web interface address |
| Folder | `sprites` | Notebook folder to list |
| Render scale | `2.573665480427046` | Page width of 1152 px |
| Grid cell size | `64` px | One grid square on the page |

At render scale `2.573665480427046`, the 18 grid squares across the page are 64 px each.

## Features

- List notebooks in the `sprites/` folder
- Select a notebook and page
- Preview the grid, margins, start point, and frame boxes
- Click the page to set the start point
- Preview cutout frames and play the animation
- Scale the animation preview from 25% to 400%
- Choose Aseprite animation direction: forward, reverse, ping-pong, or ping-pong reverse
- Set frame size, frame count, columns, gaps, and FPS
- Refresh the current notebook with the `R` key
- Download options:
  - Sprite sheet PNG (default)
  - Sprite sheet and JSON zip
  - Individual frame PNG zip
  - Aseprite package zip

## Project structure

```text
src/rm2sprite/
  core.py          Shared backend, tablet download, layout, export
  preview.py       Pillow page, cutout, and animation rendering
  desktop.py       Standalone Tkinter GUI
  web.py           Flask browser GUI server
  web_assets/      HTML, CSS, and JavaScript for the browser GUI
pyproject.toml     Project metadata, dependencies, entry points
uv.lock            Locked dependency versions
```

## Notes

- The GUI caches rendered page images in `.rm2sprite_cache/`.
- The zip JSON file uses the Aseprite JSON array format.
- Stock Aseprite does not import the JSON metadata automatically. Use **File → Import Sprite Sheet** with `spritesheet.png`, or use the individual frames in `frames/`.
