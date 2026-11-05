#!/usr/bin/env python3
"""
Build the Instashop image zip from a "New items to Instashop DD.MM.xlsx" sheet.

Instashop requirements (reports/WhatsApp Image 2026-10-20 at 16.01.15.jpeg):
  1. white background
  2. at least 1500x1500px
  3. file named by barcode
  4. boxed items: first image angled like Instashop's sample (manual check)
  5. delivered as a zip

For every row that has a photo URL the script downloads the photo, flattens it
onto a white square canvas, resizes it to 1500x1500 and saves it as
<barcode>.jpg. Column order differs between sheets, so the barcode is taken as
the all-digit cell and the name as the longest other text cell in the row.

Outputs (next to the xlsx, in reports/):
  Instashop-images-YYYY-MM-DD/      one <barcode>.jpg per item
  Instashop-images-YYYY-MM-DD.zip   flat zip of those images (send this)
  Instashop-images-YYYY-MM-DD-review/contact.jpg + sources.json (not sent)

Usage:
  python3 -m venv .venv-images && .venv-images/bin/pip install openpyxl pillow
  .venv-images/bin/python scripts/instashop-images.py "reports/New items to Instashop 04.11.xlsx" [--date 2026-11-04]
"""
import argparse
import datetime
import io
import json
import os
import subprocess
import sys
import zipfile

import openpyxl
from PIL import Image, ImageOps

SIZE = 1500
THUMB = 400


def read_items(xlsx_path):
    ws = openpyxl.load_workbook(xlsx_path, data_only=True).active
    items = []
    for row_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
        cells = [c for c in row if c is not None]
        url = next((str(c).strip() for c in cells if str(c).strip().startswith("http")), None)
        if not url:
            continue
        barcode = next(
            (str(c).strip() for c in cells
             if isinstance(c, int) or (isinstance(c, str) and c.strip().isdigit())),
            None,
        )
        texts = [c for c in cells if isinstance(c, str) and not c.startswith("http") and not c.strip().isdigit()]
        name = max(texts, key=len) if texts else ""
        if not barcode:
            print(f"! row {row_idx}: no barcode found, skipped ({name})", file=sys.stderr)
            continue
        items.append({"row": row_idx, "barcode": barcode, "name": name, "url": url})
    return items


def download(url):
    # curl uses the system keychain; python.org Python on macOS often has no CA certs.
    return subprocess.run(
        ["curl", "-sSfL", "--max-time", "60", url], check=True, capture_output=True
    ).stdout


def to_square_white(data):
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGBA")
    side = max(im.size)
    canvas = Image.new("RGB", (side, side), (255, 255, 255))
    canvas.paste(im, ((side - im.width) // 2, (side - im.height) // 2), im)
    return canvas.resize((SIZE, SIZE), Image.LANCZOS)


def corners_white(im):
    w, h = im.size
    return all(min(im.getpixel(p)) >= 245 for p in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("xlsx")
    ap.add_argument("--date", default=datetime.date.today().isoformat())
    args = ap.parse_args()

    base = os.path.dirname(os.path.abspath(args.xlsx))
    label = f"Instashop-images-{args.date}"
    out_dir = os.path.join(base, label)
    review_dir = os.path.join(base, f"{label}-review")
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(review_dir, exist_ok=True)

    items = read_items(args.xlsx)
    print(f"{len(items)} items in {os.path.basename(args.xlsx)}")

    thumbs, sources, failed = [], [], []
    for item in items:
        try:
            data = download(item["url"])
            src = Image.open(io.BytesIO(data))
            img = to_square_white(data)
        except Exception as e:  # keep going; report at the end
            failed.append((item, str(e)))
            continue
        img.save(os.path.join(out_dir, f"{item['barcode']}.jpg"), quality=95, optimize=True)
        thumbs.append(img.resize((THUMB, THUMB)))
        sources.append({**item, "size": list(src.size), "mode": src.mode})
        flag = "" if corners_white(img) else "  <-- background not white, check"
        print(f"  {item['barcode']}.jpg  {src.size[0]}x{src.size[1]} -> {SIZE}x{SIZE}  {item['name']}{flag}")

    zip_path = os.path.join(base, f"{label}.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(os.listdir(out_dir)):
            if f.endswith(".jpg"):
                zf.write(os.path.join(out_dir, f), f)

    if thumbs:
        cols = min(4, len(thumbs))
        rows = (len(thumbs) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * THUMB, rows * THUMB), (200, 200, 200))
        for i, t in enumerate(thumbs):
            sheet.paste(t, ((i % cols) * THUMB, (i // cols) * THUMB))
        sheet.save(os.path.join(review_dir, "contact.jpg"), quality=85)
    with open(os.path.join(review_dir, "sources.json"), "w") as f:
        json.dump(sources, f, indent=2, ensure_ascii=False)

    print(f"\nzip:     {zip_path}")
    print(f"review:  {os.path.join(review_dir, 'contact.jpg')}")
    for item, err in failed:
        print(f"! FAILED {item['barcode']} ({item['name']}): {err}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
