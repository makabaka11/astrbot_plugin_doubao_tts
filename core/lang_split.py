"""文本语种切分。

豆包 ICL 2.0 不支持跨语种合成，但其 zh-cn 模式支持中英混。
本模块把任意输入文本按「句子」划分为若干「同语种段」，仅区分：
    - "zh-cn"  中文 / 英文 / 数字 / 标点（豆包走中英混前端）
    - "ja"     日文（句子里包含平假名/片假名假名字符的整句视为日文）

切分粒度：句子级。理由 —— 日文汉字与中文汉字共用 CJK 区间，字符级切分会把
一句日语切碎（"今日"→zh / "は"→ja / "天気"→zh ...），导致每段几个字单独合成，
拼接出来的语音完全失去韵律。按句子整段判定语种是工程上最稳的做法，前提是
用户不会在同一个句子内中日混写（实际场景几乎不会）。
"""

from __future__ import annotations

import re

# 平假名 + 片假名 + 半角片假名 + 长音符号
_HIRAGANA = r"぀-ゟ"
_KATAKANA = r"゠-ヿ"
_HALFWIDTH_KATAKANA = r"ｦ-ﾟ"

_JA_KANA_RE = re.compile(f"[{_HIRAGANA}{_KATAKANA}{_HALFWIDTH_KATAKANA}]")

# 句末标点（中/英/日通用）—— 把文本切成句子的边界
# 注意要保留标点跟在前一句末尾，所以用 lookbehind / 后处理
# 包含：。！？!? 换行 ～ 全角省略号、分号、冒号；这些都是常见的中日文断句符号
_SENTENCE_SEP_RE = re.compile(r"([。！？!?～~\n；;])")


def _has_kana(text: str) -> bool:
    """文本是否含日文假名（用于判定整句语种）。"""
    return bool(_JA_KANA_RE.search(text))


def _split_into_sentences(text: str) -> list[str]:
    """按句末标点切句，标点保留在前一句末尾。空段会被丢弃。"""
    parts = _SENTENCE_SEP_RE.split(text)
    sentences: list[str] = []
    buf = ""
    for chunk in parts:
        if not chunk:
            continue
        if _SENTENCE_SEP_RE.fullmatch(chunk):
            # 把这个标点附到前一句
            buf += chunk
            sentences.append(buf)
            buf = ""
        else:
            buf += chunk
    if buf.strip():
        sentences.append(buf)
    return [s for s in sentences if s.strip()]


def split_by_language(text: str) -> list[tuple[str, str]]:
    """把文本切成 [(language, segment_text), ...]，相邻同语种段会被合并。

    判定规则：
    1. 按句末标点（。！？!?\\n）切句
    2. 每个句子整句判定 —— 含假名 → ja，否则 → zh-cn
    3. 相邻同语种句合并为一段，连同它们之间的边界标点

    输入为空 → 返回 []。
    """
    if not text:
        return []

    sentences = _split_into_sentences(text)
    if not sentences:
        return []

    # 1. 每句判定语种
    tagged: list[tuple[str, str]] = []
    for s in sentences:
        lang = "ja" if _has_kana(s) else "zh-cn"
        tagged.append((lang, s))

    # 2. 合并相邻同语种
    merged: list[tuple[str, str]] = []
    cur_lang, cur_text = tagged[0]
    for lang, s in tagged[1:]:
        if lang == cur_lang:
            cur_text += s
        else:
            merged.append((cur_lang, cur_text))
            cur_lang, cur_text = lang, s
    merged.append((cur_lang, cur_text))

    return [(lang, seg) for lang, seg in merged if seg.strip()]


def detect_languages(text: str) -> set[str]:
    """返回文本中出现的语种集合（'zh-cn' 和/或 'ja'）。"""
    return {lang for lang, _ in split_by_language(text)}
