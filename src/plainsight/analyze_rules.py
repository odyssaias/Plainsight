"""Small rules shared by extraction and verification."""
import re

_NEG = re.compile(r"\b(not|never|no|none|neither|nor|without|cannot|ban|banned|prohibit\w*|free of|isn'?t|doesn'?t|don'?t|won'?t)\b|n[’']t", re.I)


_NOT_DENIALS = re.compile(r"\b(no longer|not only|no later than|not limited to|no less than|not just)\b|\bwhether or not\b", re.I)


class _Neg:
    """Does this text contain an explicit denial? Phrases like "no longer needed" or "not limited to" are not denials."""

    @staticmethod
    def search(text: str):
        return _NEG.search(_NOT_DENIALS.sub(" ", text))


NEG = _Neg()
