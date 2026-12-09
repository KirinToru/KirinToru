import argparse
from pathlib import Path
import sys
from PIL import Image
from lxml import etree

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_IMAGE = REPO_ROOT / "assets" / "jumpprep_r.png"

SVG_NS = "http://www.w3.org/2000/svg"
XML_NS = "http://www.w3.org/XML/1998/namespace"

BOX_X = 20
BOX_Y = 28
BOX_W = 336
BOX_H = 434

ASCII_DARK_RAMP = ":+=*%#@"
ASCII_LIGHT_RAMP = "@#%*+=:"


def crop_alpha(img: Image.Image) -> Image.Image:
    rgba = img.convert("RGBA")
    alpha_bbox = rgba.getchannel("A").getbbox()
    return rgba.crop(alpha_bbox) if alpha_bbox else rgba


def adjust_color(r: int, g: int, b: int, is_dark: bool) -> str:
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    if is_dark and lum < 55:
        delta = int(round((55.0 - lum) * 0.85))
        r = min(255, r + delta)
        g = min(255, g + delta)
        b = min(255, b + int(round(delta * 1.1)))
    elif not is_dark and lum > 205:
        scale = 1.0 - ((lum - 205.0) / 50.0) * 0.22
        r = int(round(r * scale))
        g = int(round(g * scale))
        b = int(round(b * scale))
    return f"#{r:02x}{g:02x}{b:02x}"


def build_colored_ascii(img: Image.Image, is_dark: bool) -> etree._Element:
    font_size = 13
    char_w = 7.8
    line_h = 16

    target_h = 26
    aspect = img.width / max(1, img.height)
    target_w = min(41, max(16, int(round(target_h * aspect * (line_h / char_w)))))
    resized = img.resize((target_w, target_h), Image.Resampling.NEAREST)

    x_offset = int(round(BOX_X + max(0.0, (BOX_W - target_w * char_w) / 2.0)))
    y_start = int(round(BOX_Y + max(0.0, (BOX_H - target_h * line_h) / 2.0) + font_size))
    ramp = ASCII_DARK_RAMP if is_dark else ASCII_LIGHT_RAMP

    text_el = etree.Element(
        f"{{{SVG_NS}}}text",
        id="ascii_art",
        x=str(x_offset),
        y=str(y_start),
        **{
            "class": "art",
            "font-size": f"{font_size}px",
            f"{{{XML_NS}}}space": "preserve",
        },
    )

    for row in range(target_h):
        runs: list[tuple[str | None, str]] = []
        run_color: str | None = None
        run_chars: list[str] = []

        for col in range(target_w):
            r, g, b, a = resized.getpixel((col, row))
            if a < 100:
                color = None
                ch = " "
            else:
                lum = int(0.299 * r + 0.587 * g + 0.114 * b)
                ch = ramp[lum * (len(ramp) - 1) // 255]
                color = adjust_color(r, g, b, is_dark)

            if color == run_color:
                run_chars.append(ch)
            else:
                if run_chars:
                    runs.append((run_color, "".join(run_chars)))
                run_color = color
                run_chars = [ch]

        if run_chars and run_color is not None:
            runs.append((run_color, "".join(run_chars)))

        if not runs:
            continue

        y = y_start + row * line_h
        for idx, (color, text) in enumerate(runs):
            attrs = {"x": str(x_offset), "y": str(y)} if idx == 0 else {}
            if color is not None:
                attrs["fill"] = color
            span = etree.SubElement(text_el, f"{{{SVG_NS}}}tspan", **attrs)
            span.text = text

    return text_el


def build_colored_pixels(img: Image.Image, max_grid: int = 36) -> etree._Element:
    w, h = img.size
    if max(w, h) > max_grid:
        scale = max_grid / max(w, h)
        w = max(1, int(round(w * scale)))
        h = max(1, int(round(h * scale)))
        img = img.resize((w, h), Image.Resampling.NEAREST)

    px = max(1, min(BOX_W // w, BOX_H // h))
    art_w = w * px
    art_h = h * px
    x_offset = BOX_X + (BOX_W - art_w) // 2
    y_offset = BOX_Y + (BOX_H - art_h) // 2

    group_el = etree.Element(
        f"{{{SVG_NS}}}g",
        id="ascii_art",
        **{"shape-rendering": "crispEdges"},
    )

    for row in range(h):
        col = 0
        while col < w:
            r, g, b, a = img.getpixel((col, row))
            if a < 100:
                col += 1
                continue

            color = f"#{r:02x}{g:02x}{b:02x}"
            run_len = 1
            while col + run_len < w:
                nr, ng, nb, na = img.getpixel((col + run_len, row))
                if na < 100 or (nr, ng, nb) != (r, g, b):
                    break
                run_len += 1

            etree.SubElement(
                group_el,
                f"{{{SVG_NS}}}rect",
                x=str(x_offset + col * px),
                y=str(y_offset + row * px),
                width=str(run_len * px),
                height=str(px),
                fill=color,
            )
            col += run_len

    return group_el


def inject_into_svg(svg_path: Path, img: Image.Image, style: str, is_dark: bool) -> None:
    parser = etree.XMLParser(remove_blank_text=False)
    tree = etree.parse(str(svg_path), parser)
    root = tree.getroot()

    old_el = root.find(".//*[@id='ascii_art']")
    if old_el is None:
        raise RuntimeError(f"Element with id='ascii_art' not found in {svg_path}")

    if style == "pixels":
        new_el = build_colored_pixels(img)
    else:
        new_el = build_colored_ascii(img, is_dark=is_dark)

    parent = old_el.getparent()
    idx = parent.index(old_el)
    new_el.tail = old_el.tail
    parent.remove(old_el)
    parent.insert(idx, new_el)

    tree.write(str(svg_path), encoding="utf-8", xml_declaration=True)


def resolve_image_path(raw_path: str) -> Path:
    candidate = Path(raw_path)
    if candidate.is_file():
        return candidate
    repo_candidate = REPO_ROOT / raw_path
    if repo_candidate.is_file():
        return repo_candidate
    return candidate


def main() -> None:
    arg_parser = argparse.ArgumentParser(
        description="Inject pixel art or colored ASCII art into dark_mode.svg and light_mode.svg."
    )
    arg_parser.add_argument(
        "image",
        nargs="?",
        default=str(DEFAULT_IMAGE),
        help="Path to source sprite/image (default: assets/jumpprep_r.png)",
    )
    arg_parser.add_argument(
        "--style",
        choices=("pixels", "ascii"),
        default="pixels",
        help="Render mode: 'pixels' for crisp SVG pixel art (default), 'ascii' for terminal chars",
    )
    args = arg_parser.parse_args()

    image_path = resolve_image_path(args.image)
    try:
        source_img = crop_alpha(Image.open(image_path))
    except OSError as exc:
        print(f"Cannot open image '{image_path}': {exc}", file=sys.stderr)
        sys.exit(1)

    dark_svg = REPO_ROOT / "dark_mode.svg"
    light_svg = REPO_ROOT / "light_mode.svg"

    inject_into_svg(dark_svg, source_img, style=args.style, is_dark=True)
    inject_into_svg(light_svg, source_img, style=args.style, is_dark=False)
    print(f"Updated {dark_svg.name} and {light_svg.name} using '{args.style}' style from {image_path}.")


if __name__ == "__main__":
    main()
