"""Emoji are pictures, drawn on their own line. They never belong inside written or spoken text."""
import re

EMOJI_CHARS = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u23E9-\u23FA\uFE0F\u200D\u20E3]")


def clean(value):
    """Remove emoji from a string, or from every string inside lists and dicts."""
    if isinstance(value, str):
        return re.sub(r"[ \t]{2,}", " ", EMOJI_CHARS.sub("", value)).strip()
    if isinstance(value, list):
        return [clean(v) for v in value]
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    return value
