"""Evidence for a text insertion. AX ranges count UTF-16 code units."""

from __future__ import annotations

import unicodedata


def canon(s):
    return unicodedata.normalize("NFC", s.replace("\r\n", "\n").replace("\r", "\n"))


def expected_value(before, text):
    selection = before.get("selection")
    if not selection:
        return None
    pos, count = selection
    original = before["value"].encode("utf-16-le")
    if (
        pos < 0
        or count < 0
        or (pos + count) * 2 > len(original)
        or before.get("length", len(original) // 2) * 2 != len(original)
    ):
        return None
    try:
        return (
            original[: 2 * pos].decode("utf-16-le")
            + text
            + original[2 * (pos + count) :].decode("utf-16-le")
        )
    except UnicodeError:
        return None


def insertion(before, after, text):
    """A repeated string elsewhere or a newly focused editor is not proof."""
    if before.get("tag") != after.get("tag") or not text:
        return False
    target = expected_value(before, text)
    old, new = map(canon, (before.get("value", ""), after.get("value", "")))
    if target is not None:
        return canon(target) == new and new != old
    # With no selection API, a pure insertion anywhere must preserve both sides.
    payload = canon(text)
    if len(new) != len(old) + len(payload):
        return False
    prefix = 0
    while prefix < len(old) and new[prefix] == old[prefix]:
        prefix += 1
    i = new.find(payload, max(0, prefix - len(payload)))
    while 0 <= i <= prefix:
        if new[:i] + new[i + len(payload) :] == old:
            return True
        i = new.find(payload, i + 1)
    return False


def rendered(rows, text):
    """For custom editors, count visible text separately from controls and window titles."""
    s = canon(text)
    if not s.strip():
        return 0
    return sum(
        canon(r.get("value") or r.get("name") or "").count(s)
        for r in rows
        if r.get("role")
        in ("AXTextArea", "AXTextField", "AXStaticText", "AXHeading", "AXComboBox")
    )
