"""Private document validation and delivery."""

import re
from io import BytesIO
from pathlib import Path
from urllib.parse import quote
from zipfile import BadZipFile, ZipFile

from fastapi import Response
from starlette.datastructures import UploadFile

from models import Document
from web import check, require

MIME = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "zip": "application/zip",
    "doc": "application/msword",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def dimensions(data, ext):
    if (
        ext == "png"
        and data.startswith(b"\x89PNG\r\n\x1a\n")
        and data[12:16] == b"IHDR"
        and b"IEND" in data[-16:]
    ):
        return int.from_bytes(data[16:20]), int.from_bytes(data[20:24])
    if ext in ("jpeg", "jpg") and data.startswith(b"\xff\xd8") and b"\xff\xd9" in data:
        pos = 2
        while pos + 9 < len(data) and data[pos] == 255:
            marker = data[pos + 1]
            if marker in (192, 193, 194, 195, 197, 198, 199, 201, 202, 203, 205, 206, 207):
                return int.from_bytes(data[pos + 7 : pos + 9]), int.from_bytes(data[pos + 5 : pos + 7])
            if marker == 255:
                pos += 1
            else:
                pos += 2 + int.from_bytes(data[pos + 2 : pos + 4])
    return 0, 0


def upload(ctx, key):
    file = ctx.form.get(key)
    if not isinstance(file, UploadFile) or not file.filename:
        check(key != "card", "Choose a student card to upload.")
        return None
    limit = {"card": 5, "portrait": 2, "submission_file": 20}[key] * 1024**2
    data = file.file.read(limit + 1)
    require(len(data) <= limit, 413)
    name = re.sub(r"[\x00-\x1f\x7f/\\]", "_", file.filename)[-240:]
    ext = Path(name).suffix[1:].lower()
    valid = False
    if ext in ("jpg", "jpeg", "png"):
        width, height = dimensions(data, ext)
        valid = min(width, height) > 0
        check(
            key != "portrait" or max(width, height) <= 3000,
            "Choose a photo no larger than 3000 pixels per side.",
        )
    elif ext == "pdf" and key != "portrait":
        valid = data.startswith(b"%PDF-")
    elif key == "submission_file":
        if ext == "doc":
            valid = data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
        if ext in ("zip", "docx") and data.startswith(b"PK"):
            try:
                with ZipFile(BytesIO(data)) as archive:
                    valid = ext == "zip" or "word/document.xml" in archive.namelist()
            except BadZipFile:
                pass
    check(valid, "Choose a supported file with a matching extension.")
    return Document(content=data, filename=name, mime=MIME[ext])


def deliver(doc, download=False):
    require(doc, 404)
    mode = "attachment" if download else "inline"
    return Response(
        doc.content,
        media_type=doc.mime,
        headers={"Content-Disposition": f"{mode}; filename*=UTF-8''{quote(doc.filename, safe='')}"},
    )
