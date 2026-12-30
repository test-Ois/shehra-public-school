#!/usr/bin/env python3
"""Optimize Shehra Public School photographs and generate brand/social icons.

Uses Pillow 13+ (with native WebP, AVIF, and libjpeg-turbo encoders) to:
1. Strip EXIF/ICC/JFIF bloat and apply exif_transpose() orientation normalization.
2. Crop the clean top morning-assembly banner out of the raw S10 collage.
3. Resize curated school photos into responsive AVIF, WebP, and progressive JPEG sets.
4. Render public/images/branding/shehra-crest.svg via headless Chrome (with Pillow
   fallback) to crisp PNG favicon/app icons (32, 180, 192, 512).
5. Build a clean editorial 1200x630 og-image.jpg from the courtyard signboard photo.

Run from the repository root:
    python3 scripts/optimize_images.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageFont, ImageOps


ROOT = Path(__file__).resolve().parent.parent
IMG_ROOT = ROOT / "public" / "images"
BRAND_DIR = IMG_ROOT / "branding"
CREST_SVG = BRAND_DIR / "shehra-crest.svg"

NAVY = (22, 43, 64)
PAPER = (250, 248, 244)
BRASS = (201, 154, 59)
BRASS_SOFT = (227, 197, 126)
BRICK = (140, 59, 43)


@dataclass(frozen=True)
class PhotoSpec:
    source_prefix: str
    out_dir: str
    slug: str
    widths: tuple[int, ...]
    avif_q: dict[int, int]
    webp_q: dict[int, int]
    jpg_q: dict[int, int]
    crop_box: Optional[tuple[int, int, int, int]] = None


# Curated set of 9 genuine school photographs.
# Retired:
# - S01 (21-59-48): noisy promotional CCTV-clipart flyer
# - raw S10 (22-02-50): 1.34 MB 10-panel dark-bordered collage (only its clean
#   top 1079x718 formal assembly frame is extracted below).
SPECS: tuple[PhotoSpec, ...] = (
    # Hero LCP photo (S08, elevated courtyard assembly, 1079x783)
    # Tuned to meet strict mobile budget: <=45 KB AVIF / <=65 KB WebP at 480w and 800w.
    PhotoSpec(
        source_prefix="Screenshot_2026-12-29-22-02-11-77_",
        out_dir="campus",
        slug="morning-assembly",
        widths=(480, 800, 1079),
        avif_q={480: 46, 800: 44, 1079: 48},
        webp_q={480: 68, 800: 45, 1079: 66},
        jpg_q={480: 74, 800: 72, 1079: 74},
    ),
    # About photo (S07, morning PT courtyard with school signboard, 1080x788)
    PhotoSpec(
        source_prefix="Screenshot_2026-12-29-22-01-50-36_",
        out_dir="campus",
        slug="morning-pt-courtyard",
        widths=(480, 800, 1080),
        avif_q={480: 48, 800: 46, 1080: 50},
        webp_q={480: 72, 800: 68, 1080: 72},
        jpg_q={480: 76, 800: 74, 1080: 76},
    ),
    # Gallery 4:3 — S03 (handprint tree activity, 1080x795)
    PhotoSpec(
        source_prefix="Screenshot_2026-12-29-22-00-23-99_",
        out_dir="classrooms",
        slug="handprint-tree-activity",
        widths=(480, 800),
        avif_q={480: 52, 800: 52},
        webp_q={480: 74, 800: 74},
        jpg_q={480: 76, 800: 76},
    ),
    # Gallery 4:3 — S04 (World Environment Day, 1080x796)
    PhotoSpec(
        source_prefix="Screenshot_2026-12-29-22-00-47-41_",
        out_dir="events",
        slug="world-environment-day",
        widths=(480, 800),
        avif_q={480: 48, 800: 48},
        webp_q={480: 72, 800: 70},
        jpg_q={480: 76, 800: 74},
    ),
    # Gallery 4:3 — S05 (cricket medals and trophies on stage, 1080x769)
    PhotoSpec(
        source_prefix="Screenshot_2026-12-29-22-01-07-01_",
        out_dir="achievements",
        slug="cricket-medals-stage",
        widths=(480, 800),
        avif_q={480: 48, 800: 48},
        webp_q={480: 70, 800: 68},
        jpg_q={480: 76, 800: 74},
    ),
    # Gallery 4:3 — S10 top clean tile (formal morning assembly, 1079x718 above dark rule at y=720)
    PhotoSpec(
        source_prefix="Screenshot_2026-12-29-22-02-50-98_",
        out_dir="campus",
        slug="formal-assembly",
        widths=(480, 800),
        avif_q={480: 46, 800: 46},
        webp_q={480: 68, 800: 66},
        jpg_q={480: 74, 800: 72},
        crop_box=(0, 0, 1079, 718),
    ),
    # Panorama — S02 (poster presentation at gate, 1080x472, 2.29:1)
    PhotoSpec(
        source_prefix="Screenshot_2026-12-29-22-00-06-97_",
        out_dir="events",
        slug="poster-presentation-gate",
        widths=(480, 800, 1080),
        avif_q={480: 50, 800: 48, 1080: 50},
        webp_q={480: 72, 800: 70, 1080: 72},
        jpg_q={480: 76, 800: 74, 1080: 76},
    ),
    # Panorama — S09 (prize distribution ceremony, 1080x463, 2.33:1)
    PhotoSpec(
        source_prefix="Screenshot_2026-12-29-22-02-29-42_",
        out_dir="achievements",
        slug="prize-distribution",
        widths=(480, 800, 1080),
        avif_q={480: 50, 800: 48, 1080: 50},
        webp_q={480: 72, 800: 70, 1080: 72},
        jpg_q={480: 76, 800: 74, 1080: 76},
    ),
    # Panorama — S06 (stage observance, 1080x475 after trimming 4px top dark strip, 2.27:1)
    PhotoSpec(
        source_prefix="Screenshot_2026-12-29-22-01-25-06_",
        out_dir="events",
        slug="stage-observance",
        widths=(480, 800, 1080),
        avif_q={480: 50, 800: 48, 1080: 50},
        webp_q={480: 72, 800: 70, 1080: 72},
        jpg_q={480: 76, 800: 74, 1080: 76},
        crop_box=(0, 4, 1080, 479),
    ),
)


def find_source(prefix: str) -> Path:
    matches = sorted(IMG_ROOT.glob(f"{prefix}*.jpg"))
    if not matches:
        raise FileNotFoundError(f"Missing source screenshot matching {prefix}*.jpg in {IMG_ROOT}")
    return matches[0]


def strip_and_load(path: Path, crop_box: Optional[tuple[int, int, int, int]]) -> Image.Image:
    with Image.open(path) as raw:
        im = ImageOps.exif_transpose(raw).convert("RGB")
        if crop_box is not None:
            im = im.crop(crop_box)
        # Copy pixels into a brand-new image so zero EXIF/ICC/JFIF metadata remains.
        clean = Image.new("RGB", im.size)
        clean.paste(im)
        return clean


def save_variant(img: Image.Image, target: Path, fmt: str, quality: int) -> int:
    if fmt == "avif":
        img.save(target, format="AVIF", quality=quality, speed=6)
    elif fmt == "webp":
        img.save(target, format="WEBP", quality=quality, method=6)
    elif fmt == "jpg":
        img.save(
            target,
            format="JPEG",
            quality=quality,
            progressive=True,
            optimize=True,
            subsampling="4:2:0",
        )
    else:
        raise ValueError(f"Unsupported format: {fmt}")
    return target.stat().st_size


def find_chrome() -> Optional[str]:
    for candidate in ("google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(candidate)
        if found:
            return found
    return None


def render_crest_png(size: int = 512) -> Image.Image:
    """Render shehra-crest.svg crisply at `size`x`size` using headless Chrome."""
    chrome = find_chrome()
    if chrome and CREST_SVG.exists():
        with tempfile.TemporaryDirectory(prefix="sps_crest_") as tmp:
            tmp_dir = Path(tmp)
            html_path = tmp_dir / "crest.html"
            out_png = tmp_dir / "crest.png"
            svg_markup = CREST_SVG.read_text(encoding="utf-8")
            # Embed SVG inline inside a clean full-bleed square canvas.
            html = (
                "<!doctype html><html><head><meta charset='utf-8'>"
                "<style>html,body{margin:0;padding:0;width:100%;height:100%;"
                "background:transparent;overflow:hidden;display:flex;align-items:center;"
                "justify-content:center}svg{width:100%;height:100%;display:block}</style>"
                f"</head><body>{svg_markup}</body></html>"
            )
            html_path.write_text(html, encoding="utf-8")
            cmd = [
                chrome,
                "--headless=new",
                "--no-sandbox",
                "--disable-gpu",
                "--hide-scrollbars",
                "--default-background-color=00000000",
                f"--window-size={size},{size}",
                f"--screenshot={out_png}",
                html_path.as_uri(),
            ]
            try:
                subprocess.run(
                    cmd,
                    check=True,
                    timeout=30,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                with Image.open(out_png) as rendered:
                    rgba = rendered.convert("RGBA")
                    out = Image.new("RGBA", rgba.size)
                    out.paste(rgba)
                    return out
            except (subprocess.SubprocessError, OSError) as exc:
                print(f"WARN: Chrome SVG render failed ({exc}); using Pillow fallback.", file=sys.stderr)

    # Fallback: clean geometric Pillow crest if Chrome is unavailable.
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    m = round(size * 0.03)
    draw.ellipse((m, m, size - m, size - m), fill=PAPER, outline=BRASS, width=max(2, round(size * 0.025)))
    m2 = round(size * 0.08)
    draw.ellipse((m2, m2, size - m2, size - m2), fill=NAVY, outline=BRASS, width=max(1, round(size * 0.01)))
    font = load_font(bold=True, size=round(size * 0.24))
    draw.text((size // 2, size // 2), "SPS", fill=(255, 255, 255), font=font, anchor="mm")
    return im


def load_font(bold: bool, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoSerif-Bold.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        ]
    )
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def generate_icons(crest_512: Image.Image) -> list[tuple[str, int]]:
    results: list[tuple[str, int]] = []
    BRAND_DIR.mkdir(parents=True, exist_ok=True)

    # 32x32 favicon (transparent background for crisp browser tabs)
    fav32 = crest_512.resize((32, 32), Image.Resampling.LANCZOS)
    fav_path = BRAND_DIR / "favicon-32.png"
    fav32.save(fav_path, format="PNG", optimize=True)
    results.append((str(fav_path.relative_to(ROOT)), fav_path.stat().st_size))

    # Solid navy app/touch icons with safe inner padding (10% margin for maskable crop).
    for name, size, pad_ratio in (
        ("apple-touch-icon.png", 180, 0.09),
        ("icon-192.png", 192, 0.10),
        ("icon-512.png", 512, 0.10),
    ):
        canvas = Image.new("RGB", (size, size), NAVY)
        inner = round(size * (1.0 - 2 * pad_ratio))
        resized = crest_512.resize((inner, inner), Image.Resampling.LANCZOS)
        offset = (size - inner) // 2
        canvas.paste(resized, (offset, offset), resized)
        out = BRAND_DIR / name
        canvas.save(out, format="PNG", optimize=True)
        results.append((str(out.relative_to(ROOT)), out.stat().st_size))

    return results


def generate_og_image(og_clean: Image.Image, crest_512: Image.Image) -> tuple[str, int]:
    """Generate a clean 1200x630 editorial Open Graph card using verified facts."""
    w, h = 1200, 630
    card = Image.new("RGB", (w, h), NAVY)
    draw = ImageDraw.Draw(card)

    # Brick accent strip across the very top edge
    draw.rectangle((0, 0, w, 6), fill=BRICK)

    # Right side: real courtyard PT photograph showing full unobstructed school signboard
    photo_x = 560
    photo_w = w - photo_x
    photo_h = h - 6
    fitted = ImageOps.fit(
        og_clean,
        (photo_w, photo_h),
        method=Image.Resampling.LANCZOS,
        centering=(0.76, 0.35),
    )
    card.paste(fitted, (photo_x, 6))

    # Crisp brass vertical separator rule between panel and photo
    draw.rectangle((photo_x - 3, 6, photo_x, h), fill=BRASS)

    # Left panel: heritage crest + verified school identity
    crest_size = 96
    crest_small = crest_512.resize((crest_size, crest_size), Image.Resampling.LANCZOS)
    card.paste(crest_small, (56, 56), crest_small)

    f_kicker = load_font(bold=False, size=18)
    f_title = load_font(bold=True, size=50)
    f_motto = load_font(bold=False, size=24)
    f_meta = load_font(bold=False, size=21)

    draw.text((56, 186), "NAKARDEI, SUGAULI · EAST CHAMPARAN", fill=BRASS_SOFT, font=f_kicker)
    draw.text((56, 226), "Shehra Public\nSchool", fill=(255, 255, 255), font=f_title, spacing=8)
    draw.line((56, 368, 176, 368), fill=BRASS, width=3)
    draw.text((56, 392), "Come to Learn, Go to Serve", fill=BRASS_SOFT, font=f_motto)
    draw.text(
        (56, 452),
        "Co-educational, English-medium\nNursery to Class VIII · Hostel option",
        fill=(226, 222, 212),
        font=f_meta,
        spacing=8,
    )
    draw.text((56, 558), "Bihar – 845431  ·  082280 08442", fill=(208, 202, 188), font=f_kicker)

    out_path = BRAND_DIR / "og-image.jpg"
    card.save(out_path, format="JPEG", quality=82, progressive=True, optimize=True, subsampling="4:2:0")
    return str(out_path.relative_to(ROOT)), out_path.stat().st_size


def main() -> int:
    print("Pillow image optimization pipeline — Shehra Public School")
    print("=" * 68)

    # Check required encoders
    from PIL import features

    for codec in ("webp", "avif", "jpg"):
        if not features.check(codec):
            print(f"ERROR: Pillow codec '{codec}' is unavailable.", file=sys.stderr)
            return 1

    og_clean: Optional[Image.Image] = None
    total_by_fmt = {"avif": 0, "webp": 0, "jpg": 0}
    total_480_avif = 0
    total_480_webp = 0

    for spec in SPECS:
        src = find_source(spec.source_prefix)
        clean = strip_and_load(src, spec.crop_box)
        if spec.slug == "morning-pt-courtyard":
            og_clean = clean

        out_dir = IMG_ROOT / spec.out_dir
        out_dir.mkdir(parents=True, exist_ok=True)
        orig_w, orig_h = clean.size
        print(f"\n[{spec.out_dir}/{spec.slug}] src={src.stat().st_size:,} B  clean={orig_w}x{orig_h}")

        for width in spec.widths:
            if width >= orig_w:
                resized = clean
                actual_w, actual_h = orig_w, orig_h
            else:
                new_h = round(orig_h * (width / orig_w))
                resized = clean.resize((width, new_h), Image.Resampling.LANCZOS)
                actual_w, actual_h = width, new_h

            avif_sz = save_variant(resized, out_dir / f"{spec.slug}-{width}.avif", "avif", spec.avif_q[width])
            webp_sz = save_variant(resized, out_dir / f"{spec.slug}-{width}.webp", "webp", spec.webp_q[width])
            jpg_sz = save_variant(resized, out_dir / f"{spec.slug}-{width}.jpg", "jpg", spec.jpg_q[width])

            total_by_fmt["avif"] += avif_sz
            total_by_fmt["webp"] += webp_sz
            total_by_fmt["jpg"] += jpg_sz
            if width == 480:
                total_480_avif += avif_sz
                total_480_webp += webp_sz

            print(
                f"  {actual_w:>4}x{actual_h:<4}  "
                f"AVIF={avif_sz:>6,} B (q{spec.avif_q[width]})  "
                f"WebP={webp_sz:>6,} B (q{spec.webp_q[width]})  "
                f"JPG={jpg_sz:>6,} B (q{spec.jpg_q[width]})"
            )

    print("\n[branding icons]")
    crest_512 = render_crest_png(512)
    for rel, sz in generate_icons(crest_512):
        print(f"  {rel:<46} {sz:>7,} B")

    assert og_clean is not None
    og_rel, og_sz = generate_og_image(og_clean, crest_512)
    print(f"  {og_rel:<46} {og_sz:>7,} B")

    print("\n" + "=" * 68)
    print(f"All generated 480w total  — AVIF: {total_480_avif:,} B | WebP: {total_480_webp:,} B")
    print(
        f"All widths combined       — AVIF: {total_by_fmt['avif']:,} B | "
        f"WebP: {total_by_fmt['webp']:,} B | JPG: {total_by_fmt['jpg']:,} B"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
