"""Reads the printed text in a photo on this computer. The photo itself is never saved and never reaches the model.

The text recogniser (RapidOCR) is installed by pip with its model files, so it needs no account and no network.
It reads English print. Hindi and handwriting come out as [unreadable].
"""
import os
import re
from functools import cache
from io import BytesIO
from statistics import median

from PIL import Image, ImageOps

SURE = 0.8  # Below this the recogniser is often wrong. Blur tests on specimens: clear text scores 0.95+, misread text 0.5 to 0.75.


class UnreadablePhoto(Exception):
    """The message tells the operator what to do."""


@cache
def recogniser():
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"  # onnxruntime, which RapidOCR uses, otherwise reports usage events to Microsoft
    from rapidocr import RapidOCR  # slow to import, so only when the first photo arrives
    return RapidOCR(params={"Global.log_level": "error"})


def read_photo(data):
    """Photo bytes to text, row by row. Raises UnreadablePhoto instead of returning a guess."""
    try:
        image = Image.open(BytesIO(data), formats=["JPEG", "PNG"])
        image = ImageOps.exif_transpose(image).convert("RGB")  # phones store the rotation separately
    except (OSError, ValueError, Image.DecompressionBombError):
        raise UnreadablePhoto("this is not a JPG or PNG photo that can be opened") from None
    image.thumbnail((2500, 2500))
    found = recogniser()(image)
    pieces = list(zip(found.boxes, found.txts, found.scores)) if found.txts else []
    if len(pieces) < 3 or sum(score >= SURE for *_, score in pieces) < len(pieces) / 2:
        raise UnreadablePhoto("most of the text could not be read. Take it again in good light, flat and in focus")
    return rows(pieces)


def rows(pieces):
    """Put pieces that sit side by side on one line, so 'Gross Earnings' keeps its amount."""
    # Each box is 4 corners from the top left, clockwise. A tilted photo makes a row climb, so take the tilt out first.
    tilt = median((box[1][1] - box[0][1]) / max(box[1][0] - box[0][0], 1) for box, *_ in pieces)
    placed = []
    for box, text, score in pieces:
        x, y = box[0][0], (box[0][1] + box[3][1]) / 2
        placed.append((y - tilt * x, x, box[3][1] - box[0][1], text if score >= SURE else "[unreadable]"))
    lines, last_y = [], None
    for y, x, height, text in sorted(placed):
        if last_y is None or y - last_y > height * 0.6:
            lines.append([])
        lines[-1].append((x, text))
        last_y = y
    return "\n".join("   ".join(text for _, text in sorted(line)) for line in lines)


def is_unmasked_aadhaar(masked_text):
    """True if this looks like an Aadhaar card but no hidden number is in it, so the number may have been misread."""
    return bool(re.search(r"aadha|uidai|unique identification", masked_text, re.IGNORECASE)
                and not re.search(r"[X*]{4}\s*[X*]{4}\s*\d{4}", masked_text, re.IGNORECASE))
