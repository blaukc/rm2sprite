"""Pillow rendering helpers used by the desktop GUI previews."""

from __future__ import annotations

from PIL import Image, ImageDraw, ImageFont

from .core import extract_frame

CHECKER_LIGHT = (247, 249, 252)
CHECKER_DARK = (228, 233, 241)
THUMB_LIGHT = (255, 255, 255)
THUMB_DARK = (225, 230, 238)
DIM_OVERLAY = (15, 23, 42, 28)
CONTENT_BOUNDARY = (147, 176, 235, 255)
GRID_COLOR = (170, 195, 245, 255)
OUTSIDE_COLOR = (220, 38, 38, 255)
SELECTED_COLOR = (37, 99, 235, 255)
DEFAULT_FRAME_COLOR = (245, 158, 11, 255)


def checker_image(
    width: int,
    height: int,
    size: int = 12,
    color_a: tuple[int, int, int] = CHECKER_LIGHT,
    color_b: tuple[int, int, int] = CHECKER_DARK,
) -> Image.Image:
    """Create a checkerboard image that shows transparency behind sprites."""
    image = Image.new("RGB", (max(1, width), max(1, height)), color_a)
    draw = ImageDraw.Draw(image)
    for y in range(0, height, size):
        for x in range(0, width, size):
            if (x // size + y // size) % 2:
                draw.rectangle(
                    (x, y, x + size - 1, y + size - 1), fill=color_b
                )
    return image


def load_label_font(size: int = 12) -> ImageFont.ImageFont:
    """Load a bold label font when available, or fall back to Pillow's default."""
    for name in ("DejaVuSans-Bold.ttf", "Arial Bold.ttf", "Arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def composite_on_checker(
    image: Image.Image,
    width: int,
    height: int,
    checker_size: int = 10,
) -> Image.Image:
    """Resize an RGBA image and composite it over a light checkerboard."""
    width = max(1, width)
    height = max(1, height)
    base = checker_image(
        width,
        height,
        checker_size,
        THUMB_LIGHT,
        THUMB_DARK,
    ).convert("RGBA")
    resized = image.resize((width, height), Image.Resampling.LANCZOS)
    return Image.alpha_composite(base, resized).convert("RGB")


def frame_thumbnail(
    page_image: Image.Image,
    frame: dict,
    max_width: int,
    max_height: int,
    checker_size: int = 10,
) -> Image.Image:
    """Build a checkerboard-backed thumbnail for one frame box."""
    frame_image = extract_frame(page_image, frame)
    scale = min(max_width / frame["w"], max_height / frame["h"])
    width = max(1, round(frame["w"] * scale))
    height = max(1, round(frame["h"] * scale))
    return composite_on_checker(frame_image, width, height, checker_size)


def _is_outside_page(frame: dict, page_w: int, page_h: int) -> bool:
    return (
        frame["x"] < 0
        or frame["y"] < 0
        or frame["x"] + frame["w"] > page_w
        or frame["y"] + frame["h"] > page_h
    )


def _dim_margins(
    preview: Image.Image,
    zoom: float,
    config: dict,
    display_w: int,
    display_h: int,
) -> Image.Image:
    overlay = Image.new("RGBA", (display_w, display_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    content_left = config["margin_left"] * zoom
    content_top = config["margin_top"] * zoom
    content_right = display_w - config["margin_right"] * zoom
    content_bottom = display_h - config["margin_bottom"] * zoom

    if content_top > 0:
        draw.rectangle((0, 0, display_w, content_top), fill=DIM_OVERLAY)
    if content_bottom < display_h:
        draw.rectangle(
            (0, max(0, content_bottom), display_w, display_h),
            fill=DIM_OVERLAY,
        )
    if content_left > 0:
        draw.rectangle(
            (
                0,
                max(0, content_top),
                max(0, content_left),
                max(0, content_bottom),
            ),
            fill=DIM_OVERLAY,
        )
    if content_right < display_w:
        draw.rectangle(
            (
                max(0, content_right),
                max(0, content_top),
                display_w,
                max(0, content_bottom),
            ),
            fill=DIM_OVERLAY,
        )
    return Image.alpha_composite(preview, overlay)


def _draw_grid(
    draw: ImageDraw.ImageDraw,
    zoom: float,
    config: dict,
    page_w: int,
    page_h: int,
    display_w: int,
    display_h: int,
) -> None:
    margin_left = config["margin_left"]
    margin_top = config["margin_top"]
    margin_right = config["margin_right"]
    margin_bottom = config["margin_bottom"]
    grid_w = max(1.0, config["grid_w"])
    grid_h = max(1.0, config["grid_h"])

    content_left = margin_left * zoom
    content_top = margin_top * zoom
    content_right = display_w - margin_right * zoom
    content_bottom = display_h - margin_bottom * zoom

    draw.rectangle(
        (
            content_left,
            content_top,
            max(content_left, content_right),
            max(content_top, content_bottom),
        ),
        outline=CONTENT_BOUNDARY,
        width=1,
    )

    max_grid_x = max(page_w - margin_right, margin_left)
    max_grid_y = max(page_h - margin_bottom, margin_top)
    x = margin_left
    while x <= max_grid_x + 0.001:
        px = round(x * zoom)
        draw.line((px, content_top, px, content_bottom), fill=GRID_COLOR, width=1)
        x += grid_w
    y = margin_top
    while y <= max_grid_y + 0.001:
        py = round(y * zoom)
        draw.line(
            (content_left, py, content_right, py), fill=GRID_COLOR, width=1
        )
        y += grid_h


def _draw_frames(
    preview: Image.Image,
    zoom: float,
    frames: list[dict],
    preview_frame: int,
    page_w: int,
    page_h: int,
    font: ImageFont.ImageFont,
) -> Image.Image:
    for index, frame in enumerate(frames):
        x1 = frame["x"] * zoom
        y1 = frame["y"] * zoom
        x2 = (frame["x"] + frame["w"]) * zoom
        y2 = (frame["y"] + frame["h"]) * zoom
        outside = _is_outside_page(frame, page_w, page_h)

        if outside:
            color = OUTSIDE_COLOR
            fill = OUTSIDE_COLOR[:3] + (25,)
        elif index == preview_frame:
            color = SELECTED_COLOR
            fill = SELECTED_COLOR[:3] + (40,)
        else:
            color = DEFAULT_FRAME_COLOR
            fill = DEFAULT_FRAME_COLOR[:3] + (20,)

        overlay = Image.new("RGBA", preview.size, (0, 0, 0, 0))
        ImageDraw.Draw(overlay).rectangle((x1, y1, x2, y2), fill=fill)
        preview = Image.alpha_composite(preview, overlay)
        draw = ImageDraw.Draw(preview)
        line_width = 2 if index == preview_frame else 1
        draw.rectangle((x1, y1, x2, y2), outline=color, width=line_width)
        draw.rectangle((x1 + 2, y1 + 2, x1 + 20, y1 + 17), fill=color)
        draw.text(
            (x1 + 5, y1 + 3),
            str(index + 1),
            fill=(255, 255, 255),
            font=font,
        )
    return preview


def render_page_preview(
    page_image: Image.Image,
    config: dict,
    frames: list[dict],
    preview_frame: int,
    zoom: float,
    font: ImageFont.ImageFont,
) -> Image.Image:
    """Render the page with margins, grid overlay, and frame boxes."""
    zoom = max(0.05, min(1.5, zoom))
    display_w = max(1, round(page_image.width * zoom))
    display_h = max(1, round(page_image.height * zoom))

    base = checker_image(display_w, display_h, 16)
    resized_page = page_image.resize(
        (display_w, display_h), Image.Resampling.LANCZOS
    )
    base.paste(resized_page, (0, 0), resized_page)
    preview = base.convert("RGBA")

    preview = _dim_margins(preview, zoom, config, display_w, display_h)
    draw = ImageDraw.Draw(preview)
    _draw_grid(
        draw,
        zoom,
        config,
        page_image.width,
        page_image.height,
        display_w,
        display_h,
    )
    preview = _draw_frames(
        preview,
        zoom,
        frames,
        preview_frame,
        page_image.width,
        page_image.height,
        font,
    )
    return preview
