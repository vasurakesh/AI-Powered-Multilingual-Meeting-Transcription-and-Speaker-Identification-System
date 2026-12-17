"""Plain-text formats: TXT (readable transcript), SRT (subtitles) and JSON (structured data)."""

import json
import textwrap

from .document import Line, TranscriptDocument, format_elapsed

FOOTER = "Speakers are distinguished by voice only; names are labels given by meeting users, not verified identities."


def header_lines(doc: TranscriptDocument) -> list[str]:
    label = "DICTATION" if doc.is_dictation else "MEETING TITLE"
    lines = [f"{label}: {doc.title}", f"DATE: {doc.date_text}"]
    if doc.time_text:
        lines.append(f"TIME: {doc.time_text}")
    lines.append(f"DURATION: {doc.duration_text}")
    if doc.speakers and not doc.is_dictation:
        lines.append("SPEAKERS: " + ", ".join(s.heading for s in doc.speakers))
    if doc.languages:
        lines.append("LANGUAGES: " + ", ".join(doc.languages))
    lines.append(f"TRANSCRIPT: {doc.stage_text}")
    return lines


def render_txt(doc: TranscriptDocument) -> bytes:
    out = header_lines(doc)
    if doc.description:
        out += ["", doc.description]
    out.append("")
    if doc.is_dictation:
        for para in doc.paragraphs():
            out.append("")
            if doc.bilingual and any(line.show_original for line in para):
                out.append(doc.join(line.original_text for line in para))
                out.append(f"(English) {doc.join(line.english for line in para)}")
            else:
                out.append(doc.join(line.english for line in para))
        out.append("")
        return "\r\n".join(out).encode("utf-8-sig")
    for turn in doc.turns:
        out.append("")
        out.append(turn.speaker.heading)
        for line in turn.lines:
            out.append(f"[{doc.stamp(line)}]")
            if doc.bilingual and line.show_original:
                out.append(line.original_text)
                out.append(f"(English) {line.english}")
            else:
                out.append(line.english)
    out += ["", "", FOOTER, ""]
    return "\r\n".join(out).encode("utf-8-sig")  # BOM + CRLF: opens correctly in Windows Notepad


def _srt_time(seconds: float) -> str:
    ms = max(0, round(seconds * 1000))
    return f"{ms // 3600000:02d}:{ms % 3600000 // 60000:02d}:{ms % 60000 // 1000:02d},{ms % 1000:03d}"


def _wrap(text: str, width: int = 42) -> list[str]:
    return textwrap.wrap(text, width=width) or [text]


SRT_MAX_LINES = 2


def render_srt(doc: TranscriptDocument) -> bytes:
    """Cues timed against the downloadable recording, with the speaker's name.

    English-only cues hold at most two lines: a long utterance becomes several cues that
    share its time in proportion to their length. Bilingual cues keep the original and its
    English together, so a viewer always sees both.
    """
    cues: list[tuple[float, float, list[str]]] = []
    for turn in doc.turns:
        for line in turn.lines:
            start = line.audio_start
            end = max(line.audio_end, start + 0.5)
            english = _wrap(f"{turn.speaker.display_name}: {line.english}")
            if doc.bilingual and line.show_original:
                cues.append((start, end, _wrap(line.original_text) + english))
                continue
            chunks = [english[i : i + SRT_MAX_LINES] for i in range(0, len(english), SRT_MAX_LINES)]
            total = sum(len(" ".join(c)) for c in chunks) or 1
            t = start
            for chunk in chunks:
                share = (end - start) * len(" ".join(chunk)) / total
                cues.append((t, t + share, chunk))
                t += share
    out = []
    for n, (start, end, text) in enumerate(cues, start=1):
        out += [str(n), f"{_srt_time(start)} --> {_srt_time(end)}", *text, ""]
    return "\n".join(out).encode("utf-8")


def _line_json(doc: TranscriptDocument, line: Line, speaker) -> dict:
    return {
        "id": line.id,
        "speaker_id": speaker.id,
        "speaker": speaker.display_name,
        "start": round(line.start, 3),
        "end": round(line.end, 3),
        "audio_start": line.audio_start,
        "audio_end": line.audio_end,
        "timestamp": format_elapsed(line.start),
        "clock_time": line.clock.astimezone(doc.tz).isoformat() if line.clock else None,
        "language": line.language,
        "is_mixed_language": line.mixed,
        "original_text": line.original_text,
        "english_text": line.english,
        "is_final": line.is_final,
        "is_manually_edited": line.is_manually_edited,
    }


def render_json(doc: TranscriptDocument) -> bytes:
    data = {
        "format": "meetscribe-transcript",
        "version": 1,
        "generated_at": doc.generated_at.isoformat(),
        "meeting": {
            "meeting_id": str(doc.meeting.meeting_id),
            "title": doc.title,
            "description": doc.description,
            "meeting_date": doc.meeting_date.isoformat(),
            "start_time": doc.started.isoformat() if doc.started else None,
            "end_time": doc.ended.isoformat() if doc.ended else None,
            "duration_seconds": round(doc.duration, 3),
            "time_zone": str(doc.tz),
            "languages": doc.languages,
            "transcript_stage": "final" if doc.is_final else "draft",
        },
        "speakers": [
            {
                "id": s.id,
                "code": s.code,
                "label": s.label,
                "name": s.name,
                "speaking_seconds": round(s.seconds, 2),
                "share_of_speech": round(s.share, 4),
                "turns": s.turns,
                "segments": s.segments,
            }
            for s in doc.speakers
        ],
        "turns": [
            {
                "speaker_id": t.speaker.id,
                "speaker": t.speaker.display_name,
                "start": round(t.lines[0].start, 3),
                "end": round(t.lines[-1].end, 3),
                "segment_ids": [line.id for line in t.lines],
            }
            for t in doc.turns
        ],
        "segments": [_line_json(doc, line, t.speaker) for t in doc.turns for line in t.lines],
        "notes": FOOTER,
    }
    return json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
