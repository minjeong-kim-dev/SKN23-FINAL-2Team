# -*- coding: utf-8 -*-
"""Remove git conflict markers; keep the 'Stashed changes' side."""
import re
import sys
from pathlib import Path

def take_stashed(text: str) -> str:
    while "<<<<<<< Updated upstream" in text:
        m = re.search(
            r"<<<<<<< Updated upstream\n(.*?)=======\n(.*?)>>>>>>> Stashed changes\n",
            text,
            re.DOTALL,
        )
        if not m:
            break
        text = text[: m.start()] + m.group(2) + text[m.end() :]
    return text


if __name__ == "__main__":
    for p in map(Path, sys.argv[1:]):
        t = p.read_text(encoding="utf-8")
        if "<<<<<<<" not in t:
            print("skip (no markers):", p)
            continue
        p.write_text(take_stashed(t), encoding="utf-8")
        print("fixed:", p)
