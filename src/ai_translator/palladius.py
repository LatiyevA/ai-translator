"""How Russian books write Chinese names: the syllables of the Palladius system and the surnames written with them."""

import re
from difflib import SequenceMatcher

# The syllables by their first letters; «Чен», «Вей» and «Жанг» are not among them.
_TABLE = """
а: _ й нь н о | б: а ай ань ан ао эй энь эн и янь яо е инь ин о у | п: а ай ань ан ао эй энь эн и янь яо е инь ин о оу у
м: а ай ань ан ао о эй энь эн и янь яо е инь ин ю оу у э | ф: а ань ан эй энь эн о оу у
д: а ай ань ан ао э эй эн энь и янь яо е ин ю ун оу у уань уй унь о | т: а ай ань ан ао э эн и янь яо е ин ун оу у уань уй унь о
н: а ай ань ан ао э эй энь эн и янь ян яо е инь ин ю ун оу у уань о юй юэ
л: а ай ань ан ао э эй эн и я янь ян яо е инь ин ю ун оу у уань унь о юй юэ
г: а ай ань ан ао э эй энь эн ун оу у уа уай уань уан уй унь о | к: а ай ань ан ао э энь эн ун оу у уа уай уань уан уй унь о
х: а ай ань ан ао э эй энь эн ун оу у уа уай уань уан уй уэй ой унь о
цз: и я янь ян яо е инь ин ю юн юй юань юэ юнь ы а ай ань ан ао э эй энь эн ун оу у уань уй унь о
ц: и я янь ян яо е инь ин ю юн юй юань юэ юнь ы а ай ань ан ао э энь эн ун оу у уань уй унь о
с: и я янь ян яо е инь ин ю юн юй юань юэ юнь ы а ай ань ан ао э энь эн ун оу у уань уй унь о
чж: и а ай ань ан ао э эй энь эн ун оу у уа уай уань уан уй унь о | ч: и а ай ань ан ао э энь эн ун оу у уа уай уань уан уй унь о
ш: и а ай ань ан ао э эй энь эн оу у уа уай уань уан уй унь о | ж: и ань ан ао э энь эн ун оу у уа уань уй унь о
я: _ нь н о | и: _ нь н | ю: _ н й ань э нь | в: а ай ань ан эй энь эн о | э: _ й нь н р | о: _ у | у: _ | е: _
"""
_SYLLABLES = {first + ("" if rest == "_" else rest) for row in re.split(r"[|\n]", _TABLE.strip())
              for first, _, rests in [row.strip().partition(": ")] for rest in rests.split()}
_VALID = re.compile("(?:(?:{})ъ?)+".format("|".join(sorted(_SYLLABLES, key=len, reverse=True))))

_SURNAMES = dict(re.findall(r"([\u4e00-\u9fff])([а-я/]+)", """
王ван 李ли 张чжан 刘лю 陈чэнь 杨ян 黄хуан 赵чжао 吴у 周чжоу 徐сюй 孙сунь 马ма 朱чжу 胡ху 郭го 何хэ 高гао 林линь 罗ло 郑чжэн
梁лян 谢се 宋сун 唐тан 许сюй 韩хань 冯фэн 邓дэн 曹цао 彭пэн 曾цзэн 肖сяо 田тянь 董дун 袁юань 潘пань 于юй 蒋цзян 蔡цай 余юй 杜ду 叶е
程чэн 苏су 魏вэй 吕люй 丁дин 任жэнь 沈шэнь 姚яо 卢лу 姜цзян 崔цуй 钟чжун 谭тань 陆лу 汪ван 范фань 金цзинь 石ши 廖ляо 贾цзя 夏ся 韦вэй
付фу 方фан 白бай 邹цзоу 孟мэн 熊сюн 秦цинь 邱цю 江цзян 尹инь 薛сюэ 闫янь 段дуань 雷лэй 侯хоу 龙лун 史ши 陶тао 黎ли 贺хэ 顾гу 毛мао
郝хао 龚гун 邵шао 万вань 钱цянь 严янь 武у 戴дай 莫мо 孔кун 向сян 汤тан 康кан 施ши 文вэнь 牛ню 樊фань 葛гэ 邢син 安ань 齐ци 易и
乔цяо 伍у 庞пан 颜янь 倪ни 庄чжуан 聂не 章чжан 鲁лу 岳юэ 翟чжай 殷инь 詹чжань 申шэнь 欧оу 耿гэн 关гуань 兰лань 焦цзяо 俞юй 左цзо
柳лю 甘гань 祝чжу 包бао 宁нин 尚шан 符фу 舒шу 阮жуань 柯кэ 纪цзи 梅мэй 童тун 凌лин 毕би 季цзи 裴пэй 霍хо 涂ту 成чэн 苗мяо 谷гу
盛шэн 曲цюй 翁вэн 冉жань 骆ло 蓝лань 路лу 游ю 辛синь 靳цзинь 管гуань 柴чай 蒙мэн 鲍бао 华хуа 祁ци 喻юй 温вэнь 萧сяо 楚чу 云юнь 沐му 墨мо 洛ло
"""))
# The surnames of two characters.
DOUBLE_SURNAMES = dict(re.findall(r"([\u4e00-\u9fff]+)([а-я]+)", """
欧阳оуян 司马сыма 上官шангуань 诸葛чжугэ 夏侯сяхоу 慕容мужун 东方дунфан 独孤дугу 南宫наньгун 皇甫хуанфу 尉迟юйчи 公孙гунсунь 轩辕сюаньюань
令狐линху 长孙чжансунь 宇文юйвэнь 司徒сыту 端木дуаньму 百里байли 西门симэнь 北冥бэймин 呼延хуянь 闻人вэньжэнь 澹台таньтай 钟离чжунли
司空сыкун 太史тайши 申屠шэньту 万俟моци 拓跋тоба 完颜ваньянь 耶律елюй 赫连хэлянь 濮阳пуян 淳于чуньюй 纳兰налань
"""))
_SURNAMES.update(DOUBLE_SURNAMES)
# The characters that given names are made of, by their one reading. Those with several, 乐 or 行, are left out.
_GIVEN = {character: syllable for row in """
а:阿 ай:艾爱 ан:昂 ань:安暗 ао:傲敖 ба:八霸 бай:败白 бан:邦 бань:伴 бао:保宝豹 би:必璧碧 бин:兵冰炳秉饼 бинь:彬斌滨 бо:博波 бу:步 бэй:北碑蓓贝 бянь:变
бяо:彪镖 ван:望王 вань:万婉晚琬 вэй:伟卫威巍惟炜玮维苇薇 вэнь:文温稳问闻 ган:刚纲罡钢 гао:糕高 го:国果 гоу:钩 гу:古固孤顾 гуан:光 гуй:归桂瑰规贵鬼 гун:公功恭 гэ:戈格歌
гэнь:根 да:达大 дай:岱黛 дань:丹淡 дао:刀道 де:蝶 ди:帝棣狄荻蒂迪 дин:定鼎 до:铎 доу:豆 ду:杜渡独 дуань:缎 дун:东冬栋董 дунь:敦 дэ:德 дянь:电 е:业烨野叶
жан:让 жань:冉然燃苒 жао:娆 жоу:柔 жу:儒茹 жуй:瑞睿芮锐 жун:嵘戎榕荣蓉 жунь:润 жэнь:仁忍 и:义亿仪伊倚奕屹弈役忆怡意懿毅漪熠祎绎翊翼衣诣谊轶逸艺一 ин:嬴影樱滢瀛盈缨英莹莺萤迎颖鹰
инь:尹胤茵荫银音 кай:凯开恺铠 кан:康 куай:快 куан:狂 куй:奎葵魁 кун:孔 кунь:坤琨鲲 кэ:刻可柯珂科轲 лан:朗浪狼琅郎 лань:兰岚澜蓝 лао:老 ле:烈猎
ли:丽俐利李漓理璃砺礼离立篱荔莉藜鹂黎 лин:伶凌岭灵玲绫翎聆苓菱铃陵领 линь:林琳霖麟 ло:洛罗骆 лу:璐禄路鲁露 луань:峦 лун:珑胧隆龙 лунь:伦论 лэй:磊蕾雷 лэн:冷 лю:六柳 люй:侣旅
лян:亮梁良 лянь:廉怜涟莲 ляо:燎辽 ма:马 ман:芒蟒 мань:曼 мао:茂 ме:灭 ми:糜蜜觅谧 мин:明茗铭 минь:敏旻民 мо:墨沫漠陌魔 му:慕暮木沐牧目穆 мэй:媚梅眉 мэн:孟梦猛萌
мэнь:门 мянь:绵 мяо:妙淼渺邈 на:娜 нань:南楠 ни:倪妮霓 нин:宁 но:诺 нуань:暖 ню:牛 нюй:女 нянь:年念 оу:欧 пань:磐 пин:平萍 пинь:品 по:破 пу:仆浦
пэй:佩沛珮 пэн:朋篷芃蓬鹏 пяо:飘 са:洒飒 сан:桑 сань:三 се:蝎谐 си:喜奚希席息惜曦汐溪熙犀玺西锡夕 син:形星杏兴 синь:信心新昕欣歆辛鑫馨 су:粟素肃苏 суй:岁遂随 сун:嵩松颂
сунь:孙 сы:嗣四姒思斯 сэ:瑟 сэнь:森 сю:修秀绣 сюань:暄炫煊玄瑄璇萱轩 сюй:旭栩绪续虚许诩 сюн:熊雄 сюнь:寻荀薰讯迅逊 сюэ:学薛雪 ся:下侠夏霞 сян:湘祥翔象项飨
сянь:仙先娴弦献现纤贤闲 сяо:孝小晓潇笑筱箫逍霄骁 та:踏 тай:泰 тан:棠汤糖 тань:檀潭 тао:桃涛滔陶 те:铁 тин:婷廷霆 ту:途 тун:彤桐瞳童统铜 тэн:滕腾藤 тянь:天甜 у:五悟无梧武舞
фа:伐法 фан:方芳 фань:凡帆 фу:傅富福芙赋辅 фэй:妃斐菲霏非飞 фэн:凤奉峰枫烽蜂逢锋风 фэнь:奋芬 хай:海 хан:航 хань:寒晗涵瀚翰菡韩 хао:昊浩灏皓豪 хо:火 хоу:厚后 ху:护湖瑚虎
хуа:华婳画花 хуай:怀槐淮 хуан:煌皇 хуань:幻欢焕环 хун:宏弘泓洪红虹鸿 хуэй:徽惠慧晖晦蕙辉 хэ:河禾贺赫鹤 хэн:恒衡 цай:偲才采 цан:沧苍 цань:灿蚕 цао:草 цзай:在
цзань:赞 цзао:枣 цзе:婕捷杰洁 цзи:吉姬季忌稷纪继霁骥 цзин:净婧憬敬景璟精经荆镜靖静菁 цзинь:今晋槿津瑾矜谨近进金锦 цзо:左琢 цзу:祖 цзуй:醉 цзун:宗 цзунь:尊 цзы:梓紫自子
цзэ:泽 цзю:久九旧玖 цзюань:娟涓鹃 цзюй:举菊驹 цзюн:炯 цзюнь:俊军君峻竣钧骏 цзюэ:珏绝 цзя:佳家 цзян:江蒋 цзянь:俭健剑坚建简键 цзяо:姣娇皎蛟骄
ци:七启岐棋淇琦琪祁祈绮骐麒齐奇 цин:倾庆晴清轻青 цинь:沁琴秦钦 цуй:翠 цун:琮聪 цы:慈词 цэ:策 цю:求秋虬 цюань:权泉荃 цюн:琼穹 цюнь:群 цюэ:雀 цян:枪蔷强
цянь:乾倩前千浅潜芊谦骞 цяо:俏桥樵 чан:嫦常昌畅 чань:婵蝉 чао:超 чжан:张璋章 чжань:展战斩湛 чжао:昭照钊 чжи:志智治直脂致芝芷质 чжо:卓 чжоу:周宙舟 чжу:朱珠竹蛛诸
чжун:仲忠终钟中 чжэ:哲者辙 чжэн:峥征铮正 чжэнь:振珍甄真祯臻贞镇 чи:弛痴赤迟驰 чу:初楚 чуан:创闯 чуань:船 чун:冲崇 чунь:春椿淳纯 чэ:掣澈 чэн:城成承程诚 чэнь:宸尘晨琛臣辰
ша:杀纱 шан:商裳 шань:善姗山珊 шао:绍邵韶少 ши:世十士始实时狮诗石 шо:朔烁硕 шоу:守寿 шу:书叔姝抒曙束淑舒 шуай:帅 шуан:双爽霜 шунь:瞬舜顺 шэн:升圣生笙胜晟 шэнь:深申神 э:娥峨
энь:恩 эр:二尔 ю:佑友右幼幽悠游祐 юань:元园圆媛愿渊源缘苑辕远 юй:妤宇彧愚昱榆毓渔渝煜玉瑜禹羽聿虞裕誉语豫郁钰雨驭鱼 юн:勇永雍 юнь:云昀筠耘芸韵 юэ:岳悦月玥越跃阅 я:娅崖涯芽雅 ян:扬杨泱洋阳
янь:妍嫣岩延彦晏炎烟焰焱燕琰砚艳衍言雁颜 яо:垚妖尧瑶窈耀谣遥
ай:哀 бай:百 би:笔 бо:柏 ван:旺往 вэй:蔚 вэнь:雯 гу:骨 гуй:龟 гун:弓 дао:悼 ди:弟地笛 дянь:巅 е:夜 жи:日 жун:溶容 ин:璎萦 инь:阴 кун:空 лай:来 лань:烂阑 ле:冽 лин:零 линь:凛 ло:珞 лу:鹿 лунь:轮 лю:琉
люй:绿 лян:凉 мао:貌 мин:鸣 мо:默末 му:母幕睦 мэй:美妹湄 мяо:苗 си:僖 су:溯 сюань:宣 сюй:絮 сюн:兄 сюнь:巡 сян:香襄想 тай:太 тао:韬 ти:缇 тин:听汀 ту:兔土 тун:潼 фа:发 фо:佛 фу:浮 фэн:丰 хоу:侯 ху:狐 хуан:黄
хуань:桓 хунь:魂昏 хуэй:灰 хэ:荷合 хэн:蘅 хэнь:恨 цай:财 цзи:极戟 цзю:酒 цзюй:聚 цзюнь:隽 цзюэ:爵 цзянь:箭 ци:祺 цин:情卿 цунь:村 цюань:全 ча:茶 чань:禅 чжи:稚 чжо:酌 чжоу:州 чжуан:庄 чжэн:筝
чжэнь:震蓁 чи:炽 чэн:橙澄骋 чэнь:沉 ша:沙砂 шан:上 шу:澍 шуй:水 шэ:蛇 юань:沅鸢 юй:遇 ян:羊漾
""".split() for syllable, _, characters in [row.partition(":")] for character in characters}
# What an English spelling of the name turns into: Zhang, Wei, Xiao, Shu.
_REPAIRS = (("нг", "н"), ("дж", "чж"), ("кс", "с"), ("щ", "с"), ("е", "э"), ("э", "е"))
# «Чен» for 陈 is a slip; «Ким» for 金 is a Korean name.
_ALIKE = 0.5


def syllable_counts(word: str) -> frozenset[int]:
    """In how many syllables, that is characters, the word may be written: «Лоян» in two, «сянь» in one or two."""
    counts: list[set[int]] = [{0}, *(set() for _ in word)]
    for stop in range(1, len(word) + 1):
        for start in range(max(0, stop - 6), stop):
            if word[start:stop].removesuffix("ъ") in _SYLLABLES:
                counts[stop].update(count + 1 for count in counts[start])
    return frozenset(counts[-1])


def transcription(word: str) -> str | None:
    """The word if it is written in syllables of the system, or what it becomes when an English spelling is undone."""
    if _VALID.fullmatch(word):
        return word
    for wrong, right in _REPAIRS:
        if wrong in word:
            changed = word.replace(wrong, right)
            if _VALID.fullmatch(changed):
                return changed
            if right != "е":
                word = changed
    return None


# How the letters of an English spelling are read by those who do not know the system: Zhang is «Жанг», Long is «Лонг».
_INITIALS = {"b": "б", "p": "п", "m": "м", "f": "ф", "d": "д", "t": "т", "n": "н", "l": "л", "g": "г", "k": "к", "h": "х", "j": "дж", "q": "ч", "x": "кс",
             "zh": "ж дж чж", "ch": "ч", "sh": "ш", "r": "р ж", "z": "з", "c": "ц", "s": "с", "w": "в у", "y": "й", "": ""}
_FINALS = {"a": "а", "ai": "ай", "an": "ан", "ang": "анг", "ao": "ао", "e": "е э", "ei": "ей эй", "en": "ен эн", "eng": "енг энг", "i": "и", "ia": "иа я", "ian": "иан ян", "iang": "ианг янг",
           "iao": "иао яо", "ie": "ие е", "in": "ин", "ing": "инг", "iong": "ионг", "iu": "иу ю", "ong": "онг", "ou": "оу", "u": "у", "ua": "уа", "uai": "уай", "uan": "уан", "uang": "уанг",
           "ui": "уи уй", "un": "ун", "uo": "уо", "ue": "уэ", "o": "о"}
_ENGLISH_TABLE = """
ba ба bai бай ban бань bang бан bao бао bei бэй ben бэнь bi би bian бянь biao бяо bin бинь bing бин bo бо bu бу pan пань pang пан pei пэй peng пэн ping пин
ma ма mei мэй man мань mao мао meng мэн mi ми min минь ming мин mo мо mu му fa фа fan фань fang фан fei фэй fen фэнь feng фэн fu фу
da да dai дай dan дань dao дао ding дин dong дун du ду duan дуань tai тай tan тань tang тан tao тао tian тянь tie те ting тин tong тун tu ту
na на nan нань ning нин niu ню lan лань lang лан lei лэй li ли lian лянь liang лян lin линь ling лин liu лю long лун lu лу luo ло
gan гань gang ган gao гао ge гэ gong гун gu гу guan гуань guang гуан gui гуй guo го kai кай kang кан kong кун kun кунь
hai хай han хань hang хан hao хао he хэ hong хун hou хоу hu ху hua хуа huan хуань huang хуан hui хуэй huo хо
ji цзи jia цзя jian цзянь jiang цзян jiao цзяо jie цзе jin цзинь jing цзин jiu цзю ju цзюй juan цзюань jun цзюнь
qi ци qian цянь qiang цян qiao цяо qin цинь qing цин qiu цю qiong цюн quan цюань
xi си xia ся xian сянь xiang сян xiao сяо xie се xin синь xing син xiong сюн xiu сю xu сюй xuan сюань xue сюэ xun сюнь
zhan чжань zhang чжан zhao чжао zhe чжэ zhen чжэнь zheng чжэн zhi чжи zhong чжун zhou чжоу zhu чжу zhuang чжуан zhuo чжо
chan чань chang чан chao чао che чэ chen чэнь cheng чэн chi чи chong чун chou чоу chu чу chuan чуань chuang чуан chun чунь
shan шань shang шан shao шао she шэ shen шэнь sheng шэн shi ши shou шоу shu шу shuang шуан shun шунь ran жань ren жэнь rong жун rou жоу ru жу ruo жо rui жуй
zeng цзэн zi цзы zong цзун cai цай cang цан cao цао cui цуй sang сан song сун su су sun сунь
wan вань wang ван wei вэй wen вэнь wu у ya я yan янь yang ян yao яо ye е yi и yin инь ying ин yong юн you ю yu юй yuan юань yue юэ yun юнь
"""
_YOD = {"а": "я", "о": "ё", "у": "ю", "е": "е", "э": "е", "и": "и"}


def _english_syllables() -> dict[str, str]:
    """«жанг» → «чжан», «лонг» → «лун», «лин» → «линь»; a spelling that fits two syllables is left out."""
    found: dict[str, set[str]] = {}
    for syllable, usual in re.findall(r"([a-z]+) ([а-я]+)", _ENGLISH_TABLE):
        initial = next(first for first in sorted(_INITIALS, key=len, reverse=True) if syllable.startswith(first))
        for first in _INITIALS[initial].split() or [""]:
            for final in _FINALS[syllable[len(initial):]].split():
                word = first + final
                if first == "й":
                    word = _YOD[final[0]] + final[1:]
                found.setdefault(word, set()).add(usual)
    return {word: next(iter(usual)) for word, usual in found.items() if len(usual) == 1}


_ENGLISH = _english_syllables()
# No syllable of the system ends in «нг» or begins with «дж» or «кс».
_SURELY_ENGLISH = re.compile(r"нг(?![аоеэуюяиы])|дж|^кс")


def from_english(word: str) -> str | None:
    """«лонг» → «лун», «вейлонг» → «вэйлун»: a name that was read by the letters of its English spelling, or None if it is no such word."""
    if _SURELY_ENGLISH.search(word) is None:
        return None
    ways: list[set[str]] = [{""}, *(set() for _ in word)]
    for stop in range(1, len(word) + 1):
        for start in range(max(0, stop - 6), stop):
            if ways[start] and (usual := _ENGLISH.get(word[start:stop])) is not None:
                ways[stop].update(before + ("ъ" if before.endswith("н") and usual[0] in "аеиоуэюя" else "") + usual for before in ways[start])
    return next(iter(ways[-1])) if len(ways[-1]) == 1 else None


def respelled(name: str) -> str | None:
    """«Чен Лонг» → «Чэнь Лун»: a whole name with an English spelling in one of its words at least."""
    words = name.casefold().split()
    if not any(from_english(word) for word in words):
        return None
    # «Ксяо Янь» has one word of each kind.
    usual = [from_english(word) or _ENGLISH.get(word) or (word if "ь" in word and _VALID.fullmatch(word) else None) for word in words]
    return " ".join(word.capitalize() for word in usual if word) if all(usual) else None


def surname_spelling(surname: str) -> str | None:
    """How Russian writes a surname: 王 is «Ван»."""
    return _SURNAMES[surname].capitalize() if surname in _SURNAMES else None


def usual_spelling(surname: str, name: str) -> str | None:
    """The name of a person as the system writes it, if ``name`` differs: 陈 and «Чен Вей» give «Чэнь Вэй».

    ``surname`` is in Simplified script. Names that are no transcription, such as «Брюс Ли», give None.
    """
    family, _, given = name.partition(" ")
    lowered = family.casefold().replace("ё", "е")
    expected = _SURNAMES.get(surname, lowered)
    if lowered != expected:
        # 白虎 «Белый Тигр» is translated.
        if lowered.startswith(expected) and _VALID.fullmatch(lowered[len(expected):]) or transcription(lowered) is None \
                or SequenceMatcher(None, lowered, expected, autojunk=False).ratio() < _ALIKE:
            return None
    parts = [from_english(part) or transcription(part) for part in given.casefold().split("-")]
    if None in parts:
        # The given name is a word, «Чен Молодой», or a transcription of another kind.
        written = given
    else:
        written = "-".join(new if new != old else given_part for new, old, given_part in
                           zip(filter(None, parts), given.casefold().split("-"), given.split("-")))
        written = written[:1].upper() + written[1:]
    usual = f"{family if lowered == expected else expected.capitalize()} {written}"
    return None if usual == name else usual


def full_spelling(person: str, name: str) -> str | None:
    """How the system writes the whole name, 李青云 is «Ли Цинъюнь», if ``name`` is another transcription of it, or None.

    ``person`` is in Simplified script: a surname and a given name of one or two characters.
    """
    surname = person[:2] if person[:2] in DOUBLE_SURNAMES else person[0]
    characters = person[len(surname):]
    if surname not in _SURNAMES or not all(character in _GIVEN for character in characters):
        return None
    given = _GIVEN[characters[0]]
    for character in characters[1:]:
        syllable = _GIVEN[character]
        # «Цинъюнь»: a hard sign parts the н of one syllable from the vowel of the next.
        given += ("ъ" if given[-1] == "н" and syllable[0] in "аеиоуэюя" else "") + syllable
    usual = f"{_SURNAMES[surname].capitalize()} {given.capitalize()}"
    words = name.replace("ё", "е").split()
    if name == usual or len(words) != 2:
        return None
    if any(transcription(part) is None and from_english(part) is None for word in words for part in word.casefold().split("-")):
        return None
    if "-" in name and "".join(name.split("-")).casefold() == usual.casefold():
        return None
    alike = all(from_english(word.casefold()) == other.casefold() or SequenceMatcher(None, word.casefold(), other.casefold(), autojunk=False).ratio() >= _ALIKE
                for word, other in zip(words, usual.split()))
    return usual if alike else None
