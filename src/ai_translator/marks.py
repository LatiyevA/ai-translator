"""Slips of the typesetting of a Russian text: marks that stand twice or in the wrong place, and paragraphs of another language."""

import re

# No Russian word has these letters; «і» of the old spelling stands beside «ѣ» or «ъ» at the end of a word.
_FOREIGN = re.compile(r"[а-яё'’]*[іїєґўјљњћђџѓќ][а-яёіїєґўјљњћђџѓќ'’]*", re.IGNORECASE)
_OLD = re.compile(r"[ѣѳѵ]|ъ(?!\w)", re.IGNORECASE)
_ALIEN_WORDS = 2

_SLIPS = (
    (re.compile(r"\w[«»\")]*\s+[,;](?=\s|$|[а-яёА-ЯЁ])|\w\s+[.!?:](?=\s+[А-ЯЁ«—]|$)"), "Лишний пробел перед знаком"),
    (re.compile(r"[а-яё]{2,}[,;][а-яё]+|[а-яё]{2,}[.!?…][А-ЯЁ][а-яё]+"), "Нет пробела после знака"),
    (re.compile(r"\w*\s*(?:,\s*,|;\s*;|:\s*:|,\s*\.(?!\.)|\.\s*,(?<!\w\.,)|[!?]\s*,(?=\s+[А-ЯЁ])|;\s*[.,]|,\s*[;:])"), "Два знака вместо одного"),
    (re.compile(r"[а-яё]{3,}\.\.(?!\.)"), "Две точки вместо одной или трёх"),
    (re.compile(r"\w*[。，！？；：「」『』、《》【】～]+"), "Китайский знак в русском тексте"),
    (re.compile(r"^[—–]\s[^—–«»]*[?!…]\s(?:спроси|сказа|ответи|крикну|воскликну|прошепта|добави|пробормота|закрича|вздохну|усмехну)л(?:а|и|ся|ась)?\s(?:он|она|они|[А-ЯЁ][а-яё]+)(?!\w)"), "Нет тире перед словами автора"),
    (re.compile(r"(?:^|\s)[-–—]\s[-–—](?=\s)|[-–—]{2,}(?=\s)"), "Два тире подряд"),
    (re.compile(r"[«„]\s+\w+|\w+\s+[»]|\(\s+\w+|\w+\s+\)"), "Лишний пробел внутри кавычек или скобок"),
    (re.compile(r"\w[\w»]*\s(?:-(?=\w)|(?<!\w)-\s)\w+"), "Дефис вместо тире"),
    (re.compile(r"[а-яё]{2,}-\s+(?!(?:и|или|либо|а|да|до|но)\s)[а-яё]{2,}"), "Слово разорвано"),
    (re.compile(r"[а-яё]{2,}[»\")]*[.!?…]+[»\")]*\d{1,3}(?=\s|$)|[а-яё]{3,}\d{1,2}(?=[\s.,!?]|$)"), "Осталась цифра, должно быть от сноски"),
)


def slip_of_marks(text: str) -> str | None:
    """What is wrong with the marks of this text, and where."""
    for pattern, reason in _SLIPS:
        if (found := pattern.search(text)) is not None:
            start, end = found.span()
            while start and not text[start - 1].isspace() and found.end() - start < 24:
                start -= 1
            return f"{reason}: «{text[start:end].strip()}»."
    return None


def other_language(text: str) -> str | None:
    """The words by which a Ukrainian, Belarusian or Serbian text shows."""
    words = list(dict.fromkeys(word for word in _FOREIGN.findall(text) if len(word) > 1))
    if len(words) < _ALIEN_WORDS or _OLD.search(text):
        return None
    return ", ".join(words[:3])
