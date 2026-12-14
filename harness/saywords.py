"""Words as a voice should say them (Basalt+): fixes for text the speech models misread, applied to every line before
it's spoken (harness/cbox.py, harness/voice.py)."""
import re

# a short abbreviation in capitals with 's or s ("TJ's", "PCs", "CEO's"): read as letters ("T J's"), where the models
# otherwise make a word of it ("jhays")
_ABBR = re.compile(r"\b([A-Z]{2,3})(['’]s|s)\b")


def tidy(text: str) -> str:
    return _ABBR.sub(lambda m: " ".join(m.group(1)) + m.group(2), text or "")
