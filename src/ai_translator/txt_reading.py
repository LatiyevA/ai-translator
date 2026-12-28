"""The lines of a TXT, whatever its encoding, and without what a page or a program left in it."""

import codecs
import contextlib
import hashlib
import html
import json
import re
from dataclasses import dataclass
from pathlib import Path

from .errors import decode_error, json_error, text_codec
from .markup import HAN
from .pagination import without_pages
from .txt_structure import TXT_NUMBER, TXT_SENTENCE_END, _HEADING_START

MAX_TXT_BYTES = 32 * 1024 * 1024


def _utf8_breaks(data: bytes) -> tuple[int, int]:
    """Characters that fail as UTF-8 and non-ASCII characters that read cleanly, to tell GB text from a stray byte."""
    text = data.decode("utf-8", errors="replace")
    broken = text.count("\ufffd")
    return broken, sum(character >= "\x80" for character in text) - broken


def _mostly_not_utf8(data: bytes) -> bool:
    # GB, Big5 and random bytes break at most characters, a UTF-8 page with a damaged byte at a few among many.
    # A short page with three Chinese characters and one bad byte can show three breaks against two clean ones.
    broken, clean = _utf8_breaks(data)
    return broken > 2 * clean


def _read_limited(path: Path, limit: int) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"Исходный {path.suffix.upper().lstrip('.')} превышает предел {limit // (1024 * 1024)} МиБ.")
    return data


@dataclass
class TxtDocument:
    lines: list[str]
    encoding: str
    digest: str | None
    # Another name that reads these bytes the same way, such as the big5 that was asked for when cp950 was used.
    # Maps written before the codec actually used was recorded carry that name.
    alias: str | None = None

    def map_content(self, anchors: dict[int, str]) -> str:
        return json.dumps({
            "version": 1, "source_sha256": self.digest, "encoding": self.encoding,
            "anchors": [{"line": line, "title": title} for line, title in sorted(anchors.items())],
        }, ensure_ascii=False, indent=2) + "\n"

    def load_map(self, path: Path) -> dict[int, str]:
        try:
            data = json.loads(_read_limited(path, MAX_TXT_BYTES).decode("utf-8-sig"))
        except UnicodeDecodeError:
            raise ValueError(f"Карта TXT {path} должна быть в кодировке UTF-8.") from None
        except json.JSONDecodeError as exc:
            raise ValueError(f"Карта TXT {path} {json_error(exc)}.") from None
        if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1:
            raise ValueError(f"Версия карты TXT {path} не поддерживается.")
        recorded = data.get("encoding")
        if data.get("source_sha256") != self.digest or not (
                _same_text_codec(recorded, self.encoding)
                or self.alias is not None and _same_text_codec(recorded, self.alias)):
            raise StaleTxtMap(f"Карта TXT устарела: изменился исходник или кодировка. Файл карты: {path}.")
        anchors = {}
        entries = data.get("anchors")
        if not isinstance(entries, list):
            raise ValueError(f"В карте TXT {path} ожидается список anchors.")
        for number, entry in enumerate(entries, 1):
            if not isinstance(entry, dict):
                raise ValueError(f"Граница {number} карты TXT {path} должна быть объектом с полями line и title.")
            line = entry.get("line")
            title = entry.get("title")
            if (type(line) is not int or not 1 <= line <= len(self.lines) or line in anchors
                    or not isinstance(title, str) or not title.strip() or title.splitlines() != [title]
                    or "\x00" in title or len(title) > 240):
                raise ValueError(f"Некорректная или повторная граница {number} карты TXT {path}: строка {line}.")
            anchors[line] = title.strip()
        return anchors


class StaleTxtMap(ValueError):
    """The TXT map was made for another version of the book or another encoding."""


def _private_use_share(text: str) -> float:
    letters = sum(1 for char in text if not char.isspace())
    private = sum(1 for char in text if "\ue000" <= char <= "\uf8ff")
    return private / letters if letters else 0.0


MAX_PRIVATE_USE_SHARE = 0.01


def _decode_legacy_chinese(data: bytes, utf8_error: UnicodeDecodeError) -> tuple[str, str]:
    # GB bytes also decode as Big5 into real but meaningless characters, so GB18030 wins whenever it reads cleanly.
    # Big5 bytes, in turn, are mostly valid GB18030 too, but decode into private-use characters.
    candidates: list[tuple[float, str, str]] = []
    for encoding in ("gb18030", "cp950", "big5hkscs"):
        try:
            content = data.decode(encoding)
        except UnicodeDecodeError as error:
            if not _cut_short(error, data):
                continue
            # A download cut short ends in half a character, as with UTF-8; only that character is lost.
            content = data[:error.start].decode(encoding)
        share = _private_use_share(content)
        if encoding == "gb18030" and share <= MAX_PRIVATE_USE_SHARE:
            return encoding, content
        candidates.append((share, encoding, content))
    if not candidates:
        damaged = _damaged_gb18030(data)
        if damaged is not None:
            position, count = damaged
            if count <= len(content := data.decode("gb18030", errors="replace")) // SOUND_FOR_EACH_LOST:
                return "gb18030", content
            raise ValueError(
                f"TXT похож на GB18030, но повреждён: недопустимые байты на позиции {position} "
                f"(повреждённых мест: {count}). Скачайте книгу заново или исправьте эти места."
            )
        raise ValueError(
            f"Не удалось определить кодировку TXT: это не UTF-8 (байт {utf8_error.start}), не GB18030 и не Big5. "
            "Укажите её параметром --encoding."
        )
    # Ties keep the earlier, more common encoding: cp950 before Big5-HKSCS.
    share, encoding, content = min(candidates, key=lambda candidate: candidate[0])
    if share > MAX_PRIVATE_USE_SHARE:
        raise ValueError(
            "Не удалось надёжно определить кодировку TXT: в GB18030 и Big5 текст содержит много служебных символов "
            f"(не меньше {share:.0%}). Укажите кодировку параметром --encoding, например --encoding=big5hkscs."
        )
    return encoding, content


# A book with a lost character here and there is read, and the reader is told; with more of them something is wrong.
SOUND_FOR_EACH_LOST = 1000


def _han_share(text: str) -> float:
    letters = sum(1 for character in text if not character.isspace())
    return len(HAN.findall(text)) / letters if letters else 0.0


def _utf16_without_mark(data: bytes) -> tuple[str, str] | None:
    """A UTF-16 text without its mark: its line ends show the order of the bytes. Other encodings have no zero bytes."""
    if b"\0" not in data[:4096]:
        return None
    for encoding, ending in (("utf-16-le", b"\n\0"), ("utf-16-be", b"\0\n")):
        if ending in data:
            with contextlib.suppress(UnicodeDecodeError):
                content = data[:len(data) - len(data) % 2].decode(encoding)
                if _han_share(content[:20_000]) > 0.5:
                    return encoding, content
    return None


_ONLY_CHINESE = re.compile("[\u4e00-\u9fff\u3000-\u303f\uff01-\uffee\u2014-\u2026 -~\r\n]{6,}")


def _utf16_in_one_line(data: bytes) -> tuple[str, str] | None:
    """The same for a text without line ends. In any other encoding some pairs of bytes would give characters of other scripts."""
    for encoding in ("utf-16-le", "utf-16-be") if len(data) % 2 == 0 else ():
        with contextlib.suppress(UnicodeDecodeError):
            content = data.decode(encoding)
            if _ONLY_CHINESE.fullmatch(content) and len(set(content[:1000])) > 4 and _han_share(content[:20_000]) > 0.5:
                return encoding, content
    return None


def _from_hz(data: bytes) -> str | None:
    """他走了 as ~{K{WAKK~}: how the network newsgroups of the nineties sent Chinese in seven bits."""
    if b"~{" not in data or b"~}" not in data or not data.isascii():
        return None
    with contextlib.suppress(UnicodeDecodeError):
        content = data.decode("hz")
        if _han_share(content[:20_000]) > 0.3:
            return content
    return None


def _misread(content: str) -> str:
    """The text of a file that was once read in a Western encoding and saved so: «ä»–èµ°» for 他走."""
    sample = content[:20_000]
    if HAN.search(sample) or sum(1 for character in sample if "\x80" <= character <= "\u2122") * 3 < len("".join(sample.split())):
        return content
    try:
        data = b"".join(bytes((ord(character),)) if ord(character) < 256 else character.encode("cp1252") for character in content)
    except UnicodeEncodeError:
        return content
    for encoding in ("utf-8", "gb18030"):
        with contextlib.suppress(UnicodeDecodeError):
            restored = data.decode(encoding)
            if _han_share(restored[:20_000]) > 0.5 and _private_use_share(restored[:20_000]) <= MAX_PRIVATE_USE_SHARE:
                return restored
    return content


def _mixed_lines(data: bytes) -> str | None:
    """The text of a file put together from parts in UTF-8 and in GB18030, or None when it is no such file."""
    lines, sure = [], [0, 0]
    for line in data.split(b"\n"):
        for place, encoding in enumerate(("utf-8", "gb18030")):
            try:
                text = line.decode(encoding)
            except UnicodeDecodeError:
                continue
            sure[place] += len(HAN.findall(text)) >= 4 and _han_share(text) > 0.5
            lines.append(text)
            break
        else:
            return None
    return "\n".join(lines) if min(sure) >= 3 else None


# The rows of the characters in daily use, with the punctuation before them.
_DAILY = {"gb18030": ((0xA1, 0xA3), (0xB0, 0xD7)), "cp950": ((0xA1, 0xA3), (0xA4, 0xC6))}


def _short_legacy(data: bytes) -> tuple[str, str] | None:
    """A few words in GB18030 or Big5, of which too many bytes read as UTF-8 by chance.

    Taken only when nearly all the characters are common ones: a damaged UTF-8 text read so is full of rare ones.
    """
    for encoding, rows in _DAILY.items():
        try:
            content = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        signs = [character.encode(encoding) for character in content if character >= "\x80"]
        daily = sum(1 for sign in signs if len(sign) == 2 and any(first <= sign[0] <= last for first, last in rows))
        if len(HAN.findall(content)) >= 2 and daily * 10 >= len(signs) * 9:
            return encoding, content
    return None


def _damaged_gb18030(data: bytes) -> tuple[int, int] | None:
    """The first bad byte and the number of bad places of a GB18030 text with a few damaged spots, or None."""
    text = data.decode("gb18030", errors="replace")
    count = text.count("\ufffd")
    if not count or count > max(3, len(text) // 2000) or _private_use_share(text) > MAX_PRIVATE_USE_SHARE:
        return None
    if not HAN.search(text):
        return None
    try:
        data.decode("gb18030")
    except UnicodeDecodeError as error:
        return error.start, count
    return None


# Both UTF-8 spellings drop a byte order mark here, and GB2312 and GBK files are read as GB18030.
_CODEC_FAMILIES = {"utf-8-sig": "utf-8", "gb2312": "gb18030", "gbk": "gb18030"}


def _same_text_codec(first: object, second: str) -> bool:
    """Whether two codec names read the same bytes into the same text, as read_txt_document applies them."""
    return isinstance(first, str) and _CODEC_FAMILIES.get(first, first) == _CODEC_FAMILIES.get(second, second)


# The letters that make four fifths of any Russian text.
_USUAL = frozenset("оеаинтсрвлкмдпу")


def russian_text(data: bytes, least: int = 20) -> str | None:
    """The text of an old Russian file, which names no encoding; a Chinese one has no spaces between words."""
    high = sum(byte >= 0x80 for byte in data)
    if high < least or data.count(b" ") * 15 < high:
        return None
    best, share = "", 0.0
    for codec in ("cp1251", "koi8_r", "cp866", "mac_cyrillic"):
        text = data.decode(codec, "replace")
        if (usual := sum(char in _USUAL for char in text) / high) > share:
            best, share = text, usual
    return best if share >= 0.6 else None


def typed_text(path: Path) -> str:
    """What a person wrote in an editor: UTF-8, UTF-16 as Notepad calls Unicode, or its ANSI, which is Windows-1251 in Russia."""
    data = path.read_bytes()
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        if (russian := russian_text(data, least=4)) is None:
            raise
        return russian


def _codec_family(encoding: str) -> str:
    """One name for every spelling of an encoding that reads a book the same way, such as GBK and gbk."""
    try:
        name = text_codec(encoding)
    except ValueError:
        return encoding
    return _CODEC_FAMILIES.get(name, name)


def _cut_short(error: UnicodeDecodeError, data: bytes) -> bool:
    """Whether the bytes only end in half a character, as a download cut short does."""
    return error.end == len(data) and error.reason in {"unexpected end of data", "truncated data",
                                                       "incomplete multibyte sequence"}


def read_txt_document(path: Path, encoding: str | None = None, *, fingerprint: bool = True) -> TxtDocument:
    if path.suffix.lower() not in (".txt", ".md", ".markdown") or not path.is_file():
        raise ValueError("Для карты нужен обычный файл TXT.")
    data = _read_limited(path, MAX_TXT_BYTES)
    if encoding:
        encoding = text_codec(encoding)
        # GB2312 and GBK files often contain characters only GB18030 has, and GB18030 reads both.
        codec = "gb18030" if encoding in {"gb2312", "gbk"} else encoding
        # Taiwanese files called Big5 often use the cp950 or HKSCS additions. Those are tried only when strict
        # Big5 fails, so a file that reads as Big5 keeps its text.
        fallbacks = ["cp950", "big5hkscs"] if codec == "big5" else []
        content = ""
        while True:
            try:
                content = data.decode(codec)
            except UnicodeDecodeError as exc:
                if _cut_short(exc, data):
                    content = data[:exc.start].decode(codec)
                elif fallbacks:
                    codec = fallbacks.pop(0)
                    continue
                else:
                    raise ValueError(decode_error(exc, encoding)) from None
            break
        alias = None
        if _CODEC_FAMILIES.get(codec, codec) != _CODEC_FAMILIES.get(encoding, encoding):
            # The map and inspect name the codec that read the book; the name asked for stays an alias.
            alias, encoding = encoding, codec
        if encoding in {"utf-8", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"} and content.startswith("\ufeff"):
            content = content.removeprefix("\ufeff")
            # With its mark the book reads as automatic detection reads it, so a map made either way fits.
            alias, encoding = encoding, {"utf-8": "utf-8-sig", "utf-16-le": "utf-16", "utf-16-be": "utf-16",
                                         "utf-32-le": "utf-32", "utf-32-be": "utf-32"}[encoding]
    else:
        alias = None
        if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
            encoding = "utf-32"
        elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            encoding = "utf-16"
        else:
            # Both decode the same; the name tells inspect and the TXT map whether the file has a mark.
            encoding = "utf-8-sig" if data.startswith(codecs.BOM_UTF8) else "utf-8"
        wide = _utf16_without_mark(data) if encoding == "utf-8" else None
        try:
            content = data.decode(encoding) if wide is None else wide[1]
            if wide is not None:
                encoding = wide[0]
            elif (seven := _from_hz(data)) is not None:
                encoding, content = "hz", seven
            elif encoding.startswith("utf-8"):
                content = _misread(content)
        except UnicodeDecodeError as utf8_error:
            if _cut_short(utf8_error, data):
                # A download cut short ends in half a character; that character is lost either way.
                content = data[:utf8_error.start].decode(encoding)
            elif encoding not in ("utf-8-sig", "utf-8"):
                raise ValueError(
                    f"TXT начинается с метки {encoding.upper()}, но дальше повреждён: недопустимые байты на позиции "
                    f"{utf8_error.start}. Исправьте или заново скачайте файл."
                ) from None
            elif encoding == "utf-8" and (one := _utf16_in_one_line(data)) is not None:
                encoding, content = one
            elif (mixed := _mixed_lines(data)) is not None:
                content = mixed
            elif not _mostly_not_utf8(data):
                # The rest of a broken character counts with it.
                content = re.sub("\ufffd+", "\ufffd", data.decode(encoding, errors="replace"))
                damaged = content.count("\ufffd")
                if damaged > len(content) // SOUND_FOR_EACH_LOST and (short := _short_legacy(data)) is not None:
                    encoding, content = short
                elif damaged > len(content) // SOUND_FOR_EACH_LOST:
                    raise ValueError(
                        f"TXT похож на UTF-8, но повреждён: недопустимые байты на позиции {utf8_error.start} "
                        f"(повреждённых мест: {damaged}). Исправьте или заново скачайте файл, а если он не в UTF-8, "
                        "укажите кодировку параметром --encoding."
                    ) from None
            else:
                encoding, content = _decode_legacy_chinese(data, utf8_error)
    # Files joined with cat keep the byte order mark of each part at the start of its first line, where it
    # would hide a chapter heading.
    lines = [part for line in TXT_LINE.findall(_from_page(content)) for part in _paragraphs_of(line.removeprefix("\ufeff"))]
    lines = [line.lstrip("\f") for line in without_pages(lines)]
    return TxtDocument(_headings_apart(lines), encoding, hashlib.sha256(data).hexdigest() if fingerprint else None, alias)


# Lines end only at CR and LF. str.splitlines would also break at form feeds, U+2028 and other separators
# that some files carry inside a paragraph.
TXT_LINE = re.compile(r"[^\r\n]*(?:\r\n|[\r\n])|[^\r\n]+\Z")
# Characters that take no place. A site strews them over its text, so that 林\u200b凡 is no longer found as 林凡.
_NO_WIDTH = re.compile("[\u200b\u2060\ufeff\u00ad]|(?<=[\u3000-\u9fff])[\u200c\u200d]+|[\u200c\u200d]+(?=[\u3000-\u9fff])")
# What is left of a web page in a text saved from it.
_PAGE_TAG = re.compile(r"</?(?:html|body|main|article|section|blockquote|pre|br|p|div|h[1-6]|li|ul|span|font|strong|em|b|i|u|a|center)(?:\s[^<>\n]{0,300})?/?>", re.IGNORECASE)
_LINE_ENDS = re.compile(r"[ \t]{0,40}<(?:br\s*/?|/(?:p|div|h[1-6]|li|ul))\s*>[ \t]*(?:\r\n|[\r\n])?", re.IGNORECASE)
_LINE_OPENS = re.compile(r"(^|[\r\n])?([ \t]{0,40})<(?:p|div|h[1-6]|li|ul)(?:\s[^<>\n]{0,300})?>", re.IGNORECASE)
_PAGE_SIGN = re.compile(r"&(?:nbsp|[lr][ds]quo|hellip|mdash|ndash|middot|quot|amp|[lg]t|emsp|ensp|#[0-9]{2,6}|#x[0-9a-fA-F]{2,5});")
# Not the folder C:\\new.
_WRITTEN_BREAK = re.compile(r"(?:\\r)?\\n(?![A-Za-z])")
_LEFT = 3
# What a whole page saved under the name of a TXT has beside its text.
_WHOLE_PAGE = re.compile(r"\s*(?:<!doctype\s+html|<html[\s>])", re.IGNORECASE)
_NOT_TEXT = re.compile(r"<!--|<!doctype|<(?P<name>head|script|style|noscript)(?=[\s>])", re.IGNORECASE)
# 他走了 between [b] and [/b], as a forum has it. A picture and its address say nothing to a reader.
_FORUM_PICTURE = re.compile(r"\[(img|flash|media|audio|attach)(?:=[^\[\]\n]{0,100})?\][^\[\]\n]{0,300}\[/\1\]", re.IGNORECASE)
_FORUM_NAMES = "b|i|u|s|p|size|color|colour|font|url|email|align|center|left|right|indent|quote|backcolor|float|hide|free|list|td|tr|table|sup|sub|hr|align|postbg|em"
_FORUM_CLOSES = re.compile(rf"\[/(?:{_FORUM_NAMES})\]", re.IGNORECASE)
_FORUM_TAG = re.compile(rf"\[/?(?:{_FORUM_NAMES})(?:=[^\[\]\n]{{1,200}})?\]", re.IGNORECASE)
# \\u4ed6\\u8d70\\u4e86, as a program writes 他走了 down.
_CODED = re.compile(r"(?:\\u[0-9a-fA-F]{4})+")
_CODED_LEFT = 20
# Signs that steer an old printer or end a file of DOS; no reader sees them.
_UNSEEN_SIGNS = re.compile("[\x00-\x08\x0e-\x1f\x7f\x80-\x84\x86-\x9f]")
# A new page or line in the words of other programs. It ends a paragraph only where the next one shows its beginning.
_OTHER_LINE = "[\x0b\x0c\x85\u2028\u2029]"
_OTHER_END = re.compile(rf"(?:(?<=[^\r\n\x0b\x0c\x85\u2028\u2029]){_OTHER_LINE}++(?=[ \t]{{0,40}}(?:\u3000|[ \u00a0]{{4}}|{_HEADING_START}|[\r\n]|\Z))|^[\x0b\x85\u2028\u2029]++)", re.MULTILINE)
# 他 走 了 很 久 ，天 黑 了: the letters of a PDF, one by one.
_SPACED = re.compile(r"(?<=[\u4e00-\u9fff，。、；：！？“”])[ \u00a0](?=[\u4e00-\u9fff，。、；：！？“”])")
_ALONE = re.compile(r"(?<=[ \u00a0])[\u4e00-\u9fff](?=[ \u00a0])")


def _without_scripts(page: str) -> str:
    """A page without its head, scripts and remarks; one that is never closed stays."""
    small, kept, place, endless = page.lower(), [], 0, set()
    for found in _NOT_TEXT.finditer(small):
        closer = f"</{found['name']}" if found["name"] else "-->" if found[0] == "<!--" else ">"
        if found.start() < place or closer in endless:
            continue
        if (end := small.find(closer, found.end())) < 0 or (last := small.find(">", end)) < 0:
            endless.add(closer)
            continue
        kept.append(page[place:found.start()])
        place = last + 1
    return "".join([*kept, page[place:]])


def _decoded(coded: str) -> str:
    """The characters of \\u4ed6\\u8d70; two such codes may make one rare character."""
    data = b"".join(int(code, 16).to_bytes(2, "big") for code in coded.split("\\u")[1:])
    try:
        return data.decode("utf-16-be")
    except UnicodeDecodeError:
        return coded


def _from_page(content: str) -> str:
    """The text without the invisible characters, tags, &nbsp; and spaces that it keeps from a page or a program."""
    content = _UNSEEN_SIGNS.sub("", _NO_WIDTH.sub("", content))
    ending = "\r\n" if "\r\n" in content else "\n"
    if re.search(_OTHER_LINE, content):
        # A page number is known by the sign of a new page at the start of its line.
        content = _OTHER_END.sub(lambda match: ending + ("\f" if "\f" in match[0] else ""), content)
    if "\\u" in content and sum(map(len, _CODED.findall(content))) // 6 > max(_CODED_LEFT, len(HAN.findall(content))):
        content = _CODED.sub(lambda match: _decoded(match[0]), content).replace('\\"', '"').replace("\\/", "/")
    if _WHOLE_PAGE.match(content):
        content = _without_scripts(content)
    if "[/" in content and sum(1 for _ in zip(range(_LEFT), _FORUM_CLOSES.finditer(content))) == _LEFT:
        content = _FORUM_TAG.sub("", _FORUM_PICTURE.sub("", content))
    if (alone := len(_ALONE.findall(content))) > 20 and alone * 2 > len(HAN.findall(content)):
        content = _SPACED.sub("", content)
    if "\\n" in content and (breaks := len(_WRITTEN_BREAK.findall(content))) >= _LEFT and breaks > content.count("\n") + content.count("\r"):
        content = _WRITTEN_BREAK.sub(lambda _: ending, content)
    if "<" in content and sum(1 for _ in zip(range(_LEFT), _PAGE_TAG.finditer(content))) == _LEFT:
        content = _LINE_ENDS.sub(ending, content)
        content = _LINE_OPENS.sub(lambda match: (ending if match[1] is None else match[1]) + match[2], content)
        content = _PAGE_TAG.sub("", content)
    if "&" in content and sum(1 for _ in zip(range(_LEFT), _PAGE_SIGN.finditer(content))) == _LEFT:
        content = _PAGE_SIGN.sub(lambda match: html.unescape(match[0]), content)
    return content


# A text copied from a page may have all its paragraphs in one line, each still with the indent it had: 他走了。　　她来了。
_INDENT_INSIDE = re.compile(r"(?<=\S)[ \t]{0,40}(?=(?:\u3000{2,}|[ \u00a0]{4,})[^\s\u3000])")
_RUN_TOGETHER, _INDENTS = 200, 3
_ONLY_NUMBER = re.compile(rf"\s*第[ \t\u3000]*[{TXT_NUMBER}]+[ \t\u3000]*[章节節回卷部篇集]\s*")


def _paragraphs_of(line: str) -> list[str]:
    if len(line) < _RUN_TOGETHER or len(places := [match.end() for match in _INDENT_INSIDE.finditer(line)]) < _INDENTS:
        return [line]
    ending = line[len(line.rstrip("\r\n")):]
    parts, start = [], 0
    for place in places:
        # 第一章　　初见 is one heading.
        if _ONLY_NUMBER.fullmatch(line, start, place) is None:
            parts.append(line[start:place].rstrip() + (ending or "\n"))
            start = place
    return [*parts, line[start:]]


_WIDE_GAP = r"(?:\u3000{2,}|[ \u00a0]{4,})"
# 第一章 初见　　他走了很久。 · 第一章　　他走了很久。
_HEADING_FIRST = re.compile(rf"(\s*{_HEADING_START}(?:[ \t\u3000]*[^\s。！？!?…，“”][^。！？!?…“”\u3000]{{0,29}}?(?={_WIDE_GAP})|))(?={_WIDE_GAP}[^\s\u3000])")
# 他走了。　　第二章 离别 · 他走了。第二章 离别
_HEADING_LAST = re.compile(rf"(?<=[。！？!?…”])[ \t\u3000]*(?={_HEADING_START}[^。！？!?…，,“”]{{0,30}}\s*$)")
_HEADINGS_INSIDE = 3


def _headings_apart(lines: list[str]) -> list[str]:
    """Put a heading that shares its line with the story on a line of its own, where a book has it so again and again."""
    first = {index: match.end() for index, line in enumerate(lines) if "第" in line[:60] and (match := _HEADING_FIRST.match(line))
             and TXT_SENTENCE_END.search(line, match.end())}
    last = {index: match.start() for index, line in enumerate(lines) if "第" in line[-60:] and index not in first
            and (match := _HEADING_LAST.search(line, max(0, len(line) - 60)))}
    places = {**(first if len(first) >= _HEADINGS_INSIDE else {}), **(last if len(last) >= _HEADINGS_INSIDE else {})}
    if not places:
        return lines
    ending = next((line[len(line.rstrip("\r\n")):] for line in lines if line.endswith(("\r", "\n"))), "\n")
    return [part for index, line in enumerate(lines)
            for part in ((line[:places[index]].rstrip() + ending, line[places[index]:]) if index in places else (line,))]
