"""Render footballers' recorded names using language-aware Chinese transliteration references."""

from __future__ import annotations

import csv
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from collections import defaultdict
from urllib.parse import quote
from zipfile import ZipFile

from sources import CACHE

def simplify():
    try:
        from opencc import OpenCC
    except ImportError:
        sys.path.insert(0, str(CACHE / "扩展/python"))
        from opencc import OpenCC
    return OpenCC("t2s").convert


RESOURCES = {
    "names.xlsx": "https://raw.githubusercontent.com/karedoea/Global-name-translation/main/" + quote("人名翻译.xlsx"),
    "cedpane.tsv": "https://raw.githubusercontent.com/ssb22/CedPane/master/cedpane.tsv",
    "cmudict.dict": "https://raw.githubusercontent.com/cmusphinx/cmudict/master/cmudict.dict",
}
DICTIONARY = "https://github.com/karedoea/Global-name-translation"
CEDPANE = "https://github.com/ssb22/CedPane/blob/master/cedpane.tsv"
CMU = "https://github.com/cmusphinx/cmudict"
LANGUAGE = {
    "england":"英", "scotland":"英", "wales":"英", "northern ireland":"英", "ireland":"爱尔兰", "united states":"美",
    "canada":"加", "australia":"澳", "new zealand":"新西兰", "jamaica":"英", "trinidad and tobago":"英",
    "france":"法", "belgium":"法;荷", "switzerland":"德;法;意", "germany":"德", "austria":"德",
    "netherlands":"荷", "denmark":"丹", "norway":"挪", "sweden":"瑞典", "finland":"芬", "iceland":"冰岛",
    "italy":"意", "spain":"西", "portugal":"葡", "brazil":"葡", "argentina":"西", "uruguay":"西",
    "paraguay":"西", "chile":"西", "ecuador":"西", "colombia":"西", "venezuela":"西", "mexico":"西",
    "czech republic":"捷", "czechia":"捷", "slovakia":"斯洛伐克", "poland":"波", "hungary":"匈",
    "romania":"罗", "bulgaria":"保", "croatia":"克罗地亚", "serbia":"塞尔维亚", "slovenia":"斯洛文尼亚",
    "ukraine":"乌克兰", "russia":"俄", "belarus":"白俄罗斯", "turkey":"土", "greece":"希",
    "senegal":"法", "ivory coast":"法", "côte d'ivoire":"法", "cameroon":"法", "mali":"法", "guinea":"法",
    "gabon":"法", "algeria":"阿拉伯;法", "egypt":"阿拉伯", "morocco":"阿拉伯;法", "iran":"伊朗",
}
COMMON = {
    "alex":"亚历克斯", "alexander":"亚历山大", "andy":"安迪", "andrew":"安德鲁", "ben":"本",
    "billy":"比利", "bob":"鲍勃", "bobby":"博比", "brad":"布拉德", "brian":"布赖恩",
    "chris":"克里斯", "christopher":"克里斯托弗", "craig":"克雷格", "dan":"丹", "danny":"丹尼",
    "darren":"达伦", "dave":"戴夫", "david":"戴维", "dennis":"丹尼斯", "ed":"埃德", "eddie":"埃迪",
    "frank":"弗兰克", "fred":"弗雷德", "gary":"加里", "gareth":"加雷思", "gordon":"戈登", "graham":"格雷厄姆",
    "ian":"伊恩", "jack":"杰克", "james":"詹姆斯", "jamie":"杰米", "jason":"贾森", "jay":"杰伊",
    "joe":"乔", "john":"约翰", "jon":"乔恩", "josh":"乔希", "kevin":"凯文", "keith":"基思",
    "lee":"李", "liam":"利亚姆", "luke":"卢克", "mark":"马克", "matt":"马特", "matthew":"马修",
    "michael":"迈克尔", "mick":"米克", "mike":"迈克", "neil":"尼尔", "nick":"尼克", "nigel":"奈杰尔",
    "paul":"保罗", "peter":"彼得", "phil":"菲尔", "philip":"菲利普", "richard":"理查德", "rob":"罗布",
    "robert":"罗伯特", "ross":"罗斯", "ryan":"瑞安", "sam":"萨姆", "scott":"斯科特", "sean":"肖恩",
    "shaun":"肖恩", "simon":"西蒙", "steve":"史蒂夫", "steven":"史蒂文", "stuart":"斯图尔特",
    "terry":"特里", "tim":"蒂姆", "tom":"汤姆", "tony":"托尼", "will":"威尔", "william":"威廉",
    "van":"范", "von":"冯", "de":"德", "di":"迪", "da":"达", "dos":"多斯", "das":"达斯",
}
INITIAL = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", (
    "艾", "比", "西", "迪", "伊", "艾弗", "吉", "艾奇", "艾", "杰", "凯", "埃尔", "埃姆",
    "恩", "欧", "皮", "丘", "阿尔", "埃斯", "蒂", "尤", "维", "达布柳", "埃克斯", "怀", "泽德",
)))
XML = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
HAN = re.compile(r"^[\u3400-\u9fff·]{1,24}$")


def name_form(name):
    return " ".join(unicodedata.normalize("NFKC", name).casefold().replace("’", "'").split())


def latin(name):
    name = name_form(name).translate(str.maketrans({"ø":"o","ł":"l","đ":"d","ß":"ss","æ":"ae","œ":"oe","þ":"th","ð":"d","ı":"i","ŋ":"ng"}))
    return "".join(ch for ch in unicodedata.normalize("NFKD", name) if not unicodedata.combining(ch))


def terms(name):
    return re.findall(r"[^\W\d_]+(?:['’][^\W\d_]+)*", unicodedata.normalize("NFKC", name), re.UNICODE)


def dictionary_matches(path, target, simplify):
    entries = defaultdict(list)
    with ZipFile(path) as workbook:
        shared = []
        with workbook.open("xl/sharedStrings.xml") as stream:
            elements = ET.iterparse(stream, events=("start", "end"))
            _, root = next(elements)
            for event, element in elements:
                if event == "end" and element.tag == XML + "si":
                    shared.append("".join(el.text or "" for el in element.iter(XML + "t")))
                    root.remove(element)
        with workbook.open("xl/worksheets/sheet1.xml") as stream:
            elements = ET.iterparse(stream, events=("start", "end"))
            for event, element in elements:
                if event == "start" and element.tag == XML + "sheetData":
                    sheet = element
                if event != "end" or element.tag != XML + "row":
                    continue
                values = {}
                for cell in element:
                    value = cell.findtext(XML + "v")
                    if value and cell.get("t") == "s":
                        values[cell.get("r")[0]] = shared[int(value)]
                spelling = name_form(values.get("A", ""))
                key = latin(spelling)
                if key in target:
                    raw = values.get("C", "")
                    label = simplify(re.split(r"\s*[（(]", raw, maxsplit=1)[0].strip(" ·"))
                    if HAN.fullmatch(label) and label.strip("·"):
                        entries[key].append((spelling, values.get("B", ""), label))
                sheet.remove(element)
    return entries


VOWELS = "AA AE AH AO AW AY EH ER EY IH IY OW OY UH UW".split()
VOWEL_GROUP = dict(zip(VOWELS, "a a e o ao ai e er ei i i o oi u u".split()))
SOUNDS = dict(zip(VOWELS, "阿 埃 额 奥 奥 艾 埃 厄 埃 伊 伊 欧 奥伊 乌 乌".split()))
CODA = dict(zip("B CH D DH F G HH JH K L M N NG P R S SH T TH V W Y Z ZH".split(),
                "布 奇 德 德 夫 格 赫 杰 克 尔 姆 恩 亨 普 尔 斯 什 特 思 夫 沃 耶 兹 日".split()))
BASE = {
    "B":"巴 贝 比 博 布", "P":"帕 佩 皮 波 普", "M":"马 梅 米 莫 穆", "F":"法 费 菲 福 弗",
    "V":"瓦 韦 维 沃 武", "W":"瓦 韦 威 沃 乌", "D":"达 德 迪 多 杜", "T":"塔 泰 蒂 托 图",
    "N":"纳 内 尼 诺 努", "L":"拉 勒 利 洛 卢", "R":"拉 雷 里 罗 鲁", "G":"加 格 吉 戈 古",
    "K":"卡 凯 基 科 库", "HH":"哈 黑 希 霍 胡", "S":"萨 塞 西 索 苏", "Z":"扎 泽 齐 佐 祖",
    "SH":"沙 谢 希 肖 舒", "ZH":"扎 热 日 若 茹", "CH":"查 切 奇 乔 丘", "JH":"贾 杰 吉 乔 朱",
    "TH":"萨 塞 西 索 苏", "DH":"达 德 迪 多 杜", "Y":"亚 耶 伊 约 尤",
}
COLUMN = {"a":0,"ai":0,"ao":0,"e":1,"er":1,"ei":1,"i":2,"o":3,"oi":3,"u":4}
NASAL = {
    ("M","a"):"曼", ("M","e"):"门", ("M","i"):"明", ("B","a"):"班", ("B","e"):"本", ("B","i"):"宾",
    ("D","a"):"丹", ("D","e"):"登", ("T","a"):"坦", ("K","a"):"坎", ("K","e"):"肯", ("K","i"):"金",
    ("L","a"):"兰", ("L","e"):"伦", ("L","i"):"林", ("S","a"):"桑", ("JH","o"):"琼",
    ("P","e"):"彭", ("P","a"):"潘", ("R","e"):"伦", ("F","a"):"方", ("F","e"):"芬",
    ("HH","a"):"汉", ("HH","e"):"亨", ("N","a"):"南", ("SH","a"):"尚", ("W","a"):"万",
}
SINGLE = dict(zip("abcdefghijklmnopqrstuvwxyz", "AE B K D EH F G HH IH JH K L M N OW P K R S T UW V W KS Y Z".split()))
DIGRAPHS = {"tion":("SH","AH","N"), "sch":("SH",), "ch":("CH",), "sh":("SH",), "th":("TH",),
            "ph":("F",), "ck":("K",), "ng":("NG",), "ou":("UW",), "oo":("UW",), "ea":("IY",),
            "ee":("IY",), "ai":("AY",), "ay":("AY",), "ei":("EY",), "au":("AO",), "oi":("OY",)}
LOCAL_PHONES = {
    "法":{"ch":("SH",),"j":("ZH",),"ou":("UW",),"eau":("OW",),"e":("AH",)},
    "德":{"ch":("HH",),"sch":("SH",),"j":("Y",),"w":("V",),"z":("T","S"),"ei":("AY",)},
    "意":{"gn":("N","Y"),"gli":("L","Y","IY"),"ci":("CH","IY"),"ce":("CH","EH"),"ge":("JH","EH"),"gi":("JH","IY")},
    "西":{"j":("HH",),"ll":("Y",),"ñ":("N","Y"),"rr":("R",),"z":("S",),"ce":("S","EH"),"ci":("S","IY")},
    "葡":{"j":("ZH",),"lh":("L","Y"),"nh":("N","Y"),"ão":("AW","N"),"ç":("S",),"rr":("HH",)},
    "荷":{"ij":("AY",),"sch":("S","K"),"g":("HH",),"j":("Y",),"oe":("UW",)},
    "波":{"sz":("SH",),"cz":("CH",),"rz":("ZH",),"w":("V",),"j":("Y",)},
    "捷":{"ch":("HH",),"j":("Y",),"č":("CH",),"š":("SH",),"ž":("ZH",),"ř":("R","ZH")},
    "土":{"ç":("CH",),"ş":("SH",),"ğ":(),"ı":("AH",),"c":("JH",),"j":("ZH",)},
}


def sound_spelling(word, language):
    rules = {**DIGRAPHS, **LOCAL_PHONES.get(language, {})}
    pattern = "|".join(sorted(rules, key=len, reverse=True)) + "|."
    spelling = name_form(word)
    if language in ("英","美","爱尔兰","加","澳") and len(spelling) > 3 and spelling.endswith("e"):
        spelling = spelling[:-1]
    if language == "法" and len(spelling) > 4 and spelling.endswith(("e","s","t","x")):
        spelling = spelling[:-1]
    sounds = []
    for token in re.findall(pattern, spelling):
        if token in rules:
            sounds.extend(rules[token])
        else:
            for ch in latin(token):
                sounds.extend(("K","S") if ch == "x" else (SINGLE[ch],) if ch in SINGLE else ())
    return sounds


def render_phones(sounds):
    out, onset = [], []
    for index, sound in enumerate(sounds):
        if not sound:
            continue
        if sound not in SOUNDS:
            if onset[-1:] != [sound]:
                onset.append(sound)
            continue
        group = VOWEL_GROUP[sound]
        head = onset[-1] if onset else ""
        out.extend(CODA.get(x, "") for x in onset[:-1])
        nasal = index + 1 < len(sounds) and sounds[index + 1] in {"N", "NG"} and (index + 2 == len(sounds) or sounds[index + 2] not in SOUNDS)
        combined = NASAL.get((head, group)) if nasal else ""
        if combined:
            sounds[index + 1] = ""
        out.append(combined or (BASE[head].split()[COLUMN[group]] if head in BASE else SOUNDS[sound]))
        if group == "er" and head not in ("R", "L"):
            out.append("尔")
        onset.clear()
    out.extend(CODA.get(x, "") for x in onset)
    return "".join(out)


class Transliterator:
    def __init__(self, names, sources, simplify):
        target = {latin(t) for name in names for t in [name, *terms(name)] if t}
        self.words = dictionary_matches(sources.fetch("扩展/name-completion/names.xlsx", RESOURCES["names.xlsx"]), target, simplify)
        self.cedpane = {}
        with sources.fetch("扩展/name-completion/cedpane.tsv", RESOURCES["cedpane.tsv"]).open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                key = latin(row["Word"])
                zh = row["Simplified"].strip()
                if key in target and HAN.fullmatch(zh) and zh.strip("·"):
                    self.cedpane.setdefault(key, zh)
        self.phones = {}
        with sources.fetch("扩展/name-completion/cmudict.dict", RESOURCES["cmudict.dict"]).open(encoding="utf-8") as f:
            for line in f:
                word, _, phones = line.partition(" ")
                if word in target and word not in self.phones:
                    self.phones[word] = re.sub(r"\d", "", phones.split("#", 1)[0]).split()

    def lookup(self, word, language):
        normalized = name_form(word)
        candidates = self.words.get(latin(word), ())
        matching = [label for spelling, langs, label in candidates
                    if spelling == normalized and any(lang in langs for lang in language.split(";") if lang)]
        if matching:
            return matching[0]
        exact = {label for spelling, _, label in candidates if spelling == normalized}
        if len(exact) == 1:
            return next(iter(exact))
        for _, langs, label in candidates:
            if language and any(lang in langs for lang in language.split(";") if lang):
                return label
        return sorted(exact, key=lambda label: (len(label), label))[0] if exact else ""

    def label(self, name, nationality):
        language = LANGUAGE.get(nationality.casefold(), "")
        whole = self.lookup(name, language)
        if whole:
            return whole, DICTIONARY
        rendered, refs = [], set()
        for word in terms(name):
            if HAN.fullmatch(word):
                rendered.append(word)
                continue
            normalized = latin(word)
            if len(word) <= 3 and word.isascii() and word.isupper():
                label = "".join(INITIAL[letter] for letter in word)
            elif (language in ("英","美","爱尔兰","加","澳") or normalized in {"van","von","de","di","da","dos","das"}) and normalized in COMMON:
                label = COMMON[normalized]
            elif translated := self.lookup(word, language):
                label = translated
                refs.add(DICTIONARY)
            elif (translated := self.cedpane.get(normalized)) and word[:1].isupper() and len(word) > 2:
                label = translated
                refs.add(CEDPANE)
            else:
                if language in ("", "英","美","爱尔兰","加","澳") and normalized in self.phones:
                    sounds = self.phones[normalized].copy()
                    refs.add(CMU)
                else:
                    sounds = sound_spelling(word, language.split(";")[0])
                label = render_phones(sounds)
            if label:
                rendered.append(label)
        return "·".join(rendered), " | ".join(sorted(refs))
