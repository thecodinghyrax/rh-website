"""Suggest topic tags (and missing leaders) for devotionals from their text.

Keyword rules, not magic: every suggestion lists the words that triggered it,
and suggestions are meant to be reviewed by a person before they're applied.
The same rules can pre-fill tags when an admin adds a new devotional.
"""

import re
from collections import Counter
from difflib import get_close_matches

# Tag name -> regular expressions (matched case-insensitively on word boundaries).
TOPICS = {
    "Prayer": [r"pray\w*"],
    "Faith": [r"faith\w*", r"believ\w*"],
    "Trust": [r"trust\w*"],
    "Grace": [r"grace"],
    "Forgiveness": [r"forgiv\w*"],
    "Mercy & Compassion": [r"merc(?:y|iful)", r"compassion\w*", r"kindness"],
    "Love": [r"love[sd]?", r"loving"],
    "Hope": [r"hope[sd]?", r"hopeful\w*", r"hoping"],
    "Fear & Anxiety": [r"fear\w*", r"afraid", r"anxi\w*", r"worr(?:y|ied|ies|ying)"],
    "Struggles & Trials": [r"struggl\w*", r"trials?", r"hardships?", r"suffer\w*", r"adversity", r"storms?"],
    "Grief & Loss": [r"grie(?:f|ve|ving)", r"mourn\w*", r"loss", r"loved ones?"],
    "Peace": [r"peace\w*"],
    "Joy": [r"joy\w*", r"rejoic\w*"],
    "Gratitude": [r"thankful\w*", r"thanksgiving", r"gratitude", r"grateful"],
    "Christmas": [r"christmas", r"advent", r"nativity", r"manger", r"bethlehem"],
    "Easter": [r"easter", r"resurrect\w*", r"good friday", r"palm sunday", r"empty tomb"],
    "Salvation": [r"salvation", r"savior", r"saviour", r"gospel", r"born again"],
    "Holy Spirit": [r"holy spirit", r"spirit of god", r"pentecost"],
    "Worship & Praise": [r"worship\w*", r"prais(?:e|es|ed|ing)"],
    "Obedience": [r"obe(?:y|ys|yed|ying|dien\w*)"],
    "Humility": [r"humbl\w*", r"humility", r"pride", r"prideful"],
    "Serving Others": [r"serv(?:e|es|ed|ing|ant|ants)"],
    "Generosity": [r"tith\w*", r"generos\w*", r"generous\w*"],
    "Temptation & Sin": [r"tempt\w*", r"sin", r"sins", r"sinful", r"sinners?"],
    "Patience": [r"patien\w*", r"waiting"],
    "Wisdom": [r"wisdom", r"wise", r"wisely", r"proverbs"],
    "The Bible": [r"bible", r"scriptures?", r"word of god", r"god's word"],
    "Fellowship": [r"fellowship", r"church", r"community", r"one another"],
    "Identity in Christ": [r"identity"],
    "Purpose & Calling": [r"purpose\w*", r"calling", r"god's plan"],
    "Spiritual Growth": [r"grow(?:s|th|ing)?", r"matur\w*", r"disciple\w*"],
    "Family": [r"famil(?:y|ies)", r"marriage", r"parents?", r"children"],
    "New Year": [r"new year\w*", r"resolutions?"],
}

# Phrases removed before matching, so the guild's name doesn't count as "Hope".
IGNORED_PHRASES = [r"renewed hope"]

_TOPIC_RES = {
    tag: re.compile(r"\b(?:" + "|".join(patterns) + r")\b", re.IGNORECASE)
    for tag, patterns in TOPICS.items()
}
_IGNORED_RE = re.compile("|".join(IGNORED_PHRASES), re.IGNORECASE)


def suggest_tags(text):
    """Return [(tag name, [matched words...]), ...] in TOPICS order."""
    text = _IGNORED_RE.sub(" ", text or "")
    suggestions = []
    for tag, pattern in _TOPIC_RES.items():
        words = sorted({m.group(0).lower() for m in pattern.finditer(text)})
        if words:
            suggestions.append((tag, words))
    return suggestions


# Capitalized words that look like a leader in "X's message" but aren't.
NOT_LEADERS = {
    "God", "Jesus", "Christ", "Lord", "Satan", "Paul", "Peter", "Moses", "Abraham", "Noah",
    "Elijah", "Job", "Jonah", "Daniel", "Joseph", "Mary", "Solomon", "Isaiah", "Matthew",
    "Luke", "Ruth", "Esther", "Joshua", "Samuel", "Saul", "Adam", "Eve", "Cain", "Abel",
    "Gideon", "Nehemiah", "Timothy", "Thomas", "Judas", "Lazarus", "Martha", "Pharaoh",
    "Tonight", "Tonights", "This", "That", "The", "Our", "His", "Her", "Their", "Today", "Everyone",
    "Christmas", "Easter", "Monday", "Sunday", "Bible", "Psalm", "Psalms", "Proverbs", "Holy",
    "He", "She", "It", "We", "They", "You", "Who", "Here", "There", "Pastor", "Brother", "Sister",
}

# Ordinary words that start sentences: "For Kevin's devotional", "In Drew's message".
_COMMON_WORDS = set("""
for in if and but so when as at on with after before during then now this that these those
what why how where while since because although though once join listen here there our my
his her their its your tonight tonights today last next week this
""".split())


def _is_name(word):
    return word not in NOT_LEADERS and word.lower() not in _COMMON_WORDS

_NAME = r"([A-Z][a-z]+)(?:\s+([A-Z][a-z]+))?"
_LEADER_RES = [
    re.compile(r"\b" + _NAME + r"(?:'s|’s|s')\s+(?:devotional|message|devo|lesson|talk)\b"),
    re.compile(
        r"\b" + _NAME + r"\s+(?:shares|shared|talks|talked|asks|asked|reminds|reminded|speaks|spoke|"
        r"leads|led|discusses|discussed|explores|explored|challenges|challenged|brings|brought|returns)\b"
    ),
]


def _leader_name(first, second, known):
    """Pick the name from one or two capitalized words before "'s message" etc.

    'David Bowyer' -> 'David'; 'For Kevin' -> 'Kevin'; 'Pastor Tony' -> 'Tony'.
    """
    if not second:
        return first if _is_name(first) else None
    for word in (first, second):
        if word in known:
            return word
    if _is_name(first):
        return first
    return second if _is_name(second) else None


def suggest_leader(text, known_leaders=()):
    """Guess who led a devotional from phrases like "For Tony's devotional tonight".

    Returns (name, note) or (None, None). A guess close to a known leader's
    name is snapped to it ("Rodeny" -> "Rodney") and the note says so.
    """
    known = set(known_leaders)
    found = Counter()
    for pattern in _LEADER_RES:
        for first, second in pattern.findall(text or ""):
            name = _leader_name(first, second, known)
            if name:
                found[name] += 1
    if not found:
        return None, None
    (best, count), *rest = found.most_common()
    # Two different names mentioned equally often: too ambiguous to guess.
    if rest and rest[0][1] == count:
        return None, None
    if known and best not in known:
        close = get_close_matches(best, known, n=1, cutoff=0.7)
        if close:
            return close[0], f"text says {best!r}"
    return best, None
