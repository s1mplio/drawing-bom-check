"""Make values from two systems comparable.

Drawings and business systems print the same part number in different ways
("BRK-0042", "brk 0042", "BRK0042"). We compare on a key with case and
punctuation removed, but keep the original text for showing to people.
"""
import re


def part_key(part_no: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (part_no or "").upper())


def clean_rev(rev: str) -> str:
    rev = (rev or "").strip().upper()
    return rev.removeprefix("REV").strip(" .:-")


def to_qty(value) -> int:
    match = re.search(r"\d+", str(value))
    if not match:
        raise ValueError(f"No quantity in {value!r}")
    return int(match.group())


def clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).lower()
