"""中、英、阿三语的轻量语言识别和文案选择。"""

from __future__ import annotations

import re
from typing import Literal


Language = Literal["zh", "en", "ar"]
ARABIC_PATTERN = re.compile(r"[\u0600-\u06ff]")
CHINESE_PATTERN = re.compile(r"[\u4e00-\u9fff]")


def detect_language(text: str) -> Language:
    """优先识别阿拉伯文和中文；其他输入按英文处理。"""

    if ARABIC_PATTERN.search(text):
        return "ar"
    if CHINESE_PATTERN.search(text):
        return "zh"
    return "en"


def is_rtl(language: Language) -> bool:
    return language == "ar"
