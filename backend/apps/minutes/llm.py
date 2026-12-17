"""
A small instruction-following language model, run locally with CTranslate2 (the engine that
already runs Whisper), that reads the final transcript and lists the action points and
information points of the meeting.

Offline: the model is converted once on a PC with internet access (`python manage.py
download_models --minutes`, run by scripts/offline-bundle.sh) and copied with the other models
into the models volume, under MODELS_ROOT/llm/<name>. Nothing is downloaded at run time.

The prompt asks for one JSON object per point, each naming the transcript line it comes from,
so the speaker and the time it was said are taken from the transcript, not from the model.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_loaded: tuple[str, object, object] | None = None  # (path, generator, tokenizer)

SYSTEM_PROMPT = "\n".join(
    [
        "You write the minutes of office meetings. You read part of a meeting transcript and list its key points.",
        "",
        "Each transcript line looks like: [L12] Person 2 (Rahul): text",
        "\"Person N\" is the speaker's label; a name in brackets is the speaker's real name.",
        "",
        "Two kinds of points:",
        '- "action": a task someone must do after the meeting: a request, an assignment, a promise ("I will '
        'send..."), a follow-up or a deadline.',
        '- "info": an important fact, decision, agreement, status update, figure or announcement that others '
        "should know.",
        "",
        "Rules:",
        "- Go through the transcript from top to bottom and list EVERY action point and EVERY info point. Figures, "
        "amounts, dates, problems, decisions and announcements are info points.",
        "- Skip greetings, small talk, filler, thanks, and talk about the meeting itself.",
        "- Write each point as one short, clear English sentence that makes sense on its own. Use names, not pronouns.",
        "- One point per topic: a request and the reply accepting it are ONE action point. Do not repeat a point.",
        '- "person": for an action, who must do it (the name used in the meeting, or the speaker label if they '
        'offered to do it themselves); for an info point, the speaker who said it. Use "" if unknown.',
        '- "due": for an action, the deadline or date and time exactly as said ("by Friday", "tomorrow 5 pm", '
        '"Wednesday at 11 am", "20th December"), or "" if none was given.',
        '- "line": the number of the transcript line the point comes from.',
        "- Only list what is really in the transcript. Never invent tasks, names or dates.",
        "",
        "Answer with only a JSON array, one compact object per line, nothing else. For example:",
        '[{"line": 3, "category": "action", "point": "Rahul will send the revised budget to finance.", '
        '"person": "Rahul", "due": "by Friday"},',
        '{"line": 5, "category": "info", "point": "The server migration was completed last week.", '
        '"person": "Person 1", "due": ""}]',
        "If there is nothing worth noting, answer [].",
    ]
)


class MinutesModelMissing(RuntimeError):
    """The configured language model is not installed in the models volume."""


@dataclass
class RawPoint:
    line: int | None
    category: str
    point: str
    person: str
    due: str


def models_dir() -> Path:
    return Path(settings.MODELS_ROOT) / "llm"


def model_path(name: str | None = None) -> Path:
    """Folder of the converted model: a path as given, else MODELS_ROOT/llm/<last part of the name>."""
    name = name or settings.MINUTES_MODEL
    if Path(name).is_absolute():
        return Path(name)
    return models_dir() / name.rstrip("/").split("/")[-1]


def is_installed(name: str | None = None) -> bool:
    path = model_path(name)
    return (path / "model.bin").is_file() and (path / "tokenizer.json").is_file()


def missing_message(name: str | None = None) -> str:
    name = name or settings.MINUTES_MODEL
    return (
        f"The minutes model '{name}' is not installed on this server (expected in {model_path(name)}). "
        "Build an offline bundle with scripts/offline-bundle.sh on a PC with internet access and install it, "
        "or run `python manage.py download_models --minutes` once where the internet is available."
    )


def device() -> str:
    return settings.MINUTES_DEVICE


def _load():
    global _loaded
    path = model_path()
    with _lock:
        if _loaded and _loaded[0] == str(path):
            return _loaded[1], _loaded[2]
        if not is_installed():
            raise MinutesModelMissing(missing_message())
        import ctranslate2
        from tokenizers import Tokenizer

        from apps.transcription.engine import default_compute_type

        dev = device()
        compute = settings.MINUTES_COMPUTE_TYPE or default_compute_type(dev)
        logger.info("Loading minutes model %s on %s (%s)", path, dev, compute)
        generator = ctranslate2.Generator(
            str(path), device=dev, compute_type=compute, intra_threads=settings.WHISPER_CPU_THREADS
        )
        tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
        _loaded = (str(path), generator, tokenizer)
        return generator, tokenizer


def unload() -> None:
    global _loaded
    with _lock:
        _loaded = None


def chat_prompt(system: str, user: str) -> str:
    """ChatML, the chat format of the Qwen instruct models."""
    return f"<|im_start|>system\n{system}<|im_end|>\n<|im_start|>user\n{user}<|im_end|>\n<|im_start|>assistant\n"


ANSWER_START = '[{"line": '  # starting the answer for the model keeps it to compact JSON (fewer tokens, faster)


def count_tokens(text: str) -> int:
    _, tokenizer = _load()
    return len(tokenizer.encode(text, add_special_tokens=False).ids)


def generate(prompt: str, max_new_tokens: int) -> str:
    generator, tokenizer = _load()
    tokens = tokenizer.encode(prompt, add_special_tokens=False).tokens
    result = generator.generate_batch(
        [tokens],
        max_length=max_new_tokens,
        sampling_topk=1,  # greedy: the same transcript gives the same minutes
        repetition_penalty=1.05,
        end_token=["<|im_end|>", "<|endoftext|>"],
        include_prompt_in_result=False,
    )[0]
    return tokenizer.decode(result.sequences_ids[0], skip_special_tokens=True)


def extract(numbered_lines: str) -> list[RawPoint]:
    """The points the model finds in one part of the transcript."""
    prompt = chat_prompt(SYSTEM_PROMPT, f"Transcript:\n{numbered_lines}\n\nList the action points and info points.")
    answer = ANSWER_START + generate(prompt + ANSWER_START, settings.MINUTES_MAX_NEW_TOKENS)
    logger.debug("Minutes model answer: %s", answer)
    return parse_answer(answer)


def parse_answer(answer: str) -> list[RawPoint]:
    """Every well-formed point in the model's answer, even if the JSON around them is broken or cut off."""
    text = re.sub(r"^```(?:json)?|```$", "", answer.strip(), flags=re.MULTILINE)
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    objects: list[dict] = []
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            data = data.get("points") or data.get("items") or [data]
        if isinstance(data, list):
            objects = [o for o in data if isinstance(o, dict)]
    except json.JSONDecodeError:
        decoder = json.JSONDecoder()
        index = 0
        while (start := text.find("{", index)) != -1:
            try:
                obj, end = decoder.raw_decode(text, start)
            except json.JSONDecodeError:
                index = start + 1
                continue
            if isinstance(obj, dict):
                objects.append(obj)
            index = end
    points = []
    for obj in objects:
        content = str(obj.get("point") or obj.get("content") or obj.get("text") or "").strip()
        if not content:
            continue
        category = str(obj.get("category") or obj.get("type") or "").lower()
        category = "action" if "action" in category or "task" in category else "info"
        try:
            line = int(str(obj.get("line")).lstrip("L"))
        except (TypeError, ValueError):
            line = None
        person = obj.get("person") or obj.get("owner") or ""
        due = obj.get("due") or obj.get("deadline") or ""
        points.append(
            RawPoint(
                line=line,
                category=category,
                point=content,
                person=str(person).strip() if person not in (None, "null", "none", "None") else "",
                due=str(due).strip() if due not in (None, "null", "none", "None") else "",
            )
        )
    return points
