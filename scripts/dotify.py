#!/usr/bin/env python3
"""
dotify.py - turn a photo into a dot-matrix SVG portrait.

Reads a photo, samples it down to a grid, and writes an SVG where every cell
is a dot whose size tracks how bright that patch of the photo was.

Only dependency: Pillow.  Everything else is the standard library, on purpose -
the GitHub Actions runners can then execute this without a requirements step.

Examples
--------
    # the colour version that works on both GitHub themes (one file)
    python scripts/dotify.py me.png -o assets/portrait \
        --cols 100 --equalize --detail 0.5 --color

    # green monochrome, matching the contribution graph (-dark / -light pair)
    python scripts/dotify.py me.png -o assets/portrait \
        --cols 88 --equalize --detail 0.5 --animate

    # literal 0s and 1s
    python scripts/dotify.py me.png -o assets/portrait \
        --mode binary --cols 62 --equalize --detail 0.5
"""
import argparse
import sys
import xml.sax.saxutils as sx

try:
    from PIL import Image, ImageOps, ImageFilter
except ImportError:
    sys.exit("dotify needs Pillow:  pip install pillow")

ACCENT = "#39d353"          # the brightest green in the contribution graph
ACCENT_LIGHT = "#2da44e"    # a touch darker, so it holds up on a white page
CELL = 12                   # svg units per grid cell
ASCII_RAMP = " .:-=+*#%@"   # dark -> light


# --------------------------------------------------------------------------- #
# loading / preparing the photo
# --------------------------------------------------------------------------- #
def load_image(path):
    """Open, apply EXIF rotation, keep any alpha channel as a subject mask."""
    img = Image.open(path)
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info:
        img = img.convert("RGBA")
    else:
        img = img.convert("RGB")
    return img


def square_crop(img, focus):
    """Crop to 1:1 around a focus point given as 'x,y' in 0..1."""
    w, h = img.size
    side = min(w, h)
    try:
        fx, fy = (float(v) for v in focus.split(","))
    except Exception:
        fx, fy = 0.5, 0.5
    cx, cy = fx * w, fy * h
    left = int(max(0, min(w - side, cx - side / 2)))
    top = int(max(0, min(h - side, cy - side / 2)))
    return img.crop((left, top, left + side, top + side))


def to_grid(img, cols):
    """Resize so the image is `cols` cells wide, preserving aspect ratio."""
    w, h = img.size
    rows = max(1, round(cols * h / w))
    return img.resize((cols, rows), Image.LANCZOS), cols, rows


def luminance(rgb_img):
    return rgb_img.convert("L")


def apply_detail(lum, amount):
    """Add local structure (cheekbones, nose bridge, jaw) back on top."""
    if amount <= 0:
        return lum
    blurred = lum.filter(ImageFilter.GaussianBlur(radius=1.2))
    lp = lum.load()
    bp = blurred.load()
    out = lum.copy()
    op = out.load()
    w, h = lum.size
    for y in range(h):
        for x in range(w):
            hi = lp[x, y] - bp[x, y]           # high-frequency component
            v = lp[x, y] + amount * hi
            op[x, y] = 0 if v < 0 else 255 if v > 255 else int(v)
    return out


# --------------------------------------------------------------------------- #
# svg helpers
# --------------------------------------------------------------------------- #
def feather(nx, ny):
    """Circular feathered falloff, 1.0 at centre -> 0.0 past the edge."""
    import math
    d = math.hypot(nx - 0.5, ny - 0.5) * 2.0   # 0 at centre, 1 at edge
    if d <= 0.82:
        return 1.0
    if d >= 1.0:
        return 0.0
    return (1.0 - d) / (1.0 - 0.82)


def cell_values(lum, alpha, cols, rows, invert, circle):
    """Yield (col, row, brightness0..1, mask0..1) for every cell."""
    lp = lum.load()
    ap = alpha.load() if alpha is not None else None
    for r in range(rows):
        for c in range(cols):
            b = lp[c, r] / 255.0
            if invert:
                b = 1.0 - b
            m = 1.0
            if ap is not None:
                m = ap[c, r] / 255.0
            if circle:
                m *= feather((c + 0.5) / cols, (r + 0.5) / rows)
            yield c, r, b, m


# --------------------------------------------------------------------------- #
# renderers
# --------------------------------------------------------------------------- #
def svg_header(width, height, style=""):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'role="img" aria-label="dot-matrix portrait">'
        f'{style}'
    )


def reveal_style(rows, args):
    """CSS that makes rows fade in one after another on load."""
    fade = args.reveal_fade
    total = args.reveal_time
    step = total / max(1, rows)
    css = [f'@keyframes dotrow{{from{{opacity:0}}to{{opacity:1}}}}']
    css.append(f'.row{{opacity:0;animation:dotrow {fade}s ease forwards}}')
    for r in range(rows):
        idx = (rows - 1 - r) if args.reveal_dir == "up" else r
        css.append(f'.r{r}{{animation-delay:{idx * step:.3f}s}}')
    return "<style>" + "".join(css) + "</style>"


def animate_style():
    """A slow shimmer sweeping across the columns."""
    return (
        "<style>"
        "@keyframes dotshim{0%,100%{opacity:.78}50%{opacity:1}}"
        ".dot{animation:dotshim 3.2s ease-in-out infinite}"
        "</style>"
    )


def render_dots(img, lum, alpha, cols, rows, args, fill, bg=None):
    width, height = cols * CELL, rows * CELL
    maxr = CELL * 0.52
    parts = []
    styles = ""
    if args.reveal:
        styles += reveal_style(rows, args)
    if args.animate:
        styles += animate_style()
    parts.append(svg_header(width, height, styles))
    if bg:
        parts.append(f'<rect width="{width}" height="{height}" fill="{bg}"/>')

    rgb = img.convert("RGB")
    rp = rgb.load()
    # group dots by row so the reveal animation can target whole rows
    current_row, open_row = -1, False
    for c, r, b, m in cell_values(lum, alpha, cols, rows, args.invert, args.circle):
        if r != current_row:
            if open_row:
                parts.append("</g>")
            cls = f'row r{r}' if args.reveal else ''
            parts.append(f'<g class="{cls}">' if cls else '<g>')
            open_row, current_row = True, r
        radius = maxr * b * m
        if radius < 0.35:
            continue
        cx = c * CELL + CELL / 2
        cy = r * CELL + CELL / 2
        if args.color:
            cr, cg, cb = rp[c, r]
            col = f'#{cr:02x}{cg:02x}{cb:02x}'
        else:
            col = fill
        dcls = ' class="dot"' if args.animate else ''
        parts.append(f'<circle{dcls} cx="{cx:.1f}" cy="{cy:.1f}" r="{radius:.2f}" fill="{col}"/>')
    if open_row:
        parts.append("</g>")
    parts.append("</svg>")
    return "".join(parts)


def render_chars(img, lum, alpha, cols, rows, args, fill, bg=None, binary=False):
    """0/1 (binary) grid as an SVG of monospace glyphs."""
    width, height = cols * CELL, rows * CELL
    parts = [svg_header(width, height)]
    if bg:
        parts.append(f'<rect width="{width}" height="{height}" fill="{bg}"/>')
    parts.append(
        f'<g font-family="JetBrains Mono, Consolas, monospace" '
        f'font-size="{CELL}" text-anchor="middle">'
    )
    for c, r, b, m in cell_values(lum, alpha, cols, rows, args.invert, args.circle):
        if m < 0.35:
            continue
        glyph = ("1" if b > 0.5 else "0") if binary else ASCII_RAMP[
            min(len(ASCII_RAMP) - 1, int(b * (len(ASCII_RAMP) - 1)))
        ]
        if glyph == " ":
            continue
        op = 0.35 + 0.65 * b
        x = c * CELL + CELL / 2
        y = r * CELL + CELL * 0.82
        parts.append(
            f'<text x="{x:.0f}" y="{y:.0f}" fill="{fill}" '
            f'fill-opacity="{op:.2f}">{glyph}</text>'
        )
    parts.append("</g></svg>")
    return "".join(parts)


def render_text(lum, alpha, cols, rows, args, braille=False):
    """ascii / braille art you paste into a fenced code block (.txt)."""
    lp = lum.load()
    ap = alpha.load() if alpha is not None else None
    lines = []
    if braille:
        # 2 cols x 4 rows of samples per braille cell
        dot_bits = [(0, 0, 0x01), (0, 1, 0x02), (0, 2, 0x04), (1, 0, 0x08),
                    (1, 1, 0x10), (1, 2, 0x20), (0, 3, 0x40), (1, 3, 0x80)]
        for r in range(0, rows - 3, 4):
            line = []
            for c in range(0, cols - 1, 2):
                bits = 0
                for dx, dy, bit in dot_bits:
                    xx, yy = c + dx, r + dy
                    if xx >= cols or yy >= rows:
                        continue
                    b = lp[xx, yy] / 255.0
                    if args.invert:
                        b = 1.0 - b
                    if b > 0.5:
                        bits |= bit
                line.append(chr(0x2800 + bits))
            lines.append("".join(line))
    else:
        for r in range(rows):
            line = []
            for c in range(cols):
                b = lp[c, r] / 255.0
                if args.invert:
                    b = 1.0 - b
                if ap is not None and ap[c, r] < 90:
                    line.append(" ")
                    continue
                line.append(ASCII_RAMP[min(len(ASCII_RAMP) - 1,
                                           int(b * (len(ASCII_RAMP) - 1)))])
            lines.append("".join(line).rstrip())
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def build(args):
    img = load_image(args.input)
    if args.square:
        img = square_crop(img, args.focus)

    alpha = None
    if img.mode == "RGBA":
        alpha = img.split()[-1]

    grid, cols, rows = to_grid(img, args.cols)
    if alpha is not None:
        alpha = alpha.resize((cols, rows), Image.LANCZOS)

    lum = luminance(grid)
    if args.equalize:
        lum = ImageOps.equalize(lum)
    lum = apply_detail(lum, args.detail)

    out = args.output
    written = []

    # ----- text modes write a single .txt -------------------------------- #
    if args.mode in ("ascii", "braille"):
        txt = render_text(lum, alpha, cols, rows, args, braille=(args.mode == "braille"))
        path = f"{out}.txt"
        with open(path, "w", encoding="utf-8") as f:
            f.write(txt)
        written.append(path)
        return written

    # ----- colour mode: one file for both themes ------------------------- #
    if args.color and args.mode == "dots":
        svg = render_dots(grid, lum, alpha, cols, rows, args, ACCENT, bg=None)
        path = f"{out}.svg"
        with open(path, "w", encoding="utf-8") as f:
            f.write(svg)
        written.append(path)
        return written

    # ----- otherwise a dark / light monochrome pair ---------------------- #
    renderer = render_chars if args.mode == "binary" else render_dots
    for theme, fill in (("dark", ACCENT), ("light", ACCENT_LIGHT)):
        if args.mode == "binary":
            svg = render_chars(grid, lum, alpha, cols, rows, args, fill,
                               bg=None, binary=True)
        else:
            svg = render_dots(grid, lum, alpha, cols, rows, args, fill, bg=None)
        path = f"{out}-{theme}.svg"
        with open(path, "w", encoding="utf-8") as f:
            f.write(svg)
        written.append(path)
    return written


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Turn a photo into a dot-matrix SVG portrait.")
    p.add_argument("input", help="source photo (png with transparency works best)")
    p.add_argument("-o", "--output", default="assets/portrait",
                   help="output path prefix (default: assets/portrait)")
    p.add_argument("--cols", type=int, default=88,
                   help="dots across - the quality/size dial (default 88)")
    p.add_argument("--equalize", action="store_true",
                   help="stretch tones against the subject's histogram (leave it on)")
    p.add_argument("--detail", type=float, default=0.0,
                   help="add local structure back, 0..~1.0 (0.5 is the sweet spot)")
    p.add_argument("--color", action="store_true",
                   help="keep each dot's original colour -> one file for both themes")
    p.add_argument("--animate", action="store_true", help="slow shimmer across columns")
    p.add_argument("--circle", action="store_true", help="feathered circular mask")
    p.add_argument("--square", action="store_true", help="crop to 1:1")
    p.add_argument("--focus", default="0.5,0.5",
                   help="focus point for --square as x,y in 0..1 (e.g. 0.55,0.45)")
    p.add_argument("--invert", action="store_true",
                   help="for a dark subject on a light background")
    p.add_argument("--mode", choices=["dots", "binary", "ascii", "braille"],
                   default="dots", help="dots (default), binary, ascii or braille")
    p.add_argument("--reveal", action="store_true", help="draw row by row on load")
    p.add_argument("--reveal-time", type=float, default=2.5, help="full sweep seconds")
    p.add_argument("--reveal-fade", type=float, default=0.45, help="single-row seconds")
    p.add_argument("--reveal-dir", choices=["down", "up"], default="down",
                   help="sweep direction")
    return p.parse_args(argv)


if __name__ == "__main__":
    args = parse_args()
    files = build(args)
    for f in files:
        print("wrote", f)
