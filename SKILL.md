---
name: image-to-pdf
description: 图片转 PDF：用 img2pdf 将 PNG/JPEG、超长截图和作品集无损转换为 PDF。适用于图片/PNG/长图转 PDF、无损转 PDF、修复 PDF 在 100% 下显示过窄的 UserUnit 兼容问题，以及按留白把长图智能切成多页方便预览。支持原始单页、满宽兼容和智能分页三种模式。
---

# 图片转 PDF

Run the bundled script; do not rewrite the conversion logic. Never overwrite the source image. Use a new output path unless the user explicitly requests replacement.

## Setup

If imports fail, install the bundled dependencies into the active project environment:

```bash
python -m pip install -r requirements.txt
```

## Choose a mode

- `compat` (default): one viewer-friendly page. Use fixed 300 DPI and automatically raise DPI only when needed to keep the page below PDF's oversized-page limit. This avoids `UserUnit` scaling that some previewers ignore. Pixel data is unchanged.
- `single`: preserve source DPI metadata, or img2pdf's default when absent. Use for archival physical sizing. Very long images may legitimately contain `UserUnit`; warn that some previewers show them narrowly at 100%.
- `split`: divide one long image into multiple pages near blank rows. Default to 8 pages unless the user specifies otherwise. Do not hard-cut content merely to reach an exact page count.

## Convert

Viewer-compatible single page:

```bash
python scripts/img2pdf_lossless.py input.png -o output.pdf --mode compat
```

Original single-page layout:

```bash
python scripts/img2pdf_lossless.py input.png -o output.pdf --mode single
```

Smart multi-page preview:

```bash
python scripts/img2pdf_lossless.py input.png -o output.pdf --mode split --pages 8
```

Adjust blank-row detection only when needed:

```bash
python scripts/img2pdf_lossless.py input.png -o output.pdf --mode split --pages 8 --search-radius 3000 --min-blank 12 --white-threshold 245
```

Add `--overwrite` only when replacing a generated PDF is intended.

## Verify and deliver

The script checks page count, embedded pixel dimensions, lossless filters, and absence of `UserUnit` in compat/split modes. Require `"lossless_verified": true` before delivery. For split mode, visually inspect page boundaries when rendering tools are available; if a boundary is poor, rerun with a larger search radius rather than forcing an equal-height cut.

Explain briefly that PDF zoom `100%` means physical document size, not fit-to-window. Do not equate a smaller PDF file size with quality loss.
