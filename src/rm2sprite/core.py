"""Shared backend logic for the rm2sprite web and desktop GUIs."""

from __future__ import annotations

import io
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

import cairosvg
from PIL import Image

DEFAULT_HOST = "http://10.11.99.1"
DEFAULT_FOLDER = "sprites"
# rmc writes SVG pages at 72 DPI. Its page bounding box is 1405 screen units
# wide (inclusive -702..702) at 226 DPI.
# The page has 18 grid squares across. 18 * 64 = 1152 px wide.
# Render scale = 1152 / (1405 * 72 / 226) = 2.573665480427046...
DEFAULT_RENDER_SCALE = 2.573665480427046

DEFAULT_LAYOUT = {
    "grid_w": 64,
    "grid_h": 64,
    "margin_left": 0,
    "margin_top": 0,
    "margin_right": 0,
    "margin_bottom": 0,
    "start_col": 0,
    "start_row": 0,
    "sprite_cols": 4,
    "sprite_rows": 4,
    "frames": 4,
    "columns": 0,
    "gap_x": 0,
    "gap_y": 0,
    "fps": 8,
    "sheet_columns": 0,
}

CACHE_DIR = Path.cwd() / ".rm2sprite_cache"

EXPORT_FORMAT_ALIASES = {"aseprite": "package"}
SUPPORTED_EXPORT_FORMATS = {"sheet", "sheet_json", "frames", "package"}
PNG_MIME_TYPE = "image/png"
ZIP_MIME_TYPE = "application/zip"

DEFAULT_ANIMATION_DIRECTION = "forward"
ANIMATION_DIRECTIONS = ("forward", "reverse", "pingpong", "pingpong_reverse")


def normalize_animation_direction(direction: str | None) -> str:
    """Validate an Aseprite animation direction string."""
    value = str(direction or DEFAULT_ANIMATION_DIRECTION).strip().lower()
    if value not in ANIMATION_DIRECTIONS:
        raise ValueError(
            f"Unknown animation direction: {direction}. "
            f"Use one of: {', '.join(ANIMATION_DIRECTIONS)}."
        )
    return value


def animation_sequence(frame_count: int, direction: str = DEFAULT_ANIMATION_DIRECTION) -> list[int]:
    """Return frame indices in Aseprite playback order for a looping tag."""
    direction = normalize_animation_direction(direction)
    if frame_count <= 0:
        return []

    forward = list(range(frame_count))
    if direction == "forward":
        return forward
    if direction == "reverse":
        return forward[::-1]

    base = forward if direction == "pingpong" else forward[::-1]
    if len(base) <= 2:
        return base
    return base + base[1:-1][::-1]


# ---------- Tablet USB web interface ----------


def request_bytes(url: str, timeout: float = 10.0) -> bytes:
    """Get raw bytes from a URL and return a clear error on failure."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.read()
    except urllib.error.URLError as error:
        raise RuntimeError(
            f"Could not connect to {url}: {error.reason}. "
            "Check the USB cable and the USB web interface setting."
        ) from error


def _join_url(host: str, path: str) -> str:
    return urllib.parse.urljoin(host.rstrip("/") + "/", path.lstrip("/"))


def get_children(host: str, folder_id: str = "") -> list[dict]:
    """Get the child list from the reMarkable USB web interface."""
    path = f"/documents/{folder_id}" if folder_id else "/documents/"
    return json.loads(request_bytes(_join_url(host, path)))


def _item_name(item: dict) -> str:
    return (
        item.get("VissibleName")
        or item.get("VisibleName")
        or "Untitled"
    )


def _resolve_folder(host: str, root_path: str) -> tuple[str, str]:
    """Resolve a slash-separated folder path to (folder_id, display_prefix)."""
    current_items = get_children(host)
    folder_id = ""
    prefix = ""

    for segment in root_path.split("/"):
        match = next(
            (
                item
                for item in current_items
                if item.get("Type") == "CollectionType"
                and _item_name(item).lower() == segment.lower()
            ),
            None,
        )
        if match is None:
            raise RuntimeError(f"Folder '{root_path}' was not found on the tablet.")
        folder_id = match["ID"]
        prefix = f"{prefix}/{segment}" if prefix else segment
        current_items = get_children(host, folder_id)

    return folder_id, prefix


def _walk_documents(host: str, folder_id: str, prefix: str) -> list[dict]:
    documents: list[dict] = []
    for item in get_children(host, folder_id):
        name = _item_name(item)
        item_type = item.get("Type", "")
        full_name = f"{prefix}/{name}" if prefix else name

        if item_type == "CollectionType":
            documents.extend(_walk_documents(host, item["ID"], full_name))
        elif "ID" in item:
            documents.append(
                {
                    "id": item["ID"],
                    "name": name,
                    "path": full_name,
                    "type": item_type or "DocumentType",
                }
            )
    return documents


def list_documents(host: str, root_path: str = DEFAULT_FOLDER) -> list[dict]:
    """List documents under root_path on the tablet USB web interface."""
    root_path = root_path.strip().strip("/")
    if not root_path:
        return _walk_documents(host, "", "")

    folder_id, prefix = _resolve_folder(host, root_path)
    return _walk_documents(host, folder_id, prefix)


# ---------- Cache and conversion ----------


def safe_name(name: str) -> str:
    """Make a name safe for a file name."""
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", name).strip()
    return cleaned or "notebook"


def cache_path_for(document_id: str) -> Path:
    """Return the cache directory for one document."""
    if not re.fullmatch(r"[A-Za-z0-9._-]+", document_id):
        raise ValueError("Invalid document ID.")
    return CACHE_DIR / document_id


def load_manifest(doc_dir: Path) -> dict | None:
    """Load the cached manifest for one document, or None if it is invalid."""
    manifest_file = doc_dir / "manifest.json"
    if not manifest_file.exists():
        return None
    try:
        return json.loads(manifest_file.read_text())
    except (OSError, ValueError):
        # A corrupt or missing manifest is a cache miss.
        return None


def page_file_for(document_id: str, page_index: int) -> Path:
    """Return the cached PNG path for one page."""
    return cache_path_for(document_id) / f"page_{page_index}.png"


def find_rmc() -> str:
    """Return the path to the rmc tool in the current environment."""
    rmc = shutil.which("rmc")
    if rmc:
        return rmc

    local_rmc = Path(sys.executable).parent / "rmc"
    if local_rmc.exists():
        return str(local_rmc)

    raise RuntimeError("rmc was not found. Run this program with 'uv run'.")


def _extract_page_ids(content: dict) -> list[str]:
    """Extract page IDs from a modern or legacy .content file."""
    page_ids: list[str] = []
    c_pages = content.get("cPages", {}).get("pages", [])
    if isinstance(c_pages, list):
        for page in c_pages:
            if isinstance(page, dict) and page.get("id"):
                page_ids.append(page["id"])

    legacy_pages = content.get("pages", [])
    if isinstance(legacy_pages, list):
        for page_id in legacy_pages:
            if isinstance(page_id, str):
                page_ids.append(page_id)
    return page_ids


def _order_pages_by_content(pages: list[Path], target_dir: Path) -> list[Path]:
    """Order extracted .rm files using the notebook .content page list."""
    by_stem = {page.stem: page for page in pages}
    for content_file in sorted(target_dir.rglob("*.content")):
        try:
            content = json.loads(content_file.read_text())
        except (OSError, ValueError):
            # Skip malformed metadata and try another .content file.
            continue

        page_ids = _extract_page_ids(content)
        if not page_ids:
            continue

        ordered = [by_stem[page_id] for page_id in page_ids if page_id in by_stem]
        extra = [page for page in pages if page not in ordered]
        return ordered + extra
    return pages


def extract_archive(archive: Path, target_dir: Path) -> list[Path]:
    """Extract a .zip or .rmdoc archive and return the .rm pages in order."""
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(target_dir)

    pages = sorted(target_dir.rglob("*.rm"))
    if len(pages) < 2:
        return pages
    return _order_pages_by_content(pages, target_dir)


def convert_page(
    rm_file: Path,
    png_file: Path,
    scale: float,
    keep_svg: bool = False,
) -> None:
    """Convert one .rm page to SVG and rasterize it to a transparent PNG."""
    svg_file = rm_file.with_suffix(".svg")
    try:
        subprocess.run(
            [find_rmc(), "-t", "svg", "-o", str(svg_file), str(rm_file)],
            check=True,
        )
        cairosvg.svg2png(
            url=str(svg_file),
            write_to=str(png_file),
            scale=scale,
        )
    finally:
        if not keep_svg:
            svg_file.unlink(missing_ok=True)


def _cache_is_valid(doc_dir: Path, manifest: dict | None, scale: float) -> bool:
    if manifest is None or manifest.get("scale") != scale:
        return False
    pages = manifest.get("pages")
    if not isinstance(pages, list) or not pages:
        return False
    return all(
        isinstance(page, dict)
        and isinstance(page.get("index"), int)
        and (doc_dir / f"page_{page['index']}.png").exists()
        for page in pages
    )


def _render_pages(
    archive_bytes: bytes,
    document_id: str,
    doc_dir: Path,
    scale: float,
) -> list[dict]:
    """Extract an rmdoc archive and render its pages into doc_dir."""
    with tempfile.TemporaryDirectory(prefix="rm2sprite-gui-") as temp_name:
        temp_dir = Path(temp_name)
        archive_file = temp_dir / "notebook.rmdoc"
        archive_file.write_bytes(archive_bytes)
        try:
            rm_files = extract_archive(archive_file, temp_dir / "extracted")
        except zipfile.BadZipFile as error:
            raise RuntimeError("Downloaded notebook archive is not valid.") from error

        if not rm_files:
            raise RuntimeError("No .rm pages found in this document.")

        if doc_dir.exists():
            shutil.rmtree(doc_dir)
        doc_dir.mkdir(parents=True)

        pages: list[dict] = []
        try:
            for index, rm_file in enumerate(rm_files, start=1):
                png_file = doc_dir / f"page_{index}.png"
                try:
                    convert_page(
                        rm_file=rm_file,
                        png_file=png_file,
                        scale=scale,
                        keep_svg=False,
                    )
                except subprocess.CalledProcessError as error:
                    raise RuntimeError(
                        f"rmc could not render page {index}: {error}"
                    ) from error

                with Image.open(png_file) as image:
                    width, height = image.size
                pages.append(
                    {
                        "index": index,
                        "page_id": rm_file.stem,
                        "width": width,
                        "height": height,
                        "image_url": f"/api/page_image/{document_id}/{index}.png",
                    }
                )
        except Exception:
            # Do not keep a partial cache after a failed render.
            shutil.rmtree(doc_dir, ignore_errors=True)
            raise
    return pages


def load_document_pages(
    host: str,
    document_id: str,
    name: str,
    scale: float,
    force: bool = False,
) -> dict:
    """Download a document and render all pages into the cache."""
    doc_dir = cache_path_for(document_id)
    manifest = load_manifest(doc_dir)
    if not force and _cache_is_valid(doc_dir, manifest, scale):
        assert manifest is not None
        manifest["name"] = name
        manifest["doc_id"] = document_id
        return manifest

    download_url = _join_url(host, f"/download/{document_id}/rmdoc")
    archive_bytes = request_bytes(download_url, timeout=60.0)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    pages = _render_pages(archive_bytes, document_id, doc_dir, scale)

    manifest = {
        "doc_id": document_id,
        "name": name,
        "scale": scale,
        "pages": pages,
    }
    (doc_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return manifest


# ---------- Layout and export ----------


def compute_frames(page_w: int, page_h: int, config: dict) -> list[dict]:
    """Compute frame boxes in page pixels from the GUI layout settings."""
    grid_w = max(float(config.get("grid_w", 64)), 1.0)
    grid_h = max(float(config.get("grid_h", 64)), 1.0)
    sprite_cols = max(float(config.get("sprite_cols", 4)), 0.1)
    sprite_rows = max(float(config.get("sprite_rows", 4)), 0.1)
    sprite_w = max(1, round(sprite_cols * grid_w))
    sprite_h = max(1, round(sprite_rows * grid_h))

    margin_left = float(config.get("margin_left", 0))
    margin_top = float(config.get("margin_top", 0))
    margin_right = float(config.get("margin_right", 0))
    gap_x = max(0.0, float(config.get("gap_x", 0))) * grid_w
    gap_y = max(0.0, float(config.get("gap_y", 0))) * grid_h

    start_x = margin_left + float(config.get("start_col", 0)) * grid_w
    start_y = margin_top + float(config.get("start_row", 0)) * grid_h

    count = max(0, int(float(config.get("frames", 1))))
    columns = int(float(config.get("columns", 0) or 0))
    if columns <= 0:
        available = page_w - margin_right - start_x + gap_x
        columns = max(1, math.floor(available / (sprite_w + gap_x)))

    frames: list[dict] = []
    for index in range(count):
        col = index % columns
        row = index // columns
        x = round(start_x + col * (sprite_w + gap_x))
        y = round(start_y + row * (sprite_h + gap_y))
        frames.append(
            {
                "index": index,
                "x": x,
                "y": y,
                "w": sprite_w,
                "h": sprite_h,
            }
        )
    return frames


def extract_frame(image: Image.Image, box: dict) -> Image.Image:
    """Crop one frame and keep transparency for any area outside the page."""
    frame = Image.new("RGBA", (box["w"], box["h"]), (0, 0, 0, 0))
    left = max(0, box["x"])
    top = max(0, box["y"])
    right = min(image.width, box["x"] + box["w"])
    bottom = min(image.height, box["y"] + box["h"])
    if right <= left or bottom <= top:
        return frame
    crop = image.crop((left, top, right, bottom)).convert("RGBA")
    frame.paste(crop, (left - box["x"], top - box["y"]))
    return frame


def _encode_png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _normalize_export_format(export_format: str) -> str:
    normalized = EXPORT_FORMAT_ALIASES.get(export_format, export_format)
    if normalized not in SUPPORTED_EXPORT_FORMATS:
        raise ValueError(f"Unknown export format: {export_format}")
    return normalized


def _sheet_columns(frame_count: int, requested_columns: int) -> int:
    if requested_columns <= 0:
        return frame_count
    return min(requested_columns, frame_count)


def _build_sheet_and_frames(
    image: Image.Image,
    frames: list[dict],
    sheet_columns: int,
    duration_ms: int,
) -> tuple[Image.Image, list[bytes], list[dict]]:
    """Create the packed sheet image, frame PNG bytes, and JSON frame entries."""
    frame_w = frames[0]["w"]
    frame_h = frames[0]["h"]
    sheet_rows = math.ceil(len(frames) / sheet_columns)
    sheet = Image.new(
        "RGBA",
        (sheet_columns * frame_w, sheet_rows * frame_h),
        (0, 0, 0, 0),
    )

    frame_pngs: list[bytes] = []
    json_frames: list[dict] = []
    for position, box in enumerate(frames):
        frame_image = extract_frame(image, box)
        sheet_x = (position % sheet_columns) * frame_w
        sheet_y = (position // sheet_columns) * frame_h
        sheet.paste(frame_image, (sheet_x, sheet_y))
        frame_pngs.append(_encode_png(frame_image))
        json_frames.append(
            {
                "filename": f"frame_{position + 1:04d}.png",
                "frame": {"x": sheet_x, "y": sheet_y, "w": frame_w, "h": frame_h},
                "rotated": False,
                "trimmed": False,
                "spriteSourceSize": {"x": 0, "y": 0, "w": frame_w, "h": frame_h},
                "sourceSize": {"w": frame_w, "h": frame_h},
                "duration": duration_ms,
            }
        )
    return sheet, frame_pngs, json_frames


def _build_metadata(
    sheet: Image.Image,
    frame_count: int,
    json_frames: list[dict],
    direction: str = DEFAULT_ANIMATION_DIRECTION,
) -> bytes:
    metadata = {
        "frames": json_frames,
        "meta": {
            "app": "rm2sprite",
            "version": "1.0",
            "image": "spritesheet.png",
            "format": "RGBA8888",
            "size": {"w": sheet.width, "h": sheet.height},
            "scale": "1",
            "frameTags": [
                {
                    "name": "animation",
                    "from": 0,
                    "to": frame_count - 1,
                    "direction": normalize_animation_direction(direction),
                }
            ],
        },
    }
    return json.dumps(metadata, indent=2).encode("utf-8")


def _build_zip(
    sheet_png: bytes,
    metadata_bytes: bytes,
    frame_pngs: list[bytes],
    export_format: str,
) -> bytes:
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        if export_format in {"sheet_json", "package"}:
            archive.writestr("spritesheet.png", sheet_png)
            archive.writestr("spritesheet.json", metadata_bytes)
        if export_format in {"frames", "package"}:
            for position, png_data in enumerate(frame_pngs, start=1):
                archive.writestr(f"frames/frame_{position:04d}.png", png_data)
    return zip_buffer.getvalue()


def _export_filename(base: str, export_format: str) -> str:
    if export_format == "sheet":
        return f"{base}_spritesheet.png"
    if export_format == "sheet_json":
        return f"{base}_spritesheet.zip"
    if export_format == "frames":
        return f"{base}_frames.zip"
    return f"{base}_sprites.zip"  # package


def build_export(
    image: Image.Image,
    config: dict,
    base_name: str,
    export_format: str = "sheet",
) -> tuple[bytes, str, str, int]:
    """Build the selected export format and return bytes, filename, MIME, count."""
    normalized_format = _normalize_export_format(export_format)
    frames = compute_frames(image.width, image.height, config)
    if not frames:
        raise ValueError("Frame count must be at least 1.")

    fps = max(0.1, float(config.get("fps", 8)))
    duration_ms = max(1, round(1000.0 / fps))
    requested_columns = int(float(config.get("sheet_columns", 0) or 0))
    sheet_columns = _sheet_columns(len(frames), requested_columns)
    direction = normalize_animation_direction(config.get("direction"))

    sheet, frame_pngs, json_frames = _build_sheet_and_frames(
        image=image,
        frames=frames,
        sheet_columns=sheet_columns,
        duration_ms=duration_ms,
    )
    sheet_png = _encode_png(sheet)
    base = safe_name(base_name)
    filename = _export_filename(base, normalized_format)
    frame_count = len(frames)

    if normalized_format == "sheet":
        return sheet_png, filename, PNG_MIME_TYPE, frame_count

    metadata_bytes = _build_metadata(sheet, frame_count, json_frames, direction)
    zip_bytes = _build_zip(sheet_png, metadata_bytes, frame_pngs, normalized_format)
    return zip_bytes, filename, ZIP_MIME_TYPE, frame_count
