"""The headings, the paragraphs and the lines of a site in a TXT."""

import re
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from .markup import HAN
from .numerals import _integer

TXT_NUMBER = "〇零一二三四五六七八九十百千万两兩壹贰貳叁參肆伍陆陸柒捌玖拾佰仟0-9０-９"
# Separators that may follow a chapter number: punctuation, brackets, dots and dashes used by Chinese typesetters.
TXT_SEPARATOR = r"\s:：、.．·・•—–―－\-~～_＿|｜,，(（\[【《〈「『〔)）\]】》〉」』〕"
TXT_SEPARATOR_CHARACTERS = " \t\u3000:：、.．·・•—–―－-~～_＿|｜,，"
# Some typesetters put spaces around the number: 第 1 章.
TXT_HEADING = re.compile(rf"第[ \t\u3000]*([{TXT_NUMBER}]+)[ \t\u3000]*([章节節回卷部篇集])(?=$|[{TXT_SEPARATOR}])")
# In a short line a numbered heading may run straight into its title: 第七章风起云涌. A particle or pronoun
# after the number means a sentence that mentions a chapter instead: 第二章里他才明白.
TXT_BARE_HEADING = re.compile(
    rf"第[ \t\u3000]*([{TXT_NUMBER}]+)[ \t\u3000]*([章节節回卷部篇集])(?![里裡中内內的是讲講说說就了也都又才还還和与與跟之所以已经經])"
)
TXT_SPECIAL_HEADING = re.compile(
    rf"(?:序章|序言|序|前言|引言|楔子|引子|尾声|尾聲|后记|後記|后序|後序|终章|終章|完本感言|完[结結]感言|大[结結]局|[结結]局|尾章|最[终終]章|最[后後]一章|[间間]章|幕[间間]|特[别別]篇|外[传傳]|跋|附[录錄]|作品相[关關]|人物介[绍紹]|内容简介|內容簡介|作品简介|简介|簡介"
    rf"|番外篇?[{TXT_NUMBER}]*|卷[{TXT_NUMBER}]+|[上中下]卷)"
    rf"(?=$|[{TXT_SEPARATOR}])"
    # Of a play, a comic or a storyteller's tale. 第一幕，他 is a sentence.
    rf"|第[ \t\u3000]*[{TXT_NUMBER}]+[ \t\u3000]*[话話幕折](?=$|[\s:：·「『（(])"
)
TXT_LATIN_HEADING = re.compile(r"(?:chapter|глава)\s+(?:[0-9]+|[ivxlcdm]+)\b", re.IGNORECASE)
# A volume, 第一卷 风起, but not a chapter named with its volume, 第一卷 第三章.
TXT_VOLUME = re.compile(rf"(?:第[ \t\u3000]*[{TXT_NUMBER}]+[ \t\u3000]*[卷部集篇]|卷[{TXT_NUMBER}]+|[上中下]卷)"
                        rf"(?!.*第[ \t\u3000]*[{TXT_NUMBER}]+[ \t\u3000]*[章节節回])")
TXT_SENTENCE_END = re.compile(r"[。！？!?；;…]")
TXT_SHORT_HEADING = 30
CHAPTER_KINDS = frozenset("章回")
SECTION_KINDS = frozenset("节節")
_HEADING_START = rf"第[ \t\u3000]*[{TXT_NUMBER}]+[ \t\u3000]*[章节節回]"


def _short_heading(core: str) -> bool:
    return len(core) <= TXT_SHORT_HEADING and not TXT_SENTENCE_END.search(core)


# A title may end in an exclamation or a question: 第十章不要啊！ · 第三章你是谁？
TXT_TITLE_END = re.compile(r"[？！?!…]+$")
# A numbered heading may sit in brackets, 【第一章】, or after the word 正文 that opens the story, or after the volume
# names that Qidian gives by default and downloaders copy in: 正文卷, VIP卷.
# Sites also set headings off with marks: ☆、第一章 · ==第一章==
TXT_HEADING_PREFIX = re.compile(r"(?:[☆★◆◇■□●○※＊*=＝#—–\-~～]+[、\s]*)?(?:(?:正文|VIP)(?:卷|章[节節])?[\s:：]*|[【\[〔「『《〈(（]\s*)?")
TXT_CLAUSE_SEPARATORS = "，,、"


def _numbered_heading(core: str) -> re.Match | None:
    if prefix := TXT_HEADING_PREFIX.match(core):
        core = core[prefix.end():]
    if (match := TXT_HEADING.match(core)) is not None:
        # 第二节，是体育课。 is a sentence about a lesson: after a comma the line must still read as a heading.
        if core[match.end():match.end() + 1] in TXT_CLAUSE_SEPARATORS and not _short_heading(core):
            return None
        return match
    return TXT_BARE_HEADING.match(core) if _short_heading(TXT_TITLE_END.sub("", core)) else None


def txt_auto_title(line: str) -> str | None:
    # A zero-width space or a stray byte order mark is invisible and says nothing about the line.
    core = line.strip().strip("\u200b\ufeff").strip()
    if len(core) > 120:
        return None
    if _numbered_heading(core) or _short_heading(core) and (
            TXT_SPECIAL_HEADING.match(core) or TXT_LATIN_HEADING.match(core)):
        return core
    return None


# 1、初见 · 02 初见 · （三）初见 · 12: a heading only in a book that counts its chapters so from the first to the last.
_COUNTED_LINE = re.compile(r"(?:[☆★◆◇■□●○※＊*=＝#—–\-~～]+[、\s]*)?(?P<open>[（(【\[]?)\s*(?:(?P<digits>[0-9０-９]{1,4})|(?P<han>[〇零一二三四五六七八九十百千]{1,7}))"
                           r"(?P<mark>\s*[)）】\]、.．:：]|(?=\s)|$)(?![0-9０-９])")
# As much text as a chapter has at the very least, and as a book of few chapters may have in each.
_COUNTED_LEAST, _COUNTED_MOST = 150, 40_000


def _counted_titles(lines: list[str]) -> dict[int, str]:
    """The headings, by line from 1, of a book that numbers its chapters without 第…章: 1、初见, 2、离别 and so on."""
    styles: dict[tuple[bool, bool, str], list[tuple[int, int]]] = {}
    amounts, written = [], 0
    for index, line in enumerate(lines):
        amounts.append(written)
        core = line.strip()
        match = _COUNTED_LINE.match(core) if len(core) <= TXT_SHORT_HEADING else None
        if match is None or TXT_SENTENCE_END.search(TXT_TITLE_END.sub("", core)) or core[match.end():].strip()[:1] in tuple(TXT_CLAUSE_SEPARATORS):
            written += len(HAN.findall(line))
            continue
        style = match["han"] is None, bool(match["open"]), match["mark"].strip()
        styles.setdefault(style, []).append((index, int(match["digits"]) if match["digits"] else _integer(match["han"])))
        written += len(HAN.findall(line))

    def without_lists(places: list[tuple[int, int]]) -> list[tuple[int, int]]:
        """A list inside a chapter, 1、带刀 2、带水, stands line by line and has no text between."""
        kept: list[tuple[int, int]] = []
        run: list[tuple[int, int]] = []
        for place in [*places, (len(lines), -1)]:
            if run and place[1] == run[-1][1] + 1 and amounts[place[0]] - amounts[run[-1][0]] < _COUNTED_LEAST:
                run.append(place)
                continue
            if len(run) == 1 or run and run[0][1] != 1:
                kept += run
            run = [place]
        return kept

    def chain(places: list[tuple[int, int]]) -> list[int]:
        found: list[int] = []
        last = 0
        for position, (index, number) in enumerate(places):
            if found and amounts[index] - amounts[found[-1]] < _COUNTED_LEAST:
                continue
            if number == last + 1 or not found and number == 0:
                found.append(index)
                last = number
            elif number == 1 and last >= 3:
                # The next volume counts from one again.
                following = next((later for later, value in places[position + 1:] if value == 2), None)
                if following is not None and amounts[following] - amounts[index] >= _COUNTED_LEAST:
                    found.append(index)
                    last = 1
        return found

    best = max(map(chain, map(without_lists, styles.values())), key=len, default=[])
    if len(best) < 3 or written > len(best) * _COUNTED_MOST:
        return {}
    return {index + 1: lines[index].strip() for index in best}


def txt_auto_titles(lines: list[str]) -> dict[int, str]:
    """The headings of a TXT by line from 1."""
    titles = {index: title for index, line in enumerate(lines, 1) if (title := txt_auto_title(line)) is not None}
    if sum(_numbered_heading(title) is not None or TXT_LATIN_HEADING.match(title) is not None for title in titles.values()) < 2 \
            and (counted := _counted_titles(lines)):
        return dict(sorted({**counted, **titles}.items()))
    found = titles if any(map(_numbered_heading, titles.values())) else _named_titles(lines) or titles
    signed = {index: match[2] for index, line in enumerate(lines, 1) if (match := SIGNED_HEADING.fullmatch(line.strip())) is not None and HAN.search(match[2])}
    return signed if len(signed) >= 2 and len(signed) > len(found) else found


# «# 雪夜»: a heading with the sign of Markdown, for chapters that have a name and no number. «#雪夜» is a tag.
SIGNED_HEADING = re.compile(r"(#{1,6})[ \t\u3000]+(\S.{0,118}?)[ \t#]*")


# 雪夜 第1章 初见 · 《雪夜》第1章 初见: the name of the book before every heading.
_NAMED_HEADING = re.compile(rf"([^\s，。！？“”][^，。！？“”]{{0,29}}?)[ \t\u3000_-]*{_HEADING_START}")


def _named_titles(lines: list[str]) -> dict[int, str]:
    found: dict[str, dict[int, str]] = {}
    for index, line in enumerate(lines, 1):
        core = line.strip()
        if "第" in core[:32] and (match := _NAMED_HEADING.match(core)) is not None and _short_heading(core):
            found.setdefault(match[1].strip(), {})[index] = core
    if not found:
        return {}
    best = max(found.values(), key=len)
    return best if len(best) >= 3 and len(best) * 5 >= 4 * sum(map(len, found.values())) else {}


def _counted_anchors(lines: list[str]) -> dict[int, str] | None:
    """The headings of a book that only counts its chapters; None where every heading is known by its own words."""
    titles = txt_auto_titles(lines)
    return titles if any(txt_auto_title(title) is None for title in titles.values()) else None


def txt_number_gaps(anchors: dict[int, str]) -> list[tuple[int, int, int]]:
    """Report jumps between recognizable headings of the same kind.

    Each kind keeps its own last number, so a volume line between chapters does not hide a missing chapter, and
    第一卷 第五章 is read as chapter five of volume one.
    """
    gaps = []
    last: dict[str, int] = {}
    for line, title in sorted(anchors.items()):
        for number, kind in _heading_numbers(title):
            if kind in last and number > last[kind] + 1:
                gaps.append((line, last[kind], number))
            last[kind] = number
    return gaps


def _heading_numbers(title: str) -> Iterator[tuple[int, str]]:
    """第一卷 第五章 has the numbers 1 and 5, each with its kind, 卷 and 章."""
    core = title.strip()
    for _ in range(4):
        match = _numbered_heading(core)
        if match is None:
            return
        digits, kind = match.groups()
        yield _integer(digits.translate(str.maketrans("兩貳參陸", "两贰叁陆"))), kind.replace("節", "节")
        core = core[match.end():].lstrip(TXT_SEPARATOR_CHARACTERS)


# Lines that download sites and serial platforms add around a story. Each pattern has to cover the whole line, and
# the line must be short, so a sentence of the story that mentions a site stays.
_SITE_ADDRESS = r"(?:https?://|www[.．。])\S+|[A-Za-z0-9-]+[.．。](?:com|net|org|cc|info|xyz|la|tw|cn|me)\b"
# (www.biquge.com) · 【笔趣阁www.biquge.com】 · （本章未完，请翻页） · w w w . b i q u . c o m
_SITE_NOTE = (rf"[（(【\[][^（()）【】\[\]。“”]{{0,16}}(?:{_SITE_ADDRESS.replace(chr(92) + 'S+', '[A-Za-z0-9./-]+')})[^（()）【】\[\]“”]{{0,16}}[)）】\]]"
              r"|[（(【\[]\s*本章未完[^（()）【】\[\]“”]{0,20}[)）】\]]"
              r"|w {1,3}w {1,3}w {0,3}[.．。](?: {0,3}[a-z0-9]){2,24} {0,3}[.．。] {0,3}(?:c {0,3}o {0,3}m|n {0,3}e {0,3}t|o {0,3}r {0,3}g|c {0,3}c|l {0,3}a)(?![A-Za-z])")
TXT_SITE_LINE = re.compile("|".join((
    r"[（(【\[]?\s*本章(?:完|完结|完結)\s*[)）】\]]?",
    r"[（(【\[]?\s*(?:本章)?未完待[续續]\S{0,10}?\s*[)）】\]]?",
    r"[（(【\[]?\s*本章未完，?(?:请|請)?[点點][击擊]下一[页頁]\S{0,12}?\s*[)）】\]]?",
    rf"(?:{_SITE_ADDRESS})", _SITE_NOTE,
    rf"(?=.*(?:{_SITE_ADDRESS}))(?=.*(?:小[说說]|[阅閱][读讀]|下[载載]|首[发發]|更新|最新|域名|网址|網址|书友|書友|[访訪][问問]|收藏)).*",
    r"(?:天才)?一秒[钟鐘]?[记記]住.*", r"[请請][记記]住本(?:站|书|書).*", r"手[机機](?:用户|用戶|版|阅读|閱讀).{0,12}(?:访问|訪問|浏览|瀏覽|阅读|閱讀).*",
    r"[（(【\[]?\s*(?:PS|ps|Ps)?[:：.。\s]*(?:求|跪求|继续求|繼續求)(?:月票|推荐票?(?!信)|推薦票?(?!信)|收藏|订阅|訂閱|打赏|打賞)[^。]{0,24}[。！!~～)）】\]]*",
    # The author's words to the readers of a serial.
    r"[（(【\[]?\s*(?:PS|ps|Ps|P\.S)[\d]*\s*[:：.。，,\s]\s*(?=.*(?:更|票|[订訂][阅閱]|收藏|[请請]假|新[书書]|[打赏賞]{2}|作者|[书書]友|本[书書]|感[谢謝])).*",
    r"[（(【\[]?\s*作者(?:有[话話](?:要)?[说說]|的[话話]|[说說])\s*[:：].*",
    r"[（(【\[]?\s*感[谢謝].{0,30}(?:打[赏賞]|月票|推[荐薦]票|[订訂][阅閱]|(?:[书書]友|[读讀]者)[^。，]{0,8}支持).{0,12}", r"[（(【\[]\s*感[谢謝].{0,16}支持.{0,4}[)）】\]]",
    r"[（(【\[]\s*(?:今[日天])?第[一二三四五六七八九十0-9]{1,3}更(?![夫天鼓梆时時]).{0,16}[)）】\]]", r"第[一二三四五六七八九十0-9]{1,3}更(?:送到|送上|奉上|到了|来了|來了|[，,]\s*求(?![见見婚饶饒救助人你])).{0,20}",
    r"[（(【\[]?\s*(?:今[日天]|明[日天]|今晚)(?:[还還][有是])?(?:恢[复復].?.?更|[两兩1-6]更|[请請]假一天|[请請]假)(?!.*(?:再去|去|回|学校|上班|公司)).{0,16}",
    r"新[书書](?:《.{1,20}》)?(?:已)?(?:上[传傳]|[发發][布佈]|[开開][张張坑]|上架)[，,。！!].{0,24}(?:收藏|支持|推[荐薦]|月票|[订訂][阅閱]).{0,8}",
    # One request after another, and what was put out today.
    r"[（(【\[]?\s*(?:新[书書]|[跪]|再次|继续|繼續|厚[颜顏])?(?:[跪]?求(?:支持|收藏|[鲜鮮]花|[评評][价價]票?|月票|推[荐薦]票?|票票?|追[读讀]|[订訂][阅閱]|自[订訂]|全[订訂]|首[订訂]|[书書][评評]|[评評]论|[评評]論|打[赏賞]|五星|好[评評]|[点點][赞讚]|催更|包[养養]|[关關]注)[\s，,、！!~～。]*){2,}[)）】\]]?",
    r"新[书書]求(?:支持|收藏|票票?|推[荐薦]票?|月票|追[读讀])[！!~～。]*",
    r"[（(【\[]?\s*(?:[^，。！？!?“”]{1,8}[，,])?(?:今[日天晚])?(?:的)?第?[一二三四五六七八九十0-9]{1,3}更(?:完[毕畢]|[送奉]上|到)?[，,！!\s]{0,2}(?:跪|继续|繼續)?求(?:月?票票?|推[荐薦]票?|[订訂][阅閱]|收藏|支持|追[读讀])[！!~～。]*\s*[)）】\]]?",
    r"[（(【\[]?\s*(?:今[日天晚])(?:的)?(?:只有?|就|共|一共|先)[两兩一二三四五六七八九十0-9]{1,2}更(?!天).{0,16}[)）】\]]?", r"[（(【\[]?\s*(?:今[日天晚])?(?:的)?更新(?:已)?(?:完[毕畢]|到此(?:[结結]束|[为為]止)|[结結]束|晚了|[迟遲]了|延[迟遲]|推[迟遲])[^“”]{0,16}[)）】\]]?",
    r"(?:抱歉|不好意思|[对對]不起|各位[书書]友|[书書]友[们們]|[亲親][爱愛]的[书書]友[们們]?|[读讀]者[们們])[，,：:].{0,24}(?:更新|加更|[补補]更|[断斷]更|卡文|存稿).{0,16}", r"卡文了?[，,。！!].{0,16}",
    r"[（(【\[]?\s*(?:本章.{0,8})?二合一(?:大)?(?:章[节節]?)?(?:[，,！!\s].{0,12})?\s*[)）】\]]", r"二合一大?章[节節]?(?:[，,！!\s].{0,12})?",
    r"[（(【\[]?\s*(?:[这這]是|本章)?[为為].{0,4}(?:盟主|舵主|堂主|[护護]法|[长長]老|[执執]事|掌[门門]|[书書]友|[宗]师|打[赏賞]).{0,24}(?:加更|的?打[赏賞]).{0,8}[)）】\]]?",
    r"[（(【\[]?\s*(?:感[谢謝]|多[谢謝]|[谢謝]{1,2}).{0,16}(?:月票|推[荐薦]票|打[赏賞]|[订訂][阅閱]|起[点點][币幣]|追[读讀]|[书書]评).{0,10}[)）】\]]?",
    r"(?:明[日天]|今晚)?[继繼][续續][。！!，,]\s*(?:跪)?求(?:月?票票?|收藏|[订訂][阅閱]|支持)[^“”]{0,10}",
    # Groups of readers, pleas for the licensed copy and what a pirate site adds.
    r"[（(【\[]?\s*(?:本?[书書]|[书書]友|[读讀]者|粉[丝絲]|[官]方|交流|[讨討][论論]|[QqＱ]{1,2}|扣扣)(?:交流|[书書]友|[读讀]者|粉[丝絲]|[讨討][论論])?(?:[QqＱ]{1,2})?群(?:[号號])?\s*[:：]?\s*[0-9]{5,12}.{0,20}",
    r"(?:(?:[请請]|[欢歡]迎|大家|可以)?(?:[关關]注|[扫掃][码碼]|搜索|添加|加)[^，。]{0,6})?(?:微信)?公[众眾][号號](?:\s*[:：“「【《].{1,40}|[，,].{0,20}|[。！!]?)(?<=.{6})",
    r"(?=.*(?:正版|首[发發]))(?=.*(?:[请請]|支持|盗版|盜版))(?=.*(?:[订訂][阅閱]|[阅閱][读讀]|起[点點]|[晋晉]江|[纵縱][横橫]|番茄|七[猫貓]|支持正版|首[发發])).{4,60}",
    r"(?=.*(?:[请請]|票|[书書]架|本[书書]|本文))(?:如果)?(?:[您你]|大家)?喜[欢歡](?:本[书書]|本文|[这這]本[书書]|[这這]部小[说說])?(?:的)?(?:朋友|[书書]友|[读讀]者|[话話])?[，,]?(?:就)?[请請]?(?:多多|[点點][击擊]|投|加入|[记記]得|大家)*(?:收藏|推[荐薦]票|月票|投票|[书書]架|支持本[书書]).{0,20}",
    r"本(?:章[节節]?|[书書])由.{1,16}(?:上[传傳]|提供|整理|[录錄]入|手打|更新|首[发發])[。！!]?", r"[请請]?[记記]住(?:本站|我[们們]的?)(?:的)?(?:网址|網址|域名|地址).{0,30}", r"[无無][弹彈][窗].{0,16}", r"最新章[节節](?:[请請]|[尽盡]在|就在|更新在|上).{1,30}",
    r".{0,4}正在手打中.{0,60}", r".{0,20}(?:更[换換改]|[变變]更|改)[为為]?(?:新)?(?:网址|網址|域名|地址).{0,60}(?:收藏|迷路|[记記]住).{0,20}", r"[（(【\[]?\s*(?:飞卢|飛盧|起[点點]|[纵縱][横橫]|番茄|七[猫貓])(?:小[说說])?(?:中文)?[网網]?提醒[您你].{0,40}",
    # What the pages of a site say around the text.
    r"[\[【(（]?\s*(?:加入[书書](?:[签籤簽]|架)|收藏本(?:章[节節]|[书書]|[页頁])|投推[荐薦]票|(?:TXT|txt|全文|小[说說]).{0,4}下[载載]|返回(?:目[录錄]|[书書][页頁]))\s*[\]】)）]?",
    r"(?=.*[上下]一[章页頁])(?:上一[章页頁]|返回目[录錄]|目[录錄]|下一[章页頁]|章[节節](?:目[录錄]|列表)|返回[书書][页頁]|加入[书書][签籤簽]|[\s←→|/·>]){3,}",
    r"[→>\s]*[点點][击擊]下一[页頁][继繼][续續][阅閱][读讀].{0,6}",
    r"(?:温馨提示|溫馨提示|小[说說][网網]友[请請]提示)\s*[:：].*(?:翻[页頁]|[阅閱][读讀]|收藏|休息|刷新).*",
    r"(?:内容|內容|章[节節])更新[后後].{0,6}(?:刷新|[获獲]取).*", r"章[节節][错錯][误誤].{0,6}[点點举舉报報].*",
    r"(?:您|你)可以在百度.{0,4}搜索.*(?:[阁閣]|最新|章[节節]|小[说說]).*", r"[亲親][,，][点點][击擊進进].{0,30}好[评評].*", r"手[机機][阅閱][读讀]更方便.*", r"本站所有小[说說].*",
    r"(?:本[书書]|本文|本小[说說])(?:由|[来來]自).{0,20}(?:首[发發]|整理|提供|[发發][布佈]|中文[网網]|文[学學]城).{0,16}",
    r"推[荐薦]([阅閱][读讀]\s*[:：]|(?:一本|一部)(?:好[书書]|新[书書]|朋友的).{0,6}《).*",
    r"(?:本章)?字[数數]\s*[:：]\s*[0-9]+字?", r"更新[时時][间間]\s*[:：]\s*[0-9][0-9:：\s./年月日-]*",
)))
TXT_SITE_LINE_LENGTH = 80


def site_line(line: str) -> bool:
    """本章完, 求月票！ or the address of a download site: a line that is no part of the story."""
    text = line.strip()
    return 0 < len(text) <= TXT_SITE_LINE_LENGTH and TXT_SITE_LINE.fullmatch(text) is not None


TXT_PARAGRAPH_END = "。！？!?…”」』\"'）)》】～~：:"
TXT_INDENT = ("　", "  ", "\t")


@dataclass(frozen=True)
class _Wrap:
    """The width at which the lines of a text were cut, by the measure that shows it."""

    measure: Callable[[str], float]
    width: float
    # Paragraphs open with an indent or stand between empty lines, so a full line goes on whatever it ends with.
    marked: bool

    def full(self, line: str) -> bool:
        return self.measure(line) >= self.width - 2


def _columns(line: str) -> float:
    """The width on the screen, where a Latin letter or a digit takes half of a Chinese character."""
    line = line.rstrip()
    narrow = sum(1 for character in line if character < "\u0300") if not line.isascii() else len(line)
    return len(line) - narrow / 2


def _hard_wrap(lines: list[str]) -> _Wrap | None:
    """How a text was wrapped at a fixed length, as in many old web novels, or None for one line to a paragraph."""
    told = [line for line in lines if HAN.search(line)]
    if len(told) < 20:
        return None
    measures: tuple[Callable[[str], float], ...] = (lambda line: len(line.strip()), lambda line: len(line.rstrip()), _columns)
    found: list[tuple[int, float, Callable[[str], float]]] = []
    for place, measure in enumerate(measures):
        lengths = [measure(line) for line in told]
        counts = Counter(length for length in lengths if length >= 10)
        if not counts:
            continue
        # Most lines are full.
        width = max(counts, key=lambda length: (counts[length], length))
        full = [line for line, length in zip(told, lengths) if width - 2 <= length <= width + 1]
        cut = sum(1 for line in full if not line.rstrip().endswith(tuple(TXT_PARAGRAPH_END)))
        if place == 0 and 16 <= width <= 80 and len(full) >= 0.5 * len(lengths) and cut >= 0.5 * len(full):
            found.append((counts[width], width, measure))
            continue
        # Or many lines are as long as the longest one and stop in the middle of a sentence. In a text with a line
        # to a paragraph the longest lines are few, of all lengths, and end with a full stop.
        longest = sorted(lengths)[-1 - len(lengths) // 100]
        near = [length for length in counts if longest - 2 <= length <= longest]
        if not near:
            continue
        width = max(near, key=lambda length: (counts[length], length))
        full = [line for line, length in zip(told, lengths) if width - 1 <= length <= width + 1]
        cut = sum(1 for line in full if not line.rstrip().endswith(tuple(TXT_PARAGRAPH_END)))
        shorter = sum(1 for length in lengths if width - 12 <= length < width - 2) / 10
        if 16 <= width <= 80 and len(full) >= max(8, 0.05 * len(lengths)) and cut >= 0.6 * len(full) and counts[width] >= 3 * shorter:
            found.append((counts[width], width, measure))
    if not found:
        return None
    _, width, measure = max(found, key=lambda option: option[0])
    wrap = _Wrap(measure, width, False)
    # What follows a line that is not full begins a paragraph.
    begun = [(before, line) for before, line in zip(lines, lines[1:]) if HAN.search(line) and before.strip() and not wrap.full(before)]
    parted = sum(1 for before, line in zip(lines, lines[1:]) if HAN.search(line) and not before.strip())
    marked = [line.startswith(TXT_INDENT) for _, line in begun]
    return _Wrap(measure, width, len(marked) >= 5 and sum(marked) >= 0.9 * len(marked) or parted >= 10 and parted >= 10 * len(begun))


_ONLY_MARKS = re.compile(r"[。！？!?…”」』）)，、；：—]+")


def _txt_segments(lines: list[str], anchors: dict[int, str] | None) -> dict[int, int]:
    """Map the first line of each translatable paragraph to the line after its end.

    Usually a paragraph is one line. In a hard-wrapped text a full-width line without closing punctuation
    continues on the next unindented line, so the model gets whole sentences.
    """
    wrap = _hard_wrap(lines)
    segments: dict[int, int] = {}
    index = 0
    while index < len(lines):
        line = lines[index]
        if not HAN.search(line):
            index += 1
            continue
        start = index
        index += 1
        if wrap is not None and txt_auto_title(line) is None:
            before = line
            while (index < len(lines) and wrap.full(before) and (wrap.marked or not before.rstrip().endswith(tuple(TXT_PARAGRAPH_END)))
                   and (following := lines[index]).strip() and (HAN.search(following) or _ONLY_MARKS.fullmatch(following.strip()))
                   and not following.startswith(TXT_INDENT)
                   and (txt_auto_title(following) is None or _clause_heading(following))
                   and (anchors is None or index + 1 not in anchors)):
                before = following
                index += 1
        segments[start] = index
    return segments


def _clause_heading(line: str) -> bool:
    """第三章，里面记载着…: after a wrapped line this is the sentence going on, not a heading."""
    core = line.strip()
    if prefix := TXT_HEADING_PREFIX.match(core):
        core = core[prefix.end():]
    match = TXT_HEADING.match(core)
    return match is not None and core[match.end():match.end() + 1] in TXT_CLAUSE_SEPARATORS


def _txt_join(parts: list[str]) -> str:
    text = parts[0]
    for part in parts[1:]:
        # Latin words broken at the line end need a space back; Chinese text runs on without one.
        # A number broken at the line end, 20 and 23, is one number: 2023.
        text += (" " if text[-1:].isascii() and text[-1:].isalnum() and part[:1].isascii() and part[:1].isalnum()
                 and not (text[-1:].isdigit() and part[:1].isdigit()) else "") + part
    return text


def _txt_titles(lines: list[str], segments: dict[int, int], anchors: dict[int, str] | None):
    """Yield (unit position, title) for chapter starts; map anchors may sit on lines without Chinese text.

    Without a map, a Latin or Cyrillic heading such as Chapter 1 counts too, and a heading line followed straight
    by another, such as a repeated title or 第一卷 before 第一章, opens one chapter rather than one per line.
    """
    count = 0
    pending: tuple[int, str] | None = None
    heading_only = False
    inside = 0
    for index, line in enumerate(lines):
        if index in segments:
            inside = segments[index]
        elif index < inside:
            # A line that a hard-wrapped paragraph took in is part of that paragraph.
            continue
        title = anchors.get(index + 1) if anchors is not None else txt_auto_title(line)
        if title is not None:
            if anchors is None and pending is not None and heading_only and count == pending[0] + 1:
                # The previous chapter would hold its heading alone.
                first = pending[1]
                pending = (pending[0], first if title == first else f"{first} · {title}")
            else:
                if pending is not None:
                    yield pending
                pending = (count, title)
            heading_only = index in segments
        elif index in segments:
            heading_only = False
        if index in segments:
            count += 1
    if pending is not None:
        yield pending


def _txt_headings(lines: list[str], segments: dict[int, int], anchors: dict[int, str] | None) -> dict[int, tuple[int, str]]:
    """The heading lines with their levels, 1 for the outermost, and the titles given by the user's map.

    Volumes have level 1 and chapters 2, or 2 and 3 in a book whose parts are divided into volumes.
    """
    found: dict[int, tuple[str, str]] = {}
    inside = 0
    for index, line in enumerate(lines):
        if index in segments:
            inside = segments[index]
        elif index < inside:
            continue
        if anchors is None:
            if txt_auto_title(line) is not None:
                found[index] = _volume_kind(line), ""
        elif (title := anchors.get(index + 1)) is not None:
            place = next((later for later in range(index, len(lines)) if lines[later].strip()), None)
            if place is not None:
                own = txt_auto_title(lines[place]) is not None or HAN.search(title) is not None
                found[place] = _volume_kind(lines[place]), "" if own else title
    signs = {place: len(match[1]) for place in found if (match := SIGNED_HEADING.fullmatch(lines[place].strip())) is not None}
    if len(signs) * 2 > len(found):
        ranks = {depth: rank for rank, depth in enumerate(sorted(set(signs.values())), 1)}
        return {place: (min(3, ranks[signs[place]] if place in signs else len(ranks)), title) for place, (_, title) in found.items()}
    kinds = [found[place][0] for place in sorted(found)]
    outer = _outer_kind(kinds)
    levels = {outer: 1, "": 3 if outer else 2}
    return {place: (levels.get(kind, 2 if outer else 1), title) for place, (kind, title) in found.items()}


def _volume_kind(line: str) -> str:
    """部 for 第一部, 卷 for 第二卷 and 上卷, and nothing for a chapter."""
    match = TXT_VOLUME.match(line.strip())
    return next((character for character in reversed(match[0]) if character in "卷部集篇"), "") if match else ""


def _outer_kind(kinds: list[str]) -> str:
    """部 in a book where 第一部 opens with 第一卷. ``kinds`` lists its headings in order, nothing for a chapter."""
    volumes = [kind for kind in kinds if kind]
    if len(set(volumes)) != 2:
        return ""
    outer = volumes[0]
    inner = next(kind for kind in volumes if kind != outer)
    before = kinds[kinds.index(inner) - 1]
    return outer if before == outer and volumes.count(outer) <= volumes.count(inner) else ""


# The same inside a paragraph, and a sentence that names the site: …他走了。最新网址：www.biquge.com
_SITE_INSIDE = re.compile(rf"{_SITE_NOTE}|(?:(?<=[。！？!?…”])|^)\s*(?:最新(?:网址|網址|章[节節])|(?:天才)?一秒[钟鐘]?[记記]住|手[机機](?:用户|用戶|版)?[请請]?(?:访问|訪問|浏览|瀏覽)|更多精彩|本[书書]首[发發])"
                          rf"[^。！？!?“”]{{0,30}}(?:{_SITE_ADDRESS.replace(chr(92) + 'S+', '[A-Za-z0-9./-]+')})[^。！？!?“”A-Za-z]{{0,12}}(?:[。！？!?]|$)")


# 第12章 初见(第2/3页) · 第12章 初见（2）: a site shows a long chapter on several pages.
_PAGE_OF = re.compile(r"\s*[（(【\[]\s*第?\s*([0-9]{1,2})\s*[/／]\s*([0-9]{1,2})\s*[页頁]?\s*[)）】\]]\s*$")


def paged_headings(lines: list[str]) -> dict[int, str]:
    """What the headings of such pages should be: the first without its counter, and nothing for the others."""
    found: dict[int, str] = {}
    before = None
    for index, line in enumerate(lines):
        if "第" not in line or txt_auto_title(line) is None:
            continue
        core = line.rstrip()
        counter = _PAGE_OF.search(core, max(0, len(core) - 30))
        base = core[:counter.start()].rstrip() if counter else core
        if counter and int(counter[1]) <= int(counter[2]) and int(counter[2]) > 1:
            if int(counter[1]) == 1:
                found[index] = base + line[len(core):]
            elif base.strip() == before:
                found[index] = ""
        before = base.strip()
    return found


def without_site_words(text: str) -> tuple[str, list[str]]:
    """A paragraph without what a site wrote into it, and what that was."""
    found = [match[0].strip() for match in _SITE_INSIDE.finditer(text)]
    return (_SITE_INSIDE.sub("", text), found) if found else (text, found)


def _copied_chapters(lines: list[str], segments: dict[int, int], anchors: dict[int, str] | None) -> list[tuple[int, int, str]]:
    """The chapters that repeat an earlier one word for word: their first line, the line after the last one and the title."""
    begins = list(segments)
    starts = [(begins[position], title) for position, title in _txt_titles(lines, segments, anchors) if position < len(begins)]
    known: set[str] = set()
    found = []
    for (start, title), (stop, _) in zip(starts, [*starts[1:], (len(lines), "")]):
        # The heading may differ: 第5章 雨 and 第5章 雨（重复）.
        text = "".join("".join(lines[segments[start]:stop]).split())
        if len(HAN.findall(text)) < REPEATED_CHARACTERS:
            continue
        if text in known:
            found.append((start, stop, title))
        known.add(text)
    return found


# A shorter repeat is a refrain or a recalled scene; a longer one is a chapter that a downloaded file holds twice.
REPEATED_CHARACTERS = 500
