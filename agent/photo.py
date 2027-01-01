"""Reads the printed text in a photo or a PDF on this computer. The file itself is never saved and never reaches the model.

The text recogniser (RapidOCR) is installed by pip with its model files, so it needs no account and no network.
It reads English print. Hindi and handwriting come out as [unreadable].
"""
import os
import re
import threading
import unicodedata
from functools import cache
from io import BytesIO
from statistics import median

from PIL import Image, ImageOps, ImageStat

from agent.extract import apart_from_dates

SURE = 0.8  # Below this the recogniser is often wrong. Blur tests on specimens: clear text scores 0.95+, misread text 0.5 to 0.75.

# Reading a phone photo takes about 600 MB for two seconds, and four at once stopped the 2 GB container.
# ponytail: one line for everyone, let two in at a time on a bigger machine if uploads become slow.
one_at_a_time = threading.Lock()


class UnreadablePhoto(Exception):
    """The message tells the operator what to do."""


@cache
def recogniser():
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"  # onnxruntime, which RapidOCR uses, otherwise reports usage events to Microsoft
    from rapidocr import RapidOCR  # slow to import, so only when the first photo arrives
    # Without a number, onnxruntime counts physical cores, and the two processors of the online server can be one core.
    return RapidOCR(params={"Global.log_level": "error", "Global.return_word_box": True, "Global.return_single_char_box": True,
                            "Global.text_score": 0,
                            "EngineConfig.onnxruntime.intra_op_num_threads": os.cpu_count()})


def read_photo(data):
    """Photo bytes to text, row by row. Raises UnreadablePhoto instead of returning a guess."""
    with one_at_a_time:
        found = recognise(data)
    if len(found) < 3 or sum(score >= SURE for _, _, score, _ in found) < len(found) / 2:
        raise UnreadablePhoto("most of the text could not be read. Take it again in good light, flat and in focus")
    return rows([(box, readable(*line)) for box, *line in found])


def pdf_pages(data, password, most):
    """The pages of a PDF as (page number, photo). They are read as photos even if the PDF holds text, so that only what a person would see counts."""
    import pypdfium2
    with one_at_a_time:  # PDFium can't do two things at once either
        try:
            try:
                pdf = pypdfium2.PdfDocument(data)
            except pypdfium2.PdfiumError as e:
                if e.err_code != pypdfium2.raw.FPDF_ERR_PASSWORD:
                    raise
                pdf = pypdfium2.PdfDocument(data, password)
            with pdf:
                pdf.init_forms()  # or what was typed into a form doesn't show
                pages = []
                for n, page in enumerate(pdf, 1):
                    image = page.render(scale=2500 / max(page.get_size())).to_pil().convert("RGB")
                    if ImageStat.Stat(image.convert("L")).stddev[0] < 2:  # the empty back of a sheet. One short word gives 2.3
                        continue
                    if len(pages) == most:
                        raise UnreadablePhoto(f"it has more pages than this application has room for ({most} more). Add only the pages that are needed")
                    out = BytesIO()
                    image.save(out, "JPEG", quality=95)
                    pages.append((n, out.getvalue()))
        except pypdfium2.PdfiumError as e:
            raise UnreadablePhoto("it is locked with a password. Open it, print it to a new PDF and add that, or add a photo"
                                  if e.err_code == pypdfium2.raw.FPDF_ERR_PASSWORD else "this is not a PDF that can be opened") from None
    if not pages:
        raise UnreadablePhoto("every page is empty")
    return pages


def readable(text, score, characters):
    """The text, if the recogniser is sure of it. From an unsure line only a date is kept, and only if every character of it is sure.

    Hindi can't be read and lowers the score of its whole line, so with a little glare the date in 'जन्म तिथि/DOB: 14/08/1996' was lost.
    """
    if score >= SURE:
        # Next to Hindi the recogniser may pick wide Chinese punctuation, as in DOB：14／08／1996. NFKC makes it plain.
        text = unicodedata.normalize("NFKC", text)
        # It can also miss a thin slash. Put it back after the word DOB or Birth, or 14081996 is hidden as a long number.
        return re.sub(r"(D[O0]B\W*|Birth\W*)([0-3]\d)/?([01]\d)/?((?:19|20)\d\d)(?!\d)", r"\1\2/\3/\4", text, flags=re.IGNORECASE)
    sure = unicodedata.normalize("NFKC", "".join(c if s >= SURE else "?" for c, s, _ in characters))
    date = re.search(r"(?<![\d/])\d\d/\d\d/\d{4}(?![\d/])", sure)
    return f"[unreadable] {date.group()}" if date else "[unreadable]"


def read_lines(image, turn_lines):
    """Every line found: its box, text, score and characters. With turn_lines the recogniser may turn a line around to read it."""
    got = recogniser()(image, use_cls=turn_lines)
    return list(zip(got.boxes, got.txts, got.scores, got.word_results)) if got.txts else []


def direction(line):
    """How far a line runs across and down, from its first character to its last, top left corners."""
    boxes = [box for _, _, box in line[3] if box is not None]
    return (boxes[-1][0][0] - boxes[0][0][0], boxes[-1][0][1] - boxes[0][0][1]) if len(boxes) > 1 else (0, 0)


def way_up(lines):
    """The turn that puts a sideways or upside-down photo upright, or None. Phones often save the wrong rotation.

    The recogniser reads each line whichever way it runs, but rows() needs them level: otherwise the parts of an Aadhaar
    number end up in the wrong order or on different rows, and are not hidden.
    """
    across, down = (sum(part) for part in zip((0, 0), *map(direction, lines)))
    if abs(across) >= abs(down):
        return Image.Transpose.ROTATE_180 if across < 0 else None
    return Image.Transpose.ROTATE_90 if down > 0 else Image.Transpose.ROTATE_270


def recognise(data):
    try:
        image = Image.open(BytesIO(data), formats=["JPEG", "PNG"])
        image = ImageOps.exif_transpose(image).convert("RGB")  # phones store the rotation separately
    except (OSError, ValueError, Image.DecompressionBombError):
        raise UnreadablePhoto("this is not a JPG or PNG photo that can be opened") from None
    image.thumbnail((2500, 2500))
    if min(image.size) < 32:  # the recogniser fails on a strip like this
        raise UnreadablePhoto("it is too small to read. Take it again with the whole paper in view")
    found = read_lines(image, turn_lines=True)
    turn = way_up(found)
    # The recogniser takes some lines that start in Hindi, such as "जन्म तिथि/DOB: 14/08/1996", for upside down on an upright
    # page, turns them and then can't read them. Read the page again without that when a line runs backwards.
    if turn or any(across < -abs(down) for across, down in map(direction, found)):
        found = read_lines(image.transpose(turn) if turn else image, turn_lines=False)
    return [line for line in found if line[2] >= 0.5]  # below that it is mostly not text at all


def rows(pieces):
    """Put pieces that sit side by side on one line, so 'Gross Earnings' keeps its amount."""
    # Each box is 4 corners from the top left, clockwise. A tilted photo makes a row climb, so take the tilt out first.
    tilt = median((box[1][1] - box[0][1]) / max(box[1][0] - box[0][0], 1) for box, _ in pieces)
    placed, sideways = [], []
    for box, text in pieces:
        (x, top), right, height = box[0], box[1][0], box[3][1] - box[0][1]
        # An Aadhaar card has its issue date sideways along the edge. That is as tall as several rows and would pull them into one.
        if len(text) > 2 and height > 1.5 * (right - x):
            sideways.append(text)
        else:
            placed.append((top + height / 2 - tilt * x, x, height, text))
    lines, last_y = [], None
    for y, x, height, text in sorted(placed):
        if last_y is None or y - last_y > height * 0.6:
            lines.append([])
        lines[-1].append((x, text))
        last_y = y
    return "\n".join(["   ".join(text for _, text in sorted(line)) for line in lines] + sideways)


def hide_number_rows(text):
    """Hide a row that is nothing but a long number, even when a part of it was misread, unreadable or far from the rest.

    A full date on the row is left as it is, and what stands before and after it is looked at on its own.

    mask_aadhaar() has already hidden the numbers that were read well. This is for what it can't know as a number.
    """
    def hide(match):
        row = match.group()
        shape = re.sub(r"[\s-]", "", row.replace("[unreadable]", "????"))
        other = re.sub(r"[\dX*?]", "", shape)
        # An Aadhaar number has 12 digits. Two amounts side by side have fewer, or a comma or point in each.
        if len(shape) < 11 or len(other) > 1 or not re.search(r"\d", shape):
            return row
        return f"XXXX XXXX {shape[-4:] if shape[-4:].isdigit() else 'XXXX'}"
    return apart_from_dates(lambda part: re.sub(r"\S.*", hide, part), text)


def is_unmasked_aadhaar(masked_text):
    """True if this looks like an Aadhaar card but no hidden number is in it, so the number may have been misread."""
    return bool(re.search(r"aadha|uidai|unique identification", masked_text, re.IGNORECASE)
                and not re.search(r"[X*]{4}\s*[X*]{4}\s*\d{4}", masked_text, re.IGNORECASE))


def number_ends(masked_text):
    """The last 4 digits of every hidden number. The front and back of one Aadhaar card show the same number."""
    return sorted(set(re.findall(r"XXXX XXXX (\d{4})", masked_text)))
