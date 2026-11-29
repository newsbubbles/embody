"""The few marks of markdown a world's telling may carry, read into HTML for what is written outside a page (the RSS
feed at /chronicle.xml). A page that reads the same marks in the browser keeps the two alike.

    html(text, head=3)    the whole text as HTML, its highest heading as <h3>
    plain(line)           one line, the words alone, for a title

It reads # to ###### headings, lists (- * + and 1.), a rule (---), **strong**, *leaning*, ***both***, the same with _,
and a backslash before a mark to keep the mark. What it does not know stays as typed, and every word is escaped. It
reads marks, never words: a letter is any letter or digit in any script."""

from __future__ import annotations

import html as _html
import re
from typing import Any

HEAD = re.compile(r"^(#{1,6})\s+(.+?)(?:\s+#+)?$")
ITEM = re.compile(r"^(?:[-*+]|(\d{1,3})[.)])\s+(.+)$")
RULE = re.compile(r"^(?:(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,})$")
KEPT = set("\\*_#+-.)`>[]!")  # what a backslash before it keeps as typed


def esc(text: str) -> str:
    return _html.escape(text, quote=False)


def _letter(ch: str) -> bool:
    return ch.isalnum()


def _flat(marks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Marks may sit inside one another: lay them flat, as stretches that do not overlap, in order."""
    cuts = sorted({edge for m in marks for edge in (m["at"], m["end"])})
    out: list[dict[str, Any]] = []
    for at, end in zip(cuts, cuts[1:]):
        over = [m for m in marks if m["at"] <= at and m["end"] >= end]
        if not over:
            continue
        b = any(m["b"] for m in over)
        i = any(m["i"] for m in over)
        if out and out[-1]["end"] == at and out[-1]["b"] == b and out[-1]["i"] == i:
            out[-1]["end"] = end
        else:
            out.append({"at": at, "end": end, "b": b, "i": i})
    return out


def words(raw: Any) -> tuple[str, list[dict[str, Any]]]:
    """One line as (text, marks): the words with the marks taken out, and where each mark falls {at, end, b, i}."""
    src = " ".join(str(raw or "").split())
    parts: list[Any] = []
    run: list[str] = []
    i = 0
    while i < len(src):
        ch = src[i]
        if ch == "\\" and i + 1 < len(src) and src[i + 1] in KEPT:
            run.append(src[i + 1])
            i += 2
            continue
        if ch not in "*_":
            run.append(ch)
            i += 1
            continue
        n = 1
        while i + n < len(src) and src[i + n] == ch:
            n += 1
        before = src[i - 1] if i else " "
        after = src[i + n] if i + n < len(src) else " "
        if run:
            parts.append("".join(run))
            run = []
        parts.append({"ch": ch, "n": n, "pair": None,
                      # a mark opens against a word and closes against one; _ inside a word is only a letter
                      "opens": n <= 3 and after != " " and (ch == "*" or not _letter(before)),
                      "closes": n <= 3 and before != " " and (ch == "*" or not _letter(after))})
        i += n
    if run:
        parts.append("".join(run))
    waiting: list[int] = []
    for index, part in enumerate(parts):
        if isinstance(part, str):
            continue
        met = False
        if part["closes"]:
            for k in range(len(waiting) - 1, -1, -1):
                first = parts[waiting[k]]
                if first["ch"] != part["ch"] or first["n"] != part["n"]:
                    continue
                first["pair"] = index
                part["pair"] = waiting[k]
                del waiting[k:]  # what opened inside and never closed stays as typed
                met = True
                break
        if not met and part["opens"]:
            waiting.append(index)
    text = ""
    marks: list[dict[str, Any]] = []
    began: dict[int, int] = {}
    for index, part in enumerate(parts):
        if isinstance(part, str):
            text += part
        elif part["pair"] is None:
            text += part["ch"] * part["n"]
        elif part["pair"] > index:
            began[index] = len(text)
        elif len(text) > began[part["pair"]]:
            marks.append({"at": began[part["pair"]], "end": len(text), "b": part["n"] > 1, "i": part["n"] != 2})
    return text, _flat(marks)


def read(text: Any) -> list[dict[str, Any]]:
    """The text as blocks, in order: head {level, depth, text, marks}, para {text, marks}, list {ordered, start,
    items}, rule. A blank line parts paragraphs; a list may follow a paragraph with no blank line, and a plain line
    straight after a list line belongs to it."""
    blocks: list[dict[str, Any]] = []
    last: dict[str, Any] | None = None
    for raw in str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.strip()
        if not line:
            last = None
            continue
        if RULE.match(line):
            blocks.append({"kind": "rule"})
            last = None
            continue
        hit = HEAD.match(line)
        if hit:
            blocks.append({"kind": "head", "level": len(hit.group(1)), "lines": [hit.group(2)]})
            last = None
            continue
        hit = ITEM.match(line)
        if hit:
            ordered = hit.group(1) is not None
            group = blocks[-1] if blocks else None
            if not group or group["kind"] != "list" or group["ordered"] != ordered:
                group = {"kind": "list", "ordered": ordered, "start": int(hit.group(1)) if ordered else 1, "items": []}
                blocks.append(group)
            last = {"lines": [hit.group(2)]}
            group["items"].append(last)
        elif last:
            last["lines"].append(line)
        else:
            last = {"kind": "para", "lines": [line]}
            blocks.append(last)
    top = min([b["level"] for b in blocks if b["kind"] == "head"] or [6])
    for b in blocks:
        if b["kind"] == "head":
            b["depth"] = b["level"] - top
        for part in b.get("items") or ([b] if b.get("lines") is not None else []):
            part["text"], part["marks"] = words(" ".join(part.pop("lines")))
    return blocks


def _paint(text: str, marks: list[dict[str, Any]]) -> str:
    out = []
    at = 0
    for m in marks:
        out.append(esc(text[at:m["at"]]))
        piece = esc(text[m["at"]:m["end"]])
        if m["i"]:
            piece = f"<em>{piece}</em>"
        if m["b"]:
            piece = f"<strong>{piece}</strong>"
        out.append(piece)
        at = m["end"]
    out.append(esc(text[at:]))
    return "".join(out)


def plain(line: Any) -> str:
    return words(line)[0]


def html(text: Any, head: int = 3) -> str:
    """The text as HTML. `head` is the tag the text's highest heading becomes (3: <h3>); the ones under it step down,
    none past <h6>."""
    out = []
    for b in read(text):
        if b["kind"] == "rule":
            out.append("<hr>")
        elif b["kind"] == "list":
            tag = "ol" if b["ordered"] else "ul"
            start = f' start="{b["start"]}"' if b["ordered"] and b["start"] > 1 else ""
            out.append(f"<{tag}{start}>" + "".join(f"<li>{_paint(x['text'], x['marks'])}</li>" for x in b["items"]) +
                       f"</{tag}>")
        else:
            tag = f"h{min(head + b['depth'], 6)}" if b["kind"] == "head" else "p"
            out.append(f"<{tag}>{_paint(b['text'], b['marks'])}</{tag}>")
    return "".join(out)
