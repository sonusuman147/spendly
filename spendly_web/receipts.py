import io
import re
import subprocess
import warnings
from datetime import date
from decimal import Decimal

from flask import Blueprint, jsonify, request
from PIL import Image, ImageOps, UnidentifiedImageError

from .access import login_required

bp = Blueprint("receipts", __name__)

TOTAL = re.compile(r"\b(?:grand\s+total|amount\s+due|total\s+(?:due|paid)|total)\b", re.I)
DECIMAL_AMOUNT = re.compile(r"(?<![\d.,])(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}(?!\d)")
ISO_DATE = re.compile(r"\b\d{4}[-/]\d{2}[-/]\d{2}\b")
MAX_RECEIPT_PIXELS = 16_000_000


def extract_suggestions(text):
    amount = None
    best_rank = -1
    for line in text.splitlines():
        if re.search(r"\b(?:sub[ -]?total|tax|savings|change)\b", line, re.I):
            continue
        if match := TOTAL.search(line):
            candidates = DECIMAL_AMOUNT.findall(line[match.end():])
            rank = int(match[0].lower() != "total")
            if candidates and rank >= best_rank:
                value = Decimal(candidates[-1].replace(",", ""))
                if 0 < value <= 1_000_000_000:
                    amount, best_rank = str(value), rank

    posted = None
    for match in ISO_DATE.finditer(text):
        try:
            value = date.fromisoformat(match[0].replace("/", "-"))
        except ValueError:
            continue
        posted = value.isoformat()
        break
    return {"amount": amount, "date": posted}


def normalized_receipt(stream):
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(stream, formats=("JPEG", "PNG", "WEBP")) as image:
            if image.width * image.height > MAX_RECEIPT_PIXELS:
                raise ValueError("Use an image smaller than 16 megapixels.")
            normalized = ImageOps.exif_transpose(image).convert("L")
            normalized.thumbnail((2400, 2400))
            output = io.BytesIO()
            normalized.save(output, format="PNG")
            return output.getvalue()


@bp.post("/expenses/scan-receipt")
def scan_receipt():
    if login_required():
        return jsonify(error="Sign in to scan a receipt."), 401

    receipt = request.files.get("receipt")
    if not receipt or not receipt.filename:
        return jsonify(error="Choose a JPEG, PNG or WebP receipt image."), 400
    try:
        image = normalized_receipt(receipt.stream)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        return jsonify(error="Use a valid JPEG, PNG or WebP image under 16 megapixels."), 400

    try:
        result = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "6"],
            input=image, capture_output=True, timeout=8, check=True,
        )
    except FileNotFoundError:
        return jsonify(error="Receipt scanning is unavailable on this server."), 503
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
        return jsonify(error="The image could not be read. Try a sharper photo or enter the expense manually."), 422

    suggestions = extract_suggestions(result.stdout.decode("utf-8", errors="replace"))
    if not any(suggestions.values()):
        return jsonify(error="No total or ISO-format date found. Enter the expense manually."), 422
    return jsonify(suggestions)
