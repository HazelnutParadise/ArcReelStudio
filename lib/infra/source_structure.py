"""源文的版面结构：集标题、章节标题与分隔线。

源文按行判定，只认整行：一行只写着「第N集」「Episode N」这类标记（可带 Markdown 标题符号与短标题）才算标题，
一行只由 ``---``、``***`` 这类重复符号组成才算分隔线。正文句子里提到「第3集」不算标题。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_NUMERAL = r"[0-9０-９零〇一二三四五六七八九十百千两]+"
#: 标记之后的短标题与标记之间的分隔：空白或常见标点；标记后直接接正文（如「第3集的时候」）不算标题。
_TITLE_TAIL = r"(?:[ \t　:：、.．\-—|｜·]+[^\n]*)?"
_HEADING_PREFIX = r"^[ \t　]*(?:#{1,6}[ \t]*)?"
#: 标题行最长字符数：超过这个长度的行是正文，不是标题。
_HEADING_MAX_CHARS = 60

_EPISODE_HEADING = re.compile(
    _HEADING_PREFIX + rf"(?:第[ \t]*{_NUMERAL}[ \t]*集|(?:episode|ep)\.?[ \t]*\d+)" + _TITLE_TAIL + r"$",
    re.MULTILINE | re.IGNORECASE,
)
_CHAPTER_HEADING = re.compile(
    _HEADING_PREFIX + rf"(?:第[ \t]*{_NUMERAL}[ \t]*[章回节節]|chapter[ \t]*\d+)" + _TITLE_TAIL + r"$",
    re.MULTILINE | re.IGNORECASE,
)
#: 分隔线：整行只有三个及以上的同类分隔符号（可夹空白）。
_SEPARATOR_LINE = re.compile(r"[ \t　]*(?:[-*_=~—－＊·•][ \t　]*){3,}")


@dataclass(frozen=True)
class Heading:
    """一个标题行：``offset`` 是标题行行首在原文里的偏移，``title`` 是去掉 Markdown 标题符号后的整行文字。"""

    offset: int
    title: str


def _headings(pattern: re.Pattern[str], text: str) -> list[Heading]:
    found: list[Heading] = []
    for match in pattern.finditer(text):
        line = match.group(0)
        if len(line.strip()) > _HEADING_MAX_CHARS:
            continue
        found.append(Heading(offset=match.start(), title=line.strip().lstrip("#").strip()))
    return found


def episode_headings(text: str) -> list[Heading]:
    """原文里的集标题行（「第N集」「Episode N」），按出现顺序。"""
    return _headings(_EPISODE_HEADING, text)


def chapter_count(text: str) -> int:
    """原文里的分段标题数：有集标题时数集标题，没有时数章节标题（「第N章」「Chapter N」等）。"""
    episodes = episode_headings(text)
    return len(episodes) if episodes else len(_headings(_CHAPTER_HEADING, text))


def skip_filler(text: str, pos: int, limit: int) -> int:
    """从 ``pos`` 起跳过空白与分隔线，返回下一行正文的行首；``pos`` 所在行剩下的部分有正文时原样返回 ``pos``。

    只按整行跳过，不越过 ``limit``；``pos`` 到 ``limit`` 之间全是空白与分隔线时返回 ``limit``。
    """
    i = pos
    while i < limit:
        newline = text.find("\n", i, limit)
        line_end = limit if newline == -1 else newline
        line = text[i:line_end]
        if line.strip() and _SEPARATOR_LINE.fullmatch(line) is None:
            return i
        i = limit if newline == -1 else newline + 1
    return limit


def has_story_text(text: str) -> bool:
    """除空白与分隔线之外还有文字。"""
    return skip_filler(text, 0, len(text)) < len(text)
