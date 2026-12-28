"""What a book is by its contents, since a download or a messenger may give it another extension: book.epub.zip, book.txt."""

import re
from pathlib import Path

from .old_word import NEW_WORD, OLD_WORD, SIGNATURE

_LIST = 1024 * 1024
_FICTION_BOOK = re.compile(rb"<(?:\w+:)?FictionBook[\s>]")
_WEB_PAGE = re.compile(rb"\s*(?:<!--.*?-->\s*)?<(?:!doctype html|html)[\s>]", re.IGNORECASE | re.DOTALL)
_CONTROL = re.compile(rb"[\0-\x08\x0e-\x1f]")
# A book of these formats never begins with plain words.
_NEVER_TEXT = frozenset((".epub", ".fb2", ".pdf", ".docx", ".odt", ".mobi", ".azw3", ".azw", ".prc", ".zip"))
# The other extensions that such a file may rightly have.
_ALSO = {
    ".epub": {".epub"}, ".fb2.zip": {".zip"}, ".docx": {*NEW_WORD, *OLD_WORD}, ".odt": {".odt", ".ott"}, ".fb2": {".fb2"}, ".pdf": {".pdf"},
    ".rtf": {".rtf", *NEW_WORD, *OLD_WORD}, ".doc": {*OLD_WORD, *NEW_WORD}, ".azw3": {".azw3", ".azw", ".mobi", ".prc"}, ".txt": {".txt"},
    ".html": {".html", ".htm", ".xhtml", ".shtml", ".txt", *OLD_WORD, *NEW_WORD, ".md", ".markdown"},
}
_NAMES = {".epub": "книга EPUB", ".fb2": "книга FB2", ".fb2.zip": "книга FB2 в архиве", ".docx": "документ Word", ".doc": "документ Word", ".odt": "документ ODT", ".rtf": "документ RTF",
          ".pdf": "файл PDF", ".azw3": "книга Kindle", ".html": "страница HTML", ".txt": "обычный текст"}


def _kind(path: Path) -> str | None:
    with path.open("rb") as stream:
        start = stream.read(4096)
        if start.startswith(b"PK\x03\x04"):
            # The list of the files stands at the end. Its size is no concern here, so the archive is not opened.
            stream.seek(max(0, path.stat().st_size - _LIST))
            listed = stream.read(_LIST)
            # A book inside of the archive may have such a list as well.
            last = listed.rfind(b"PK\x05\x06")
            listed = listed[max(0, last - int.from_bytes(listed[last + 12:last + 16], "little")):max(0, last)]
            names = [listed[entry.start() + 46:entry.start() + 46 + int.from_bytes(listed[entry.start() + 28:entry.start() + 30], "little")]
                     for entry in re.finditer(rb"PK\x01\x02", listed)]
            for inside, kind in ((b"META-INF/container.xml", ".epub"), (b"META-INF/manifest.xml", ".odt")):
                if inside in names:
                    return kind
            if any(re.fullmatch(rb"word/document[0-9]*\.xml", name) for name in names):
                return ".docx"
            return ".fb2.zip" if len(names) == 1 and names[0].lower().endswith(b".fb2") else None
    if start.startswith(b"%PDF-"):
        return ".pdf"
    if start.startswith(b"{\\rtf"):
        return ".rtf"
    if start.startswith(SIGNATURE):
        return ".doc"
    if start[60:68] == b"BOOKMOBI":
        return ".azw3"
    # A page of UTF-16 has a zero after every letter.
    plain = start.replace(b"\0", b"")
    if _FICTION_BOOK.search(plain):
        return ".fb2"
    if _WEB_PAGE.match(plain.removeprefix(b"\xef\xbb\xbf")):
        return ".html"
    return ".txt" if path.suffix.lower() in _NEVER_TEXT and _is_text(start) else None


def _is_text(start: bytes) -> bool:
    """Whether the file begins with words in one of the encodings of a TXT."""
    if len(start) < 12 or _CONTROL.search(start):
        return False
    for encoding in ("utf-8", "gb18030"):
        try:
            # The last character may be cut in two.
            text = start.decode(encoding)
        except UnicodeDecodeError as error:
            if error.start < len(start) - 4:
                continue
            text = start[:error.start].decode(encoding)
        return sum(map(str.isalpha, text)) * 2 > len(text) and re.search("[\u4e00-\u9fffА-Яа-я]", text) is not None
    return False


def disguised(path: Path) -> str | None:
    """What to tell the owner of a file whose extension says another format than its contents, or None."""
    try:
        if path.is_file() and not path.stat().st_size:
            return f"Файл «{path.name}» пуст. Скачайте или сохраните его ещё раз."
        kind = _kind(path) if path.is_file() else None
    except OSError:
        return None
    suffix = path.suffix.lower()
    if kind is None or suffix in _ALSO[kind] and (kind != ".fb2.zip" or path.name.lower().endswith(".fb2.zip")):
        return None
    name = path.name
    if kind == ".html" and suffix in (".epub", ".fb2", ".zip", ".pdf", ".mobi", ".azw3", ".azw", ".prc"):
        return f"В файле «{name}» не книга, а страница сайта: он не отдал файл. Скачайте книгу заново."
    # book.epub.zip needs to lose an extension, and «book» to get one.
    stem = path.stem if suffix and (suffix[1:].isalnum() and len(suffix) <= 9) else name
    if stem.lower().endswith(kind):
        stem = stem[:-len(kind)]
    return f"В файле «{name}» {_NAMES[kind]}. Переименуйте его в «{stem}{kind}» и выберите снова."
