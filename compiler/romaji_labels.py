"""Zero-dependency Japanese (GSI knj + kana) -> English/Romaji ASCII label formatter.

Conforms to the Geospatial Information Authority of Japan (GSI) official
"Rules on English Notation of Geographical Names, etc." (地名等の英語表記規程,
amended March 2026 / 国地達第5号) while targeting strictly printable ASCII
(CodePage=1252) so Non-APAC / US / EU / Global Garmin devices display crisp
English/Romaji labels with zero mojibake.
"""

from __future__ import annotations

import re
import unicodedata

# Official GSI Annex 1 (別紙1) Hepburn kana -> ASCII Romaji tables
# (including all special syllables in 備考3; katakana normalized to hiragana first)
_DIGRAPHS: dict[str, str] = {
    "きゃ": "kya", "きゅ": "kyu", "きょ": "kyo", "きぇ": "kye",
    "しゃ": "sha", "しゅ": "shu", "しょ": "sho", "しぇ": "she",
    "ちゃ": "cha", "ちゅ": "chu", "ちょ": "cho", "ちぇ": "che",
    "にゃ": "nya", "にゅ": "nyu", "にょ": "nyo", "にぇ": "nye",
    "ひゃ": "hya", "ひゅ": "hyu", "ひょ": "hyo", "ひぇ": "hye",
    "みゃ": "mya", "みゅ": "myu", "みょ": "myo", "みぇ": "mye",
    "りゃ": "rya", "りゅ": "ryu", "りょ": "ryo", "りぇ": "rye",
    "いぇ": "ye",
    "ぎゃ": "gya", "ぎゅ": "gyu", "ぎょ": "gyo", "ぎぇ": "gye",
    "じゃ": "ja",  "じゅ": "ju",  "じょ": "jo",  "じぇ": "je",
    "ぢゃ": "ja",  "ぢゅ": "ju",  "ぢょ": "jo",
    "びゃ": "bya", "びゅ": "byu", "びょ": "byo", "びぇ": "bye",
    "ぴゃ": "pya", "ぴゅ": "pyu", "ぴょ": "pyo", "ぴぇ": "pye",
    "ふぁ": "fa",  "ふぃ": "fi",  "ふぇ": "fe",  "ふぉ": "fo",
    "ふゃ": "fya", "ふゅ": "fyu", "ふょ": "fyo",
    "てぃ": "ti",  "でぃ": "di",  "とぅ": "tu",  "どぅ": "du", "でゅ": "dyu",
    "うぃ": "wi",  "うぇ": "we",  "うぉ": "wo",
    "ゔぁ": "va",  "ゔぃ": "vi",  "ゔぇ": "ve",  "ゔぉ": "vo",
    "つぁ": "tsa", "つぃ": "tsi", "つぇ": "tse", "つぉ": "tso",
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
    "ゔ": "vu",
    "ぁ": "a", "ぃ": "i", "ぅ": "u", "ぇ": "e", "ぉ": "o",
    "ゃ": "ya", "ゅ": "yu", "ょ": "yo", "ゎ": "wa",
}

_KANJI_CHOME: dict[str, str] = {
    "一": "1", "二": "2", "三": "3", "四": "4", "五": "5",
    "六": "6", "七": "7", "八": "8", "九": "9", "十": "10",
    "十一": "11", "十二": "12",
}

# GSI Article 15(2): Tokyo 23 special wards are rendered as "<Name> City", not "Ward"
_TOKYO_23_WARDS: frozenset[str] = frozenset({
    "千代田区", "中央区", "港区", "新宿区", "文京区", "台東区", "墨田区", "江東区",
    "品川区", "目黒区", "大田区", "世田谷区", "渋谷区", "中野区", "杉並区", "豊島区",
    "北区", "荒川区", "板橋区", "練馬区", "足立区", "葛飾区", "江戸川区",
})

# GSI Article 8(2) & Article 19(1): Official replacement/established exceptions
_EXACT_OVERRIDES: dict[str, str] = {
    "上高地": "Kamikochi",
    "東京都": "Tokyo Metropolis",
    "北海道": "Hokkaido Prefecture",
    "富士山": "Mt. Fuji",
    "阿蘇山": "Mt. Aso",
    "那須岳": "Mt. Nasu",
    "那智山": "Mt. Nachi",
    "琵琶湖": "Lake Biwa",
    "諏訪湖": "Lake Suwa",
    "多摩川": "Tama River",
    "鴨川": "Kamo River",
    "江戸川": "Edogawa River",
    "東京タワー": "Tokyo Tower",
    "東京スカイツリー": "Tokyo Skytree",
    "東京ディズニーランド": "Tokyo Disneyland",
    "東京ディズニーシー": "Tokyo DisneySea",
    "東京ビッグサイト": "Tokyo Big Sight",
    "東京ビッグサイト駅": "Tokyo Big Sight Sta.",
    "東京テレポート駅": "Tokyo Teleport Sta.",
    "レインボーブリッジ": "Rainbow Bridge",
    "新交通ゆりかもめ": "Yurikamome",
    "ゆりかもめ": "Yurikamome",
    "りんかい線": "Rinkai Line",
    "東京モノレール": "Tokyo Monorail",
    "湘南モノレール": "Shonan Monorail",
    "ウエストン碑": "Weston Monument",
    "インフォメーションセンター": "Info Center",
    "ビジターセンター": "Visitor Center",
    "ヘリポート": "Heliport",
    "気象庁": "JMA",
    "皇居": "Imperial Palace",
    "東京大学": "University of Tokyo",
    "東京駅": "Tokyo Sta.",
    "渋谷駅": "Shibuya Sta.",
    "新宿駅": "Shinjuku Sta.",
    "品川駅": "Shinagawa Sta.",
    "上野駅": "Ueno Sta.",
    "鎌倉駅": "Kamakura Sta.",
    "江ノ島": "Enoshima",
    "日本橋": "Nihonbashi Bridge",
    "二重橋": "Nijubashi Bridge",
}

# Prefixes commonly seen on rail lines & public transit (knj_prefix, kana_prefix, en_prefix)
_LINE_PREFIXES: list[tuple[str, str, str]] = [
    ("東京メトロ", "とうきょうめとろ", "Tokyo Metro "),
    ("都営地下鉄", "とえいちかてつ", "Toei "),
    ("都営", "とえい", "Toei "),
    ("JR", "じぇいあーる", "JR "),
    ("小田急", "おだきゅう", "Odakyu "),
    ("東急", "とうきゅう", "Tokyu "),
    ("京王", "けいおう", "Keio "),
    ("西武", "せいぶ", "Seibu "),
    ("東武", "とうぶ", "Tobu "),
    ("京急", "けいきゅう", "Keikyu "),
    ("京成", "けいせい", "Keisei "),
    ("相鉄", "そうてつ", "Sotetsu "),
    ("江ノ島電鉄", "えのしまでんてつ", "Enoden "),
]

_CHOME_KNJ_RE = re.compile(r"^(.+?)\s*[（(]([一二三四五六七八九十]+)[）)]$")
_CHOME_KANA_RE = re.compile(
    r"^(.+?)(?:(\d+)|いっ|に|さん|よん|ご|ろく|なな|はち|きゅう|じゅう)ちょうめ$"
)
_TOKU_RE = re.compile(r"[（(](?:特|名|天|史)[）)]$")
_KANA_TOKU_RE = re.compile(r"[（(](?:とく|めい|てん|し)[）)]$")
_PAREN_ASCII_RE = re.compile(r"[^A-Za-z0-9 .'\-/()&+]")


def _katakana_to_hiragana(text: str) -> str:
    out: list[str] = []
    for ch in text:
        code = ord(ch)
        if 0x30A1 <= code <= 0x30F6:
            out.append(chr(code - 0x60))
        else:
            out.append(ch)
    return "".join(out)


def _normalize_ascii_punct(text: str) -> str:
    out: list[str] = []
    for ch in text:
        code = ord(ch)
        if 0xFF01 <= code <= 0xFF5E:
            out.append(chr(code - 0xFEE0))
        elif ch == "\u3000":
            out.append(" ")
        else:
            out.append(ch)
    return "".join(out)


def _count_morae(kana: str) -> int:
    """Count Japanese morae (音拍数) per GSI Article 8(2):
    っ, ー, ん, and digraphs (きゃ/きゅ/きょ...) each count as 1 mora.
    """
    s = _katakana_to_hiragana(_normalize_ascii_punct(kana)).strip()
    count = 0
    i = 0
    n = len(s)
    while i < n:
        if i + 1 < n and s[i : i + 2] in _DIGRAPHS:
            count += 1
            i += 2
        elif s[i] in _MONOGRAPHS or s[i] in ("っ", "ー"):
            count += 1
            i += 1
        else:
            i += 1
    return count


def _has_pre_suffix_particle_or_geminate(knj_base: str, kana_base: str) -> bool:
    """GSI Article 8(1)(2)-(3): True if geminate (っ) or particle (ヶ/ケ/ノ/の/が) precedes suffix."""
    if kana_base.endswith("っ"):
        return True
    if knj_base.endswith(("ヶ", "ケ", "ノ", "の", "が", "ガ")):
        return True
    return False


def kana_to_display_romaji(kana: str) -> str:
    """Convert hiragana/katakana/mixed ASCII text into GSI Annex 1 Hepburn Romaji (ASCII)."""
    s = _katakana_to_hiragana(_normalize_ascii_punct(kana)).strip()
    if not s:
        return ""

    out: list[str] = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        # Small tsu (geminate consonant): GSI Annex 1 (3) -> double next consonant, 't' before 'ch'
        if ch == "っ":
            if i + 1 < n:
                nxt = _DIGRAPHS.get(s[i + 1 : i + 3]) or _MONOGRAPHS.get(s[i + 1], "")
                if nxt:
                    if nxt.startswith("ch"):
                        out.append("t")
                    elif nxt[0].isalpha() and nxt[0] not in "aeiou":
                        out.append(nxt[0])
            i += 1
            continue
        # Prolonged sound mark 'ー': GSI Annex 1 Remark 2 -> omit
        if ch == "ー":
            i += 1
            continue
        # Digraph match
        if i + 1 < n and s[i : i + 2] in _DIGRAPHS:
            rom = _DIGRAPHS[s[i : i + 2]]
            out.append(rom)
            i += 2
            continue
        # Monograph match
        if ch in _MONOGRAPHS:
            rom = _MONOGRAPHS[ch]
            # GSI Annex 1 (2): insert hyphen after syllabic 'ん' before vowel or 'y' (e.g. かんおんじ -> Kan-onji)
            if ch == "ん":
                out.append("n")
                if i + 1 < n:
                    nxt = _DIGRAPHS.get(s[i + 1 : i + 3]) or _MONOGRAPHS.get(s[i + 1], "")
                    if nxt and nxt[0] in "aeiouy":
                        out.append("-")
                i += 1
                continue
            # GSI Annex 1 (4): omit macrons & shorten ou -> o, oo -> o, uu -> u (keep ii and ei)
            if rom == "u" and out and out[-1].endswith(("o", "u")):
                i += 1
                continue
            if rom == "o" and out and out[-1].endswith("o"):
                i += 1
                continue
            out.append(rom)
            i += 1
            continue
        # Pass through ASCII alphanumerics & basic punctuation
        if ch.isascii() and (ch.isalnum() or ch in " -'/.()&+"):
            out.append(ch)
        elif ch in "・＝":
            out.append(" ")
        i += 1

    raw = "".join(out)
    raw = re.sub(r"\s+", " ", raw).strip()
    if not raw:
        return ""
    return _title_case_romaji(raw)


def _title_case_romaji(text: str) -> str:
    """Title-case words while preserving uppercase acronyms and n-vowel lowercase hyphens (Kan-onji)."""
    words = text.split(" ")
    fixed: list[str] = []
    for w in words:
        if not w:
            continue
        if w.isupper() and len(w) <= 5:
            fixed.append(w)
        else:
            fixed.append(w[0].upper() + w[1:])
    return " ".join(fixed)


def _strip_suffix(knj: str, kana: str, knj_sfx: str, kana_sfxs: tuple[str, ...]) -> tuple[str, str] | None:
    """If knj ends with knj_sfx and kana ends with one of kana_sfxs, return stripped (knj_base, kana_base)."""
    if not knj.endswith(knj_sfx):
        return None
    for ks in kana_sfxs:
        if kana.endswith(ks) and len(kana) > len(ks):
            base_k = kana[: -len(ks)]
            base_j = knj[: -len(knj_sfx)]
            if len(base_k) >= 1 and len(base_j) >= 1:
                return base_j, base_k
    return None


def _sanitize_ascii(text: str) -> str | None:
    s = unicodedata.normalize("NFKC", text)
    s = _PAREN_ASCII_RE.sub("", s)
    s = re.sub(r"\s+", " ", s).strip(" -/")
    if not any(ch.isalnum() for ch in s):
        return None
    return s


def _should_use_replacement(knj_base: str, kana_base: str, prefix_style: bool) -> bool:
    """GSI Article 8(1)-(2) replacement vs addition decision for single natural features.

    - prefix_style=True (Mt., Lake, Cape): replace when >= 3 morae (no geminate/particle).
    - prefix_style=False (River, Pass, Beach): replace when >= 3 morae, or 2 morae & >= 2 chars (no geminate/particle).
    """
    if _has_pre_suffix_particle_or_geminate(knj_base, kana_base):
        return False
    morae = _count_morae(kana_base)
    if morae >= 3:
        return True
    if not prefix_style and morae == 2 and len(knj_base) >= 2:
        return True
    return False


def format_label_en(
    knj: str,
    kana: str | None = None,
    lcls: str = "",
    anno_ctg: int | None = None,
) -> str | None:
    """Format a GSI Japanese label (knj + optional kana) into clean English/Romaji ASCII.

    Follows GSI's official "Rules on English Notation of Geographical Names, etc." (2026).
    Returns None when no safe ASCII representation can be produced (never emits mojibake).
    """
    j = _normalize_ascii_punct((knj or "").strip())
    k = _katakana_to_hiragana(_normalize_ascii_punct((kana or "").strip()))

    if not j and not k:
        return None

    # Strip scenic/monument tags like 上高地（特）
    j = _TOKU_RE.sub("", j).strip()
    k = _KANA_TOKU_RE.sub("", k).strip()

    # GSI Article 16(1): Omit leading 大字 / 字 (Oaza / Aza)
    if j.startswith("大字") and k.startswith("おおあざ") and len(j) > 2:
        j, k = j[2:], k[4:]
    elif j.startswith("字") and k.startswith("あざ") and len(j) > 1:
        j, k = j[1:], k[2:]

    # 1. Exact well-known / official exception overrides
    if j in _EXACT_OVERRIDES:
        return _EXACT_OVERRIDES[j]

    # 2. Pure ASCII input (e.g. "R357", "1505")
    if j and all(ord(c) < 128 for c in j):
        return _sanitize_ascii(j)

    # 3. Chome suffixes (GSI Article 16(2)): 六本木（七） / ろっぽんぎ７ちょうめ -> Roppongi 7
    m_ch_j = _CHOME_KNJ_RE.match(j)
    if m_ch_j and m_ch_j.group(2) in _KANJI_CHOME:
        ch_num = _KANJI_CHOME[m_ch_j.group(2)]
        m_ch_k = _CHOME_KANA_RE.match(k)
        base_k = m_ch_k.group(1) if m_ch_k else k
        if base_k:
            rom = kana_to_display_romaji(base_k)
            if rom:
                return _sanitize_ascii(f"{rom} {ch_num}")

    # 4. If kana is missing, never emit raw Japanese (prevents tofu/mojibake on Non-APAC Garmin)
    if not k:
        return None

    # 5. Railway line prefixes + Line suffix (e.g. 東京メトロ日比谷線 -> Tokyo Metro Hibiya Line)
    if lcls == "lbl_transport" and j.endswith("線") and k.endswith("せん"):
        sub_j = j[:-1]
        sub_k = k[:-2]
        en_pref = ""
        for jp, kp, ep in _LINE_PREFIXES:
            if sub_j.startswith(jp) and sub_k.startswith(kp) and len(sub_k) > len(kp):
                sub_j = sub_j[len(jp) :]
                sub_k = sub_k[len(kp) :]
                en_pref = ep
                break
        rom = kana_to_display_romaji(sub_k)
        if rom:
            return _sanitize_ascii(f"{en_pref}{rom} Line")

    # 6. Expressway JCT / IC / PA / SA (e.g. 有明JCT -> Ariake JCT)
    for tag in ("JCT", "Smart IC", "IC", "PA", "SA"):
        if j.endswith(tag):
            base_k = k
            if base_k.upper().endswith(tag):
                base_k = base_k[: -len(tag)].strip()
            else:
                for ks in ("じぇーしーてぃー", "じぇいしーてぃー", "いんたー", "ぱーきんぐ", "さーびす"):
                    if base_k.endswith(ks):
                        base_k = base_k[: -len(ks)]
                        break
            rom = kana_to_display_romaji(base_k)
            if rom:
                return _sanitize_ascii(f"{rom} {tag}")

    # 7. Stations (GSI Article 23; compact "Sta." for 454px watch readability)
    if lcls == "lbl_station" or j.endswith("駅"):
        # Article 23 exception: 〜新駅 -> ...-shin-eki Sta. (addition method)
        if j.endswith("新駅") and k.endswith("しんえき") and len(k) > 4:
            rom = kana_to_display_romaji(k[:-4])
            if rom:
                return _sanitize_ascii(f"{rom}-shin-eki Sta.")
        st = _strip_suffix(j, k, "駅", ("えき",))
        if st:
            rom = kana_to_display_romaji(st[1])
            if rom:
                return _sanitize_ascii(f"{rom} Sta.")

    # 8. Single natural features with PREFIX English term (GSI Articles 7-8: Mt., Lake, Cape)
    is_mtn = (lcls == "lbl_mountain") or (anno_ctg in (311, 312, 314, 315, 316))
    if is_mtn:
        for knj_sfx, kana_sfxs in (
            ("岳", ("だけ", "たけ")),
            ("嶽", ("だけ", "たけ")),
            ("山", ("やま", "さん", "ざん")),
        ):
            st = _strip_suffix(j, k, knj_sfx, kana_sfxs)
            if st:
                use_repl = _should_use_replacement(st[0], st[1], prefix_style=True)
                rom = kana_to_display_romaji(st[1] if use_repl else k)
                if rom:
                    return _sanitize_ascii(f"Mt. {rom}")

    if lcls == "lbl_water" or anno_ctg == 321:
        st = _strip_suffix(j, k, "湖", ("こ",))
        if st:
            use_repl = _should_use_replacement(st[0], st[1], prefix_style=True)
            rom = kana_to_display_romaji(st[1] if use_repl else k)
            if rom:
                return _sanitize_ascii(f"Lake {rom}")

    if anno_ctg == 343 or (lcls == "lbl_water" and j.endswith("岬")):
        for knj_sfx, kana_sfxs in (
            ("岬", ("みさき", "さき", "ざき")),
            ("崎", ("みさき", "さき", "ざき")),
            ("埼", ("みさき", "さき", "ざき")),
        ):
            st = _strip_suffix(j, k, knj_sfx, kana_sfxs)
            if st:
                # GSI Article 8(1): only 岬 is standard kanji; 崎/埼 use addition method unless 3+ morae 岬
                is_std = (knj_sfx == "岬")
                use_repl = is_std and _should_use_replacement(st[0], st[1], prefix_style=True)
                rom = kana_to_display_romaji(st[1] if use_repl else k)
                if rom:
                    return _sanitize_ascii(f"Cape {rom}")

    # 9. Single natural features with SUFFIX English term (GSI Articles 6-8: River, Pass, Beach, Island)
    if lcls == "lbl_water" or anno_ctg == 322:
        st = _strip_suffix(j, k, "川", ("がわ", "かわ"))
        if st:
            use_repl = _should_use_replacement(st[0], st[1], prefix_style=False)
            rom = kana_to_display_romaji(st[1] if use_repl else k)
            if rom:
                return _sanitize_ascii(f"{rom} River")

    if j.endswith("峠") and k.endswith("とうげ"):
        st = _strip_suffix(j, k, "峠", ("とうげ",))
        if st:
            use_repl = _should_use_replacement(st[0], st[1], prefix_style=False)
            rom = kana_to_display_romaji(st[1] if use_repl else k)
            if rom:
                return _sanitize_ascii(f"{rom} Pass")

    if anno_ctg == 347:
        for knj_sfx, kana_sfxs in (("海岸", ("かいがん",)), ("浜", ("はま", "ばま"))):
            st = _strip_suffix(j, k, knj_sfx, kana_sfxs)
            if st:
                use_repl = _should_use_replacement(st[0], st[1], prefix_style=False)
                rom = kana_to_display_romaji(st[1] if use_repl else k)
                if rom:
                    return _sanitize_ascii(f"{rom} Beach")

    if anno_ctg == 352 and j.endswith("島"):
        # GSI Article 6: Island uses addition method by default (e.g. Ishigakijima Island)
        rom = kana_to_display_romaji(k)
        if rom:
            return _sanitize_ascii(f"{rom} Island")

    # 10. Bridges (GSI Article 21: 大橋 -> addition ...-ohashi Br.; 橋 -> replacement ... Br.)
    if lcls in ("lbl_transport", "") and j.endswith("大橋") and k.endswith("おおはし") and len(k) > 4:
        rom = kana_to_display_romaji(k[:-4])
        if rom:
            return _sanitize_ascii(f"{rom}-ohashi Br.")

    # 11. Shrines & Temples (GSI Article 27: addition method -> Nezu-jinja Shrine / Todaiji Temple)
    if lcls in ("lbl_facility", ""):
        if j.endswith("神社") and k.endswith("じんじゃ") and len(k) > 4:
            rom = kana_to_display_romaji(k[:-4])
            if rom:
                return _sanitize_ascii(f"{rom}-jinja Shrine")
        if j.endswith(("神宮", "大社")) and len(k) > 3:
            rom = kana_to_display_romaji(k)
            if rom:
                return _sanitize_ascii(f"{rom} Shrine")
        if j.endswith("寺") and k.endswith(("でら", "てら", "じ")) and len(k) > 2:
            if k.endswith(("でら", "てら")):
                rom = kana_to_display_romaji(k[:-2])
                sfx = "dera" if k.endswith("でら") else "tera"
                if rom:
                    return _sanitize_ascii(f"{rom}-{sfx} Temple")
            rom = kana_to_display_romaji(k)
            if rom:
                return _sanitize_ascii(f"{rom} Temple")

    # 12. Tokyo 23 special wards (GSI Article 15(2): City, not Ward!)
    if lcls == "lbl_city" and j in _TOKYO_23_WARDS:
        st = _strip_suffix(j, k, "区", ("く",))
        if st:
            rom = kana_to_display_romaji(st[1])
            if rom:
                return _sanitize_ascii(f"{rom} City")

    # 13. Broad natural features (Article 11), administrative units (Articles 13-15), & facilities (Articles 21-28)
    suffix_rules: list[tuple[str, tuple[str, ...], str, set[str] | None]] = [
        # Broad natural features (GSI Article 11 — restricted to natural terrain labels, never towns/facilities!)
        ("山脈", ("さんみゃく",), " Mountain Range", {"lbl_mountain"}),
        ("山地", ("さんち",), " Mountains", {"lbl_mountain"}),
        ("高地", ("こうち",), " Mountains", {"lbl_mountain"}),
        ("連山", ("れんざん",), " Mountains", {"lbl_mountain"}),
        ("高原", ("こうげん",), " Highland", {"lbl_mountain"}),
        ("丘陵", ("きゅうりょう",), " Hills", {"lbl_mountain"}),
        ("台地", ("だいち",), " Plateau", {"lbl_mountain"}),
        ("盆地", ("ぼんち",), " Basin", {"lbl_mountain"}),
        ("平野", ("へいや",), " Plain", {"lbl_mountain"}),
        ("原野", ("げんや",), " Plain", {"lbl_mountain"}),
        ("湿原", ("しつげん",), " Marsh", {"lbl_mountain", "lbl_water"}),
        ("半島", ("はんとう",), " Peninsula", {"lbl_mountain", "lbl_water"}),
        ("海峡", ("かいきょう",), " Strait", {"lbl_water"}),
        ("諸島", ("しょとう",), " Islands", {"lbl_mountain", "lbl_water"}),
        ("群島", ("ぐんとう",), " Islands", {"lbl_mountain", "lbl_water"}),
        ("列島", ("れっとう",), " Islands", {"lbl_mountain", "lbl_water"}),
        # Facilities & water features
        ("トンネル", ("とんねる",), " Tunnel", None),
        ("隧道", ("ずいどう",), " Tunnel", None),
        ("橋", ("ばし", "はし"), " Br.", {"lbl_transport", ""}),
        ("空港", ("くうこう",), " Airport", None),
        ("飛行場", ("ひこうじょう",), " Airport", None),
        ("ふ頭", ("ふとう",), " Pier", None),
        ("埠頭", ("ふとう",), " Pier", None),
        ("港", ("こう", "みなと"), " Port", {"lbl_transport", "lbl_water", ""}),
        ("運河", ("うんが",), " Canal", None),
        ("の池", ("のいけ",), " Pond", {"lbl_water", ""}),
        ("池", ("いけ",), " Pond", {"lbl_water", ""}),
        ("ノ滝", ("のたき",), " Falls", {"lbl_water", ""}),
        ("の滝", ("のたき",), " Falls", {"lbl_water", ""}),
        ("滝", ("たき", "だき"), " Falls", {"lbl_water", ""}),
        ("湾", ("わん",), " Bay", {"lbl_water", ""}),
        ("海", ("かい", "うみ"), " Sea", {"lbl_water"}),
        ("公園", ("こうえん",), " Park", None),
        ("城", ("じょう",), " Castle", {"lbl_facility", ""}),
        ("キャンプ場", ("きゃんぷじょう",), " Camp", None),
        ("ゴルフ場", ("ごるふじょう",), " Golf", None),
        # Administrative divisions (GSI Articles 13-15)
        ("県", ("けん",), " Prefecture", {"lbl_city"}),
        ("府", ("ふ",), " Prefecture", {"lbl_city"}),
        ("郡", ("ぐん",), " County", {"lbl_city"}),
        ("市", ("し",), " City", {"lbl_city"}),
        ("区", ("く",), " Ward", {"lbl_city"}),
        ("町", ("まち", "ちょう"), " Town", {"lbl_city"}),
        ("村", ("むら", "そん"), " Village", {"lbl_city"}),
    ]

    for knj_sfx, kana_sfxs, en_sfx, allowed_cls in suffix_rules:
        if allowed_cls is not None and lcls not in allowed_cls:
            continue
        st = _strip_suffix(j, k, knj_sfx, kana_sfxs)
        if st and len(st[1]) >= 2:
            rom = kana_to_display_romaji(st[1])
            if rom:
                return _sanitize_ascii(f"{rom}{en_sfx}")

    # 14. Default: clean GSI Annex 1 Hepburn Romaji from kana
    rom = kana_to_display_romaji(k)
    return _sanitize_ascii(rom) if rom else None
