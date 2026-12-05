import hashlib
import re
from pathlib import Path

import pymupdf


def digest(content):
    return hashlib.sha256(content).hexdigest()


def pages(content, filename):
    if Path(filename).suffix.lower() == ".txt":
        text = content.decode("utf-8-sig").strip()
        if not text:
            raise ValueError("empty document")
        yield 1, text
        return
    with pymupdf.open(stream=content, filetype="pdf") as doc:
        if doc.needs_pass:
            raise ValueError("encrypted PDF")
        for index, page in enumerate(doc):
            text = page.get_text(sort=True)
            if len(re.sub(r"\W", "", text)) < 35 and page.get_images():
                ocr = page.get_textpage_ocr(language="eng", dpi=300, full=True)
                text = page.get_text(textpage=ocr, sort=True)
            if text.strip():
                yield index + 1, text


def chunks(text, size, overlap, tokenizer):
    """Use tokenizer offsets to preserve the original wording and page boundaries."""
    offsets = tokenizer.encode(text, add_special_tokens=False).offsets
    step = size - int(size * overlap)
    if size < 1 or not 0 <= overlap < 1:
        raise ValueError("invalid chunk window")
    headings = []
    for match in re.finditer(r"[^\r\n]+", text):
        label = match.group().strip(" \t:;|")
        if not 4 <= len(label) <= 90 or label.casefold() in {"head office","what it covers?","what it does not cover?"}:
            continue
        if re.match(r"(?i)^section\s+[\divxl]+\b",label) or label.isupper() or match.group().rstrip().endswith(":"):
            headings.append((match.start(),label))
    for start in range(0, len(offsets), step):
        end = min(start + size, len(offsets))
        excerpt = text[offsets[start][0]:offsets[end - 1][1]].strip()
        beginning, ending = offsets[start][0], offsets[end-1][1]
        previous = [label for pos,label in headings if pos <= beginning]
        current = [label for pos,label in headings if beginning < pos < ending]
        section = previous[-1] if previous else next(iter(current),"Page text")
        if excerpt:
            yield section, excerpt
        if end == len(offsets):
            break

