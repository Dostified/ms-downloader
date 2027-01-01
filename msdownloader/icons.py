"""Generate crisp MS Downloader icons, Windows .ico, and open-source README banner."""

from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def _load_bold_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates: list[str] = []
    if os.name == "nt":
        win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        candidates.extend(
            [
                str(win_fonts / "segoeuib.ttf"),
                str(win_fonts / "bahnschrift.ttf"),
                str(win_fonts / "arialbd.ttf"),
                str(win_fonts / "calibrib.ttf"),
            ]
        )
    else:
        candidates.extend(
            [
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            ]
        )
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _vertical_gradient(width: int, height: int, top_rgb: tuple[int, int, int], bottom_rgb: tuple[int, int, int]) -> Image.Image:
    """Fast linear vertical gradient image."""
    grad = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(grad)
    denom = max(1, height - 1)
    for y in range(height):
        t = y / denom
        r = int(top_rgb[0] + (bottom_rgb[0] - top_rgb[0]) * t)
        g = int(top_rgb[1] + (bottom_rgb[1] - top_rgb[1]) * t)
        b = int(top_rgb[2] + (bottom_rgb[2] - top_rgb[2]) * t)
        draw.line([(0, y), (width, y)], fill=(r, g, b, 255))
    return grad


def _diagonal_accent_gradient(size: int) -> Image.Image:
    """Sky-blue to emerald accent ring gradient."""
    base = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(base)
    c1 = (14, 165, 233)   # Sky 500
    c2 = (16, 185, 129)   # Emerald 500
    denom = max(1, 2 * (size - 1))
    for i in range(0, size * 2, 2):
        t = min(1.0, i / denom)
        r = int(c1[0] + (c2[0] - c1[0]) * t)
        g = int(c1[1] + (c2[1] - c1[1]) * t)
        b = int(c1[2] + (c2[2] - c1[2]) * t)
        draw.line([(0, i), (i, 0)], fill=(r, g, b, 255), width=3)
    return base


def _draw_centered_text(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int, int],
) -> None:
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    draw.text((cx - tw / 2 - bbox[0], cy - th / 2 - bbox[1]), text, font=font, fill=fill)


def draw_app_icon(size: int = 128) -> Image.Image:
    """Render the MS Downloader squircle badge: bold 'MS' monogram + download arrow (+ label at large sizes)."""
    canvas = max(512, size * 4)
    img = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))

    # Outer glowing gradient squircle ring
    pad = int(canvas * 0.04)
    radius = int(canvas * 0.23)
    outer_mask = Image.new("L", (canvas, canvas), 0)
    ImageDraw.Draw(outer_mask).rounded_rectangle(
        [pad, pad, canvas - pad, canvas - pad], radius=radius, fill=255
    )
    ring = _diagonal_accent_gradient(canvas)
    img.paste(ring, (0, 0), outer_mask)

    # Inner dark-slate gradient body
    inner_pad = int(canvas * 0.095)
    inner_radius = int(radius * 0.78)
    inner_mask = Image.new("L", (canvas, canvas), 0)
    ImageDraw.Draw(inner_mask).rounded_rectangle(
        [inner_pad, inner_pad, canvas - inner_pad, canvas - inner_pad],
        radius=inner_radius,
        fill=255,
    )
    dark_bg = _vertical_gradient(canvas, canvas, (30, 41, 59), (11, 17, 32))
    img.paste(dark_bg, (0, 0), inner_mask)

    # Soft translucent top highlight sheen (true alpha composite)
    sheen = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    ImageDraw.Draw(sheen).rounded_rectangle(
        [
            inner_pad + int(canvas * 0.06),
            inner_pad + int(canvas * 0.03),
            canvas - inner_pad - int(canvas * 0.06),
            inner_pad + int(canvas * 0.16),
        ],
        radius=int(canvas * 0.06),
        fill=(255, 255, 255, 18),
    )
    img = Image.alpha_composite(img, sheen)

    draw = ImageDraw.Draw(img)
    cx = canvas / 2

    if size >= 96:
        # Large icon (Windows desktop/exe/installer/GitHub): bold 'MS' + crisp arrow + 'DOWNLOADER'
        ms_font = _load_bold_font(int(canvas * 0.29))
        _draw_centered_text(draw, cx + 2, canvas * 0.28 + 3, "MS", ms_font, (0, 0, 0, 110))
        _draw_centered_text(draw, cx, canvas * 0.28, "MS", ms_font, (248, 250, 252, 255))

        # Seamless sky-to-emerald download arrow
        shaft_w = int(canvas * 0.105)
        draw.rounded_rectangle(
            [cx - shaft_w / 2, canvas * 0.445, cx + shaft_w / 2, canvas * 0.575],
            radius=shaft_w / 3,
            fill=(56, 189, 248, 255),
        )
        head_half = canvas * 0.16
        draw.polygon(
            [
                (cx - head_half, canvas * 0.55),
                (cx + head_half, canvas * 0.55),
                (cx, canvas * 0.695),
            ],
            fill=(16, 185, 129, 255),
        )

        # Bottom 'DOWNLOADER' pill bar
        pill_x1 = int(canvas * 0.15)
        pill_x2 = int(canvas * 0.85)
        pill_y1 = int(canvas * 0.735)
        pill_y2 = int(canvas * 0.855)
        draw.rounded_rectangle(
            [pill_x1, pill_y1, pill_x2, pill_y2],
            radius=int((pill_y2 - pill_y1) * 0.48),
            fill=(14, 165, 233, 255),
        )
        sub_font = _load_bold_font(int(canvas * 0.070))
        _draw_centered_text(draw, cx, (pill_y1 + pill_y2) / 2, "DOWNLOADER", sub_font, (255, 255, 255, 255))
    else:
        # Small toolbar/tray icon (16px–64px): ultra-bold 'MS' + bright emerald arrow + tray bar
        ms_font = _load_bold_font(int(canvas * 0.35))
        _draw_centered_text(draw, cx, canvas * 0.30, "MS", ms_font, (248, 250, 252, 255))

        head_half = canvas * 0.24
        shaft_w = canvas * 0.14
        draw.rounded_rectangle(
            [cx - shaft_w / 2, canvas * 0.49, cx + shaft_w / 2, canvas * 0.63],
            radius=shaft_w / 3,
            fill=(56, 189, 248, 255),
        )
        draw.polygon(
            [
                (cx - head_half, canvas * 0.59),
                (cx + head_half, canvas * 0.59),
                (cx, canvas * 0.77),
            ],
            fill=(16, 185, 129, 255),
        )
        bar_w = canvas * 0.56
        bar_h = canvas * 0.072
        bar_y = canvas * 0.81
        draw.rounded_rectangle(
            [cx - bar_w / 2, bar_y, cx + bar_w / 2, bar_y + bar_h],
            radius=bar_h / 2,
            fill=(248, 250, 252, 255),
        )

    return img.resize((size, size), Image.Resampling.LANCZOS)


def draw_banner(width: int = 820, height: int = 210) -> Image.Image:
    """Render a crisp dark horizontal MS Downloader banner for README/GitHub."""
    img = _vertical_gradient(width, height, (15, 23, 42), (11, 17, 32))
    draw = ImageDraw.Draw(img)

    # Subtle cyan border frame
    draw.rounded_rectangle(
        [4, 4, width - 5, height - 5],
        radius=20,
        outline=(56, 189, 248, 130),
        width=2,
    )
    # Soft accent glow strip at bottom
    draw.rounded_rectangle(
        [24, height - 10, width - 24, height - 6],
        radius=2,
        fill=(14, 165, 233, 180),
    )

    icon = draw_app_icon(146)
    img.paste(icon, (38, (height - 146) // 2), icon)

    title_font = _load_bold_font(56)
    sub_font = _load_bold_font(20)
    pill_font = _load_bold_font(13)

    tx = 214
    draw.text((tx, 46), "MS Downloader", font=title_font, fill=(248, 250, 252, 255))
    draw.text(
        (tx + 2, 114),
        "Open-Source Background Video & Music Download Manager",
        font=sub_font,
        fill=(148, 163, 184, 255),
    )

    # Crisp feature pills
    px = tx + 2
    py = 152
    for label, bg in (
        ("ALL BROWSERS", (12, 74, 110, 255)),
        ("4K & MP3", (6, 78, 59, 255)),
        ("NO COOKIES NEEDED", (55, 48, 163, 255)),
        ("MIT LICENSE", (51, 65, 85, 255)),
    ):
        bbox = draw.textbbox((0, 0), label, font=pill_font)
        pw = (bbox[2] - bbox[0]) + 22
        ph = 24
        draw.rounded_rectangle([px, py, px + pw, py + ph], radius=12, fill=bg)
        _draw_centered_text(draw, px + pw / 2, py + ph / 2, label, pill_font, (241, 245, 249, 255))
        px += pw + 10

    return img


def ensure_extension_icons(icons_dir: Path) -> list[Path]:
    """Write 16, 32, 48, and 128 px PNG icons into the given directory."""
    icons_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for dim in (16, 32, 48, 128):
        out = icons_dir / f"icon{dim}.png"
        draw_app_icon(dim).save(out, format="PNG")
        written.append(out)
    return written


def ensure_app_ico(out_path: Path) -> Path:
    """Write a multi-resolution Windows .ico file (proper small + large MS Downloader artwork)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    dims = [16, 24, 32, 48, 64, 128, 256]
    frames = [draw_app_icon(d) for d in dims]
    frames[-1].save(
        out_path,
        format="ICO",
        sizes=[(d, d) for d in dims],
        append_images=frames[:-1],
    )
    return out_path


def generate_brand_assets(assets_dir: Path) -> None:
    """Write icons and GitHub README banner into assets/."""
    assets_dir.mkdir(parents=True, exist_ok=True)
    ensure_app_ico(assets_dir / "msdownloader.ico")
    draw_app_icon(256).save(assets_dir / "msdownloader-icon.png", format="PNG")
    draw_banner().save(assets_dir / "msdownloader-banner.png", format="PNG")


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    generate_brand_assets(root / "assets")
    ensure_extension_icons(root / "extension" / "icons")
    ensure_extension_icons(root / "extension-firefox" / "icons")
    print("Generated MS Downloader brand assets & extension icons.")
