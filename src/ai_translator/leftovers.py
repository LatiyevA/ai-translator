"""What a model or a translator says about the translation inside the translation: «Вот перевод:», a note, a second variant, a tag."""

import re
from functools import lru_cache

_NOTE = r"(?<!\w)(?:примечани[ея]|прим\.?|комментари[йи]|заметк[аи]|от)\s*(?:пер\.|перев\.|переводчика|переводчицы|редактора|ред\.)"
_ABOUT_AI = re.compile("人工智能|机器人|智能|语言模型|[AＡaａ][IＩiｉ]|系统|程序|电脑")
# The patterns below that stand before the text and after it.
_BEFORE, _AFTER = (0, 1, 3), (8, 9)
_FENCE, _CYRILLIC = re.compile(r"\s*```(?:[a-z]*\s*\n)?\s*"), re.compile("[А-Яа-яЁё]")
# A list of a book has such numbers too, so only the original tells whose they are.
_NUMBERED, _NUMBER = re.compile(r"\s*\d{1,3}[.)]\s+(?=[—«\"]?\s*[А-ЯЁ])"), re.compile("[0-9０-９①-⑳]|[一二三四五六七八九十]+[、.．:：]|[第首其]")
# What the pattern finds, and what of the original explains it.
_SAID: tuple[tuple[str, str], ...] = (
    (r"^\W*(?:(?:конечно|разумеется|хорошо|да|готово|отлично)\W+)?(?:вот|ниже(?:\s+привед[её]н\w*)?|прив[оё]жу)\s+(?:(?:ваш|мой|литературный|художественный|готовый|полный|этот|русский|исправленный|отредактированный)\s+)*(?:перевод|вариант\s+перевода|перев[её]денн\w+\s+текст)\w*(?:\s+[^:.!]{1,60})?[:.!]",
     "译|翻"),
    (r"^\W*(?:(?:художественный|литературный|исправленный)\s+)?перевод(?:\s+(?:на\s+русский(?:\s+язык)?|текста|абзаца|фрагмента|отрывка))*\s*:", "译|翻"),
    (r"^\W*(?:текст|оригинал|исходный\s+текст|исходник|ответ|результат|отредактированный\s+текст|исправленный\s+текст)\s*:", "文|字|原|答|结果|回"),
    (r"^\W*(?:sure|certainly|of course|here(?:['’]s|\s+is|\s+are)|translation|translated text|russian translation|output|note)\b[^а-яё]{0,60}[:!,]", "[A-Za-zＡ-Ｚａ-ｚ]"),
    (_NOTE, "译|注|编|按"),
    (r"\b(?:дословно|буквально|букв\.|досл\.|дословный\s+перевод|буквальный\s+перевод)\s*(?::|—\s*[«\"])", "字面|直译|原话|逐字|一字"),
    (r"[\[(<]\s*(?:неразборчиво|нрзб\.?|перевод\s+\w+|текст\s+(?:отсутствует|обрывается|пропущен\w*|не\s+\w+)|пропуск|пропущено|далее\s+\w+|конец\s+(?:перевода|фрагмента|отрывка)|без\s+перевода|не\s+переведено|продолжение|сокращено)\s*[^\])>]{0,40}[\])>]",
     r"[（(\[【［].*[）)\]】］]|模糊|看不清"),
    (r"(?:вариант|версия)\s*(?:№\s*)?[12](?:\s*\([^)]*\))?\s*:", "方案|版本|选项|[一二]版|[12１２]"),
    (r"(?:надеюсь|если|дайте|сообщите|обращайтесь|готов\w*)[^.!?]{0,60}(?:перевод\w*|правк\w+|уточнени\w+)[^.!?]{0,60}[.!?]?\s*$", "译|翻|改|修|稿"),
    (r"(?:продолжить|продолжать|сделать|выполнить|хотите)\W+(?:\w+\W+){0,4}(?:перевод\w*|следующ\w+\s+(?:фрагмент|абзац|отрывок))\b[^.!?]{0,40}\?\s*$", "译|翻"),
    (r"(?:пользователь|вы)\s+(?:просит|просите|попросили?|прислали?)\W+(?:\w+\W+){0,3}(?:перевести|перевод\w*)", "译|翻"),
    (r"\bкак\s+(?:ии|языковая\s+модель|искусственный\s+интеллект|нейросеть|ассистент)[,\s]+я\b", _ABOUT_AI.pattern),
    (r"(?:не\s+могу|невозможно|не\s+буду)\s+(?:\w+\s+){0,2}(?:перевести|помочь\s+с\s+(?:этим\s+)?запросом|выполнить\s+(?:этот\s+)?запрос)", "译|翻"),
    (r"\b(?:i['’]?m\s+sorry|i\s+can(?:no|['’])t|as\s+an\s+ai|the\s+user|let\s+me|we\s+need\s+to)\b", "[A-Za-zＡ-Ｚａ-ｚ]"),
    (r"</?(?:p|br|b|i|em|strong|span|div|think|text|ru|translation|source|target)\b[^<>]{0,60}/?>|&(?:nbsp|amp|quot|lt|gt|laquo|raquo|mdash|ndash|hellip|#\d{2,5});", r"[<＜&]"),
    (r"```\w*|^\s*[{\[]\s*\"\w+\"\s*:|\"\s*\}\s*$", r"[{`]"),
    (r"\*\*(?=[«\"—\w])[^*]{1,60}|^\s*#{1,6}\s+(?=\w)", "[*＊#＃]"),
    (r"\\[nrt](?![a-z])|\\u[0-9a-f]{4}|\\\"", r"\\"),
    (r"(?<![\w/])[а-яё]{4,}\s?/\s?[а-яё]{4,}(?![\w/])", "[/／|｜、]"),
    (r"�+|(?:Ð|Ñ)[\w‚-™°-¿]{1,3}(?:Ð|Ñ)|(?:Р[°-ї]|С[Ѐ-Џ‚-™]){3,}", "�"),
)


@lru_cache(maxsize=1)
def _patterns() -> list[tuple[re.Pattern[str], re.Pattern[str]]]:
    return [(re.compile(said, re.IGNORECASE), re.compile(told)) for said, told in _SAID]


@lru_cache(maxsize=1)
def _any() -> re.Pattern[str]:
    # One look tells that a paragraph has none of them, as nearly all have.
    return re.compile("|".join(f"(?:{said})" for said, _ in _SAID), re.IGNORECASE)


def without_talk(text: str, source: str = "") -> str:
    """The text without «Вот перевод:» before it, the hopes of the model after it and the fence around it."""
    if "```" in text and "`" not in source:
        text = _FENCE.sub("", text).strip()
    for said in (_patterns()[number] for number in _BEFORE):
        if (found := said[0].match(text)) and not (source and said[1].search(source)) and _CYRILLIC.search(text, found.end()):
            text = text[found.end():].lstrip(" \n*")
    for said in (_patterns()[number] for number in _AFTER):
        if (found := said[0].search(text)) and found.start() and not (source and said[1].search(source)) \
                and text[:found.start()].rstrip().endswith((".", "!", "?", "…", "»", ")")) and _CYRILLIC.search(text[:found.start()]):
            text = text[:found.start()].rstrip()
    return text


def is_note(words: str) -> bool:
    return re.match(_NOTE, words, re.IGNORECASE) is not None


def not_the_book(source: str, translation: str) -> str | None:
    """The words of the translation that are about the translation itself; ``source`` is empty when there is no original."""
    if source and (number := _NUMBERED.match(translation)) and _NUMBER.search(source) is None:
        return number[0].strip()
    if _any().search(translation) is None:
        return None
    for said, told in _patterns():
        if (found := said.search(translation)) and not (source and told.search(source)):
            return found[0].strip()[:60]
    return None
