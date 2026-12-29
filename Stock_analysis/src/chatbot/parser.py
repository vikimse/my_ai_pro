"""Only a single name or symbol is accepted per portfolio request."""

import re

_REQUEST = re.compile(
    r"(?:(?:can|could|would) you )?(?:please )?"
    r"(add|include|remove|delete) (?:the )?(?:stock )?(.+?)"
    r"(?: (?:from|to|in|into|on) (?:my |the )?(?:portfolio|dashboard|stock list|watchlist))?"
    r"(?: please)?[?.!]?",
    re.IGNORECASE | re.ASCII,
)
_NAME = re.compile(r"[a-z0-9][a-z0-9 .&'()-]{0,119}", re.IGNORECASE | re.ASCII)
_OTHER = re.compile(
    r"\b(?:add|include|then|also|remove|delete|update|refresh|push|commit|run|sell|buy|"
    r"show|analyse|analyze|replace|execute|dashboard|portfolio|watchlist)\b",
    re.IGNORECASE,
)


def parse_request(text):
    if len(text) > 200 or not text.isprintable():
        return None
    text = " ".join(text.split())
    match = _REQUEST.fullmatch(text)
    if match:
        action = "remove" if match[1].lower() in {"remove", "delete"} else "add"
        target = match[2].strip()
    else:
        action, target = "lookup", text
    if not _NAME.fullmatch(target) or _OTHER.search(target) or ".." in target:
        return None
    return action, re.sub(r"\.ns$", "", target, flags=re.IGNORECASE)
