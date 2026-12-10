import re


def title_key(value) -> str:
    return re.sub(r"\s+", "", str(value or "")).casefold()


def already_sent(history, title) -> bool:
    key = title_key(title)
    if not key:
        return False
    return any(
        title_key(item.get("title")) == key
        for item in history
        if isinstance(item, dict)
    )
