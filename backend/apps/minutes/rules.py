"""
Keyword rules that find action and information points without an AI model.

Used only when the minutes model is not installed (or MINUTES_AI_ENABLED is off), so the
Generate MoM button still gives a useful first draft that people can edit. The AI model is
far better at wording points and telling who is responsible.
"""

from __future__ import annotations

import re

from .llm import RawPoint

_ACTION = re.compile(
    r"\b("
    r"i will|i'll|we will|we'll|you will|he will|she will|they will|will you|"
    r"i shall|we shall|i am going to|i'm going to|we are going to|we're going to|"
    r"need to|needs to|have to|has to|must|should|"
    r"please|can you|could you|would you|kindly|make sure|ensure|"
    r"action item|follow up|follow-up|take care of|responsible for|assign|"
    r"deadline|by (?:today|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday|end of|next|eod)"
    r")\b",
    re.IGNORECASE,
)
_INFO = re.compile(
    r"\b("
    r"decided|decision|agreed|approved|finali[sz]ed|confirmed|announce|announced|"
    r"completed|complete|done|finished|launched|released|delivered|"
    r"update|status|report|budget|target|revenue|cost|sales|deadline|"
    r"increase|decrease|percent|lakh|crore|million|"
    r"will join|has joined|new|policy|important"
    r")\b|\d",
    re.IGNORECASE,
)
_SMALL_TALK = re.compile(
    r"^(good (morning|afternoon|evening)|hello|hi|thank|thanks|okay|ok|yes|no|sure|right|great|"
    r"can you hear|am i audible|let's start|let us start|bye)\b",
    re.IGNORECASE,
)
_DUE = re.compile(
    r"\b(?:by|before|on|till|until|tomorrow|today|next|end of|within|in \d+|eod)\b[^.,;!?]*",
    re.IGNORECASE,
)
_NAME_REQUEST = re.compile(r"^\s*([A-Z][a-z]+)\s*,\s*(?:please|can you|could you|will you|kindly)\b")


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?।])\s+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def extract(units: list[tuple[int, str, str]]) -> list[RawPoint]:
    """Points from (line number, speaker, text) units, at most one per sentence."""
    points: list[RawPoint] = []
    for line, speaker, text in units:
        for sentence in _sentences(text):
            words = sentence.split()
            if len(words) < 5 or _SMALL_TALK.match(sentence) and len(words) < 8:
                continue
            if sentence.endswith("?") and not re.search(r"\b(can|could|will|would) you\b", sentence, re.I):
                continue
            if _ACTION.search(sentence):
                category = "action"
            elif _INFO.search(sentence) and len(words) >= 6:
                category = "info"
            else:
                continue
            person = speaker
            named = _NAME_REQUEST.match(sentence)
            if category == "action" and named:
                person = named.group(1)
            due = ""
            if category == "action" and (m := _DUE.search(sentence)):
                due = m.group(0).strip()
            points.append(RawPoint(line=line, category=category, point=sentence, person=person, due=due))
    return points
