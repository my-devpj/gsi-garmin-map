"""Canonical ASCII/Romaji naming for all 130 GSI regions and 4,434 zukaku sheets.

Produces Garmin-friendly filenames in the format:
    <region_romaji>_<go:02d>_<ban:02d>_<kana_romaji>.img
Example:
    高山 7-2 上高地 (かみこうち) -> takayama_07_02_kamikouchi.img
    横須賀 5-3 鎌倉 (かまくら)   -> yokosuka_05_03_kamakura.img
"""

from __future__ import annotations

import re
from typing import Any

# Complete 130 official GSI 1:200,000 総図名 -> clean ASCII Romaji
REGION_ROMAJI_BY_CODE: dict[str, str] = {
    "r001": "shibetoro",
    "r002": "wakkanai",
    "r003": "bettobu",
    "r004": "shana",
    "r005": "esashi",
    "r006": "teshio",
    "r007": "urumobetsuko",
    "r008": "atoyamisaki",
    "r009": "shiretokomisaki",
    "r010": "abashiri",
    "r011": "monbetsu",
    "r012": "nayoro",
    "r013": "haboro",
    "r014": "shikotanto",
    "r015": "shibetsu",
    "r016": "shari",
    "r017": "kitami",
    "r018": "asahikawa",
    "r019": "rumoi",
    "r020": "nemuro",
    "r021": "kushiro",
    "r022": "obihiro",
    "r023": "yubaridake",
    "r024": "sapporo",
    "r025": "iwanai",
    "r026": "hiroo",
    "r027": "urakawa",
    "r028": "tomakomai",
    "r029": "muroran",
    "r030": "kudo",
    "r031": "shiriyazaki",
    "r032": "hakodate",
    "r033": "oshimaoshima",
    "r034": "noheji",
    "r035": "aomori",
    "r036": "hachinohe",
    "r037": "hirosaki",
    "r038": "fukaura",
    "r039": "morioka",
    "r040": "akita",
    "r041": "oga",
    "r042": "ichinoseki",
    "r043": "shinjo",
    "r044": "sakata",
    "r045": "ishinomaki",
    "r046": "sendai",
    "r047": "murakami",
    "r048": "aikawa",
    "r049": "fukushima",
    "r050": "niigata",
    "r051": "nagaoka",
    "r052": "wajima",
    "r053": "shirakawa",
    "r054": "nikko",
    "r055": "takada",
    "r056": "toyama",
    "r057": "nanao",
    "r058": "mito",
    "r059": "utsunomiya",
    "r060": "nagano",
    "r061": "takayama",
    "r062": "kanazawa",
    "r063": "saigo",
    "r064": "chiba",
    "tokyo": "tokyo",
    "r066": "kofu",
    "r067": "iida",
    "r068": "gifu",
    "r069": "miyazu",
    "r070": "tottori",
    "r071": "matsue",
    "r072": "taisha",
    "r073": "otaki",
    "r074": "yokosuka",
    "r075": "shizuoka",
    "r076": "toyohashi",
    "r077": "nagoya",
    "r078": "kyoto_osaka",
    "r079": "himeji",
    "r080": "takahashi",
    "r081": "hamada",
    "r082": "mishima",
    "r083": "miyakejima",
    "r084": "omaezaki",
    "r085": "iragomisaki",
    "r086": "ise",
    "r087": "wakayama",
    "r088": "tokushima",
    "r089": "okayama_marugame",
    "r090": "hiroshima",
    "r091": "yamaguchi",
    "r092": "kogushi",
    "r093": "izuhara",
    "r094": "mikurajima",
    "r095": "kinomoto",
    "r096": "tanabe",
    "r097": "tsurugisan",
    "r098": "kochi",
    "r099": "matsuyama",
    "r100": "nakatsu",
    "r101": "fukuoka",
    "r102": "karatsu",
    "r103": "hachijojima",
    "r104": "kubokawa",
    "r105": "uwajima",
    "r106": "oita",
    "r107": "kumamoto",
    "r108": "nagasaki",
    "r109": "fukue",
    "r110": "nobeoka",
    "r111": "yatsushiro",
    "r112": "nomozaki",
    "r113": "tomie",
    "r114": "miyazaki",
    "r115": "kagoshima",
    "r116": "koshikijima",
    "r117": "kaimondake",
    "r118": "kuroshima",
    "r119": "yakushima",
    "r120": "nakanoshima",
    "r121": "takarajima",
    "r122": "amamioshima",
    "r123": "ogasawara",
    "r124": "tokunoshima",
    "r125": "yoronto",
    "r126": "naha",
    "r127": "kumejima",
    "r128": "uotsurijima",
    "r129": "miyakojima",
    "r130": "ishigakijima",
}

_DIGRAPHS: dict[str, str] = {
    "きゃ": "kya", "きゅ": "kyu", "きょ": "kyo",
    "しゃ": "sha", "しゅ": "shu", "しょ": "sho",
    "ちゃ": "cha", "ちゅ": "chu", "ちょ": "cho",
    "にゃ": "nya", "にゅ": "nyu", "にょ": "nyo",
    "ひゃ": "hya", "ひゅ": "hyu", "ひょ": "hyo",
    "みゃ": "mya", "みゅ": "myu", "みょ": "myo",
    "りゃ": "rya", "りゅ": "ryu", "りょ": "ryo",
    "ぎゃ": "gya", "ぎゅ": "gyu", "ぎょ": "gyo",
    "じゃ": "ja",  "じゅ": "ju",  "じょ": "jo",
    "ぢゃ": "ja",  "ぢゅ": "ju",  "ぢょ": "jo",
    "びゃ": "bya", "びゅ": "byu", "びょ": "byo",
    "ぴゃ": "pya", "ぴゅ": "pyu", "ぴょ": "pyo",
    "ふぁ": "fa",  "ふぃ": "fi",  "ふぇ": "fe", "ふぉ": "fo",
    "てぃ": "ti",  "でぃ": "di",  "うぃ": "wi", "うぇ": "we",
}

_MONOGRAPHS: dict[str, str] = {
    "あ": "a", "い": "i", "う": "u", "え": "e", "お": "o",
    "か": "ka", "き": "ki", "く": "ku", "け": "ke", "こ": "ko",
    "さ": "sa", "し": "shi", "す": "su", "せ": "se", "そ": "so",
    "た": "ta", "ち": "chi", "つ": "tsu", "て": "te", "と": "to",
    "な": "na", "に": "ni", "ぬ": "nu", "ね": "ne", "の": "no",
    "は": "ha", "ひ": "hi", "ふ": "fu", "へ": "he", "ほ": "ho",
    "ま": "ma", "み": "mi", "む": "mu", "め": "me", "も": "mo",
    "や": "ya", "ゆ": "yu", "よ": "yo",
    "ら": "ra", "り": "ri", "る": "ru", "れ": "re", "ろ": "ro",
    "わ": "wa", "ゐ": "i", "ゑ": "e", "を": "o", "ん": "n",
    "が": "ga", "ぎ": "gi", "ぐ": "gu", "げ": "ge", "ご": "go",
    "ざ": "za", "じ": "ji", "ず": "zu", "ぜ": "ze", "ぞ": "zo",
    "だ": "da", "ぢ": "ji", "づ": "zu", "で": "de", "ど": "do",
    "ば": "ba", "び": "bi", "ぶ": "bu", "べ": "be", "ぼ": "bo",
    "ぱ": "pa", "ぴ": "pi", "ぷ": "pu", "ぺ": "pe", "ぽ": "po",
    "ぁ": "a", "ぃ": "i", "ぅ": "u", "ぇ": "e", "ぉ": "o",
    "ゃ": "ya", "ゅ": "yu", "ょ": "yo",
}


def hiragana_to_romaji(kana: str) -> str:
    """Convert pure hiragana string to clean lowercase Hepburn ASCII romaji."""
    s = (kana or "").strip()
    out: list[str] = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "っ":
            # Sokuon: double the leading consonant of the next kana
            nxt = ""
            if i + 2 < n and s[i + 1 : i + 3] in _DIGRAPHS:
                nxt = _DIGRAPHS[s[i + 1 : i + 3]]
            elif i + 1 < n and s[i + 1] in _MONOGRAPHS:
                nxt = _MONOGRAPHS[s[i + 1]]
            if nxt:
                out.append("t" if nxt.startswith("ch") else nxt[0])
            i += 1
            continue
        if i + 1 < n and s[i : i + 2] in _DIGRAPHS:
            out.append(_DIGRAPHS[s[i : i + 2]])
            i += 2
            continue
        if ch in _MONOGRAPHS:
            out.append(_MONOGRAPHS[ch])
            i += 1
            continue
        if ch.isascii() and ch.isalnum():
            out.append(ch.lower())
        i += 1
    slug = "".join(out)
    slug = re.sub(r"[^a-z0-9_]+", "", slug)
    return slug or "map"


def zukaku_img_stem(zukaku: dict[str, Any]) -> str:
    """Return canonical filename stem: `<region_romaji>_<go:02d>_<ban:02d>_<kana_romaji>`."""
    rc = str(zukaku.get("region_code") or "map")
    reg_romaji = REGION_ROMAJI_BY_CODE.get(rc, rc)
    go = int(zukaku["go"])
    ban = int(zukaku["ban"])
    kana_romaji = hiragana_to_romaji(str(zukaku.get("kana") or ""))
    return f"{reg_romaji}_{go:02d}_{ban:02d}_{kana_romaji}"


def zukaku_img_filename(zukaku: dict[str, Any]) -> str:
    return f"{zukaku_img_stem(zukaku)}.img"
