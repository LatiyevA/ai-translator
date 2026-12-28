"""«Не» that the translation has lost: 我不同意 as «Я согласен»."""

import re

from .numerals import _simplified, plain_words

# A denial and the words that say the very same without «не». 我不会忘记 as «Я буду помнить» is a good translation,
# so only the denied verb itself is looked for.
_VERBS = [(re.compile(denied), re.compile(rf"(?<![а-яё])(?:{stated})(?![а-яё])", re.IGNORECASE)) for denied, stated in (
    ("不同意|不答应|没答应|没有答应|没同意|没有同意", r"соглас\w*"),
    ("不(?:认识|知道|晓得)", r"(?:у?зна(?:ю|ешь|ет|ем|ете|ют|л|ла|ли)|знаком\w*)"),
    ("没(?:有)?死(?!心|透|绝|人)", r"(?:умер|умерла|умерли|погиб\w*|м[её]ртв\w*)"),
    ("不(?:喜欢|爱)(?=[他她它你您我这那]|[，。！…]|$)", r"(?:нрав\w+|люб(?:лю|ишь|ит|им|ите|ят|ил|ила|или))"),
    ("不(?:相信|信(?!任|号|仰|用|封))|没(?:有)?相信", r"(?:по)?(?:верю|веришь|верит|верим|верите|верят|верил|верила|верили)"),
    ("不(?:是|会)?(?:害怕|怕|畏惧)|没(?:有)?害怕|别怕", r"(?:ис)?(?:боюсь|бойся|бойтесь|боится|боятся|боимся|боялся|боялась|боялись|пугался|пугалась|пугались|страшно)"),
    ("没(?:有)?受伤", r"(?:ранен|ранена|ранены|ранило)"),
    ("没(?:有)?(?:看见|看到|见过|见到)|看不[见到]", r"(?:у)?(?:вижу|видишь|видит|видим|видите|видят|видел|видела|видели|видывал\w*)"),
    ("没(?:有)?(?:听见|听到|听说|听说过)|听不[见到]", r"(?:у)?(?:слышу|слышишь|слышит|слышим|слышите|слышат|слышал|слышала|слышали|слыхал\w*)"),
    ("不(?:明白|懂|理解)(?!事)|没(?:有)?(?:听懂|明白)|听不懂", r"(?:понимаю|понимаешь|понимает|понимаем|понимаете|понимают|понимал\w*|понял\w*|пойм[уёе]\w*)"),
    ("不承认|没(?:有)?承认", r"призна(?:ю|[её]т|ют|л|ла|ли|лся|лась|лись|юсь|[её]тся)"),
    ("没(?:有)?来(?!得|及|由|头)", r"(?:при(?:ш[её]л|шла|шли|ехал|ехала|ехали))"),
    ("不(?:会|能)来(?!得|及|了)", r"при(?:д\w+|ед\w+)"),
    ("不后悔", r"(?:по)?жале\w+|раскаива\w+"),
    ("没(?:有)?(?:回答|答话)", r"(?:ответил|ответила|ответили|отвечал\w*)"),
    ("(?<!特)别(?:走|去)(?!得|的|远|了)", r"(?:уходи|уходите|иди|идите|ступай|ступайте)"),
    ("(?<!特)别哭", r"(?:по)?плачь(?:те)?"),
    ("不(?:会)?(?:杀|伤害)|没(?:有)?杀", r"уби(?:л|ла|ли)|убью|убь[её]т|убива\w+"),
)]
# 去不去 asks, 不得不去 and 没有不想 say yes, 不是…就是 chooses.
_SAID_YES = re.compile("(.)[不没]\\1|不得不|非[^，。]*不|[不没无未莫][^，。！？]{0,6}不|不(?:但|仅|只|光|管|论|如|料|禁|由|妨)|除非|只有|否则|要不|才|难道|何|岂|哪|怎|谁|什么|[吗呢]|差不|是不")
_DENIES = re.compile(r"(?<![а-яё])(?:н[еи]\w*|без\w*|бес\w*|отказ\w*|отриц\w*|против\w*|едва|вряд|разве|впервые|хватит|переста\w*|раздумал\w*|передумал\w*|сомнева\w*|мало|плохо|трудно|кто|как)(?![а-яё])", re.IGNORECASE)


def lost_negation(source: str, translation: str) -> str | None:
    """Why a denial should be compared with the original: the translation states what the original denies."""
    written_source = _simplified(source)
    source = plain_words(written_source)
    # In a long paragraph another sentence may speak of the same thing.
    if len(source) > 60 or len(translation) > 400 or "?" in translation or "？" in source or "?" in source \
            or _SAID_YES.search(source) or _DENIES.search(translation):
        return None
    for denied, stated in _VERBS:
        # 他死了，我没死: what is stated may belong to the other person.
        if (found := denied.search(source)) and found[0][-1] not in source[:found.start()] + source[found.end():] \
                and (written := stated.search(translation)):
            return f"В оригинале отрицание ({written_source[found.start():found.end()]}), а в переводе «{written[0].lower()}» без «не»."
    return None
