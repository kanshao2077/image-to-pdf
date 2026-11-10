#!/usr/bin/env python3
"""Lossless image-to-PDF conversion with viewer-safe and smart-split modes."""

import argparse
import json
import math
import sys
import tempfile
from pathlib import Path

import img2pdf
import numpy as np
import pikepdf
from PIL import Image

Image.MAX_IMAGE_PIXELS = None
MAX_COMPAT_PAGE_PT = 14000
LOSSLESS_FILTERS = {"/FlateDecode", "/DCTDecode"}


def parse_args():
    parser = argparse.ArgumentParser(
        description="Convert an image to lossless PDF, with optional smart pagination."
    )
    parser.add_argument("input", type=Path, help="Input PNG, JPEG, or other Pillow-readable image")
    parser.add_argument("-o", "--output", type=Path, required=True, help="Output PDF path")
    parser.add_argument(
        "--mode",
        choices=("compat", "single", "split"),
        default="compat",
        help="compat: viewer-safe one page; single: source/default DPI; split: smart pagination",
    )
    parser.add_argument("--dpi", type=int, default=300, help="Base DPI for compat/split (default: 300)")
    parser.add_argument("--pages", type=int, default=8, help="Target pages in split mode (default: 8)")
    parser.add_argument(
        "--search-radius",
        type=int,
        help="Pixels searched around each equal split point; default: 35%% of target page height",
    )
    parser.add_argument("--min-blank", type=int, default=12, help="Minimum blank-row run (default: 12)")
    parser.add_argument(
        "--white-threshold",
        type=int,
        default=245,
        help="RGB channel threshold for blank-row detection, 0-255 (default: 245)",
    )
    parser.add_argument("--overwrite", action="store_true", help="Replace an existing output PDF")
    args = parser.parse_args()
    if args.dpi <= 0:
        parser.error("--dpi must be positive")
    if args.pages <= 0:
        parser.error("--pages must be positive")
    if args.search_radius is not None and args.search_radius <= 0:
        parser.error("--search-radius must be positive")
    if args.min_blank <= 0:
        parser.error("--min-blank must be positive")
    if not 0 <= args.white_threshold <= 255:
        parser.error("--white-threshold must be between 0 and 255")
    return args


def compatible_dpi(width, height, requested_dpi):
    minimum_dpi = math.ceil(max(width, height) * 72 / MAX_COMPAT_PAGE_PT)
    return max(requested_dpi, minimum_dpi)


def find_smart_cuts(image, page_count, search_radius, min_blank, white_threshold):
    width, height = image.size
    if page_count == 1:
        return [0, height], []
    if height < page_count * 2:
        raise ValueError("Image is too short for the requested page count")

    min_gap = max(1, min(1000, height // (page_count * 2)))
    radius = search_radius or max(1, round(height / page_count * 0.35))
    cuts = [0]
    diagnostics = []

    for index in range(1, page_count):
        target = round(height * index / page_count)
        remaining_pages = page_count - index
        scan_start = max(cuts[-1] + min_gap, target - radius)
        scan_end = min(height - remaining_pages * min_gap, target + radius)
        if scan_start >= scan_end:
            raise ValueError("No valid search range; reduce --pages or --search-radius")

        strip = image.crop((0, scan_start, width, scan_end))
        pixels = np.asarray(strip)
        visible = pixels[:, :, 3] > 8
        nonwhite = visible & (pixels[:, :, :3].min(axis=2) < white_threshold)
        blank_rows = nonwhite.mean(axis=1) < 0.001

        padded = np.concatenate(([False], blank_rows, [False]))
        starts = np.flatnonzero(~padded[:-1] & padded[1:])
        ends = np.flatnonzero(padded[:-1] & ~padded[1:])
        candidates = []
        for run_start, run_end in zip(starts, ends):
            run_length = int(run_end - run_start)
            if run_length >= min_blank:
                midpoint = scan_start + int((run_start + run_end) // 2)
                score = abs(midpoint - target) - min(run_length, 200) * 0.3
                candidates.append((score, midpoint, run_length))

        if not candidates:
            raise ValueError(
                f"No safe blank rows near split {index}. Increase --search-radius, "
                "lower --min-blank, or lower --white-threshold if the background is off-white."
            )
        _, cut, run_length = min(candidates)
        cuts.append(cut)
        diagnostics.append({"split": index, "y": cut, "blank_rows": run_length})

    cuts.append(height)
    return cuts, diagnostics


def image_objects(page):
    return [obj for obj in page.Resources.XObject.values() if obj.Subtype == "/Image"]


def verify_pdf(output, expected_pages, expected_sizes, require_compat):
    with pikepdf.open(output) as pdf:
        if len(pdf.pages) != expected_pages:
            raise RuntimeError(f"Expected {expected_pages} pages, found {len(pdf.pages)}")
        for index, (page, expected_size) in enumerate(zip(pdf.pages, expected_sizes), 1):
            if require_compat and page.get("/UserUnit", 1) != 1:
                raise RuntimeError(f"Page {index} still has an oversized-page UserUnit")
            images = image_objects(page)
            if len(images) != 1:
                raise RuntimeError(f"Expected one main image on page {index}, found {len(images)}")
            image = images[0]
            actual_size = (int(image.Width), int(image.Height))
            if actual_size != expected_size:
                raise RuntimeError(
                    f"Page {index} pixel size changed: expected {expected_size}, found {actual_size}"
                )
            filters = image.Filter if isinstance(image.Filter, pikepdf.Array) else [image.Filter]
            if any(str(value) not in LOSSLESS_FILTERS for value in filters):
                raise RuntimeError(f"Page {index} uses a non-lossless or unexpected filter: {filters}")
    return expected_pages


def main():
    args = parse_args()
    source = args.input.expanduser().resolve()
    output = args.output.expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Input image not found: {source}")
    if output.exists() and not args.overwrite:
        raise FileExistsError(f"Output exists: {output}; pass --overwrite to replace it")
    output.parent.mkdir(parents=True, exist_ok=True)

    with Image.open(source) as probe:
        source_size = probe.size

    if args.mode in {"single", "compat"}:
        if args.mode == "single":
            layout = img2pdf.default_layout_fun
            allow_oversized = True
            effective_dpi = None
        else:
            effective_dpi = compatible_dpi(*source_size, args.dpi)
            layout = img2pdf.get_fixed_dpi_layout_fun((effective_dpi, effective_dpi))
            allow_oversized = False
        with output.open("wb") as stream:
            stream.write(
                img2pdf.convert(
                    str(source), layout_fun=layout, allow_oversized=allow_oversized
                )
            )
        expected_sizes = [source_size]
        effective_pages = 1
        diagnostics = []
    else:
        with Image.open(source) as opened:
            image = opened.convert("RGBA")
        cuts, diagnostics = find_smart_cuts(
            image,
            args.pages,
            args.search_radius,
            args.min_blank,
            args.white_threshold,
        )
        expected_sizes = [
            (source_size[0], bottom - top) for top, bottom in zip(cuts, cuts[1:])
        ]
        effective_dpi = compatible_dpi(
            source_size[0], max(size[1] for size in expected_sizes), args.dpi
        )
        layout = img2pdf.get_fixed_dpi_layout_fun((effective_dpi, effective_dpi))
        with tempfile.TemporaryDirectory(prefix=".image-to-pdf-", dir=output.parent) as temp:
            part_paths = []
            for index, (top, bottom) in enumerate(zip(cuts, cuts[1:]), 1):
                part = Path(temp) / f"page-{index:04d}.png"
                image.crop((0, top, source_size[0], bottom)).save(part, compress_level=6)
                part_paths.append(str(part))
            with output.open("wb") as stream:
                stream.write(
                    img2pdf.convert(part_paths, layout_fun=layout, allow_oversized=False)
                )
        effective_pages = args.pages

    verify_pdf(
        output,
        effective_pages,
        expected_sizes,
        require_compat=args.mode in {"compat", "split"},
    )
    result = {
        "status": "success",
        "input": str(source),
        "output": str(output),
        "mode": args.mode,
        "pages": effective_pages,
        "source_pixels": source_size,
        "effective_dpi": effective_dpi,
        "size_mib": round(output.stat().st_size / 1024 / 1024, 2),
        "lossless_verified": True,
        "user_unit_free": args.mode in {"compat", "split"},
        "splits": diagnostics,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(json.dumps({"status": "error", "message": str(error)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1) from error
