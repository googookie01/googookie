"""Builds a chapter-wise question paper using a FREE AI API (Google Gemini)
plus free internet info (Wikipedia) as reference material."""
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

SYSTEM = """You are an experienced Indian school teacher and paper-setter.
Set a fair, accurate question paper ONLY on the given chapter, in the style of the given board
and class level (age-appropriate language; for classes 1-5 use simple, short questions).
Use your knowledge of the board's syllabus/textbook, and the reference notes from the internet if provided.
Write original questions; never copy from websites.\nWrite ALL maths, formulas, equations, powers, roots, fractions and Greek letters in LaTeX and wrap EVERY expression in $...$ (also inside MCQ options, e.g. "$\\frac{\\sqrt{5}}{2}$"). Chemical formulas like H2O may be written as $\\mathrm{H_2O}$. Do not label options with letters; just list the option texts.
Reply with ONLY one JSON object (no markdown fences, no commentary) in this schema:
{
 "title": str, "board": str, "class": int, "subject": str, "chapter": str,
 "time_minutes": int, "total_marks": int,
 "general_instructions": [str],
 "sections": [{"name": str, "instructions": str,
    "questions": [{"no": int, "text": str, "marks": int, "options": [str] }]}],
 "answer_key": [{"no": int, "answer": str}],
 "sources": [str]
}
"options" only for MCQs (otherwise omit or empty). Section marks must add up to total_marks."""


class GenerationError(Exception):
    pass


def _http_json(url, payload=None, timeout=90):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json",
                                                          "User-Agent": "PaperMaker/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def fetch_web_notes(d) -> tuple[str, list]:
    """Free internet info: top Wikipedia extracts for the chapter topic."""
    topic = re.sub(r"(?i)chapter\s*\d*\s*[-–:.]*", "", d["chapter"]).strip() or d["chapter"]
    q = urllib.parse.quote(f"{topic} {d['subject']}")
    try:
        found = _http_json(
            f"https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch={q}"
            "&srlimit=2&format=json", timeout=10)["query"]["search"]
        notes, sources = [], []
        for item in found:
            t = urllib.parse.quote(item["title"])
            page = _http_json(
                "https://en.wikipedia.org/w/api.php?action=query&prop=extracts&explaintext=1"
                f"&exintro=1&titles={t}&format=json", timeout=10)["query"]["pages"]
            for p in page.values():
                text = (p.get("extract") or "")[:1800]
                if text:
                    notes.append(f"[{p['title']}]\n{text}")
                    sources.append(f"Wikipedia: {p['title']}")
        return "\n\n".join(notes), sources
    except Exception:
        return "", []  # internet notes are optional


def _extract_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise GenerationError("The AI did not return a valid paper. Please try again.")
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        raise GenerationError("Could not read the generated paper. Please try again.")


def _call_gemini(prompt: str) -> str:
    """Calls Gemini. If the model is busy (503) or limited (429), retries and tries backup models."""
    if not settings.GEMINI_API_KEY:
        raise GenerationError("Server is missing GEMINI_API_KEY (free key from aistudio.google.com/apikey).")
    body = {
        "systemInstruction": {"parts": [{"text": SYSTEM}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.7, "maxOutputTokens": 8000},
    }
    if settings.GEMINI_USE_GOOGLE_SEARCH:  # needs paid plan on most models
        body["tools"] = [{"google_search": {}}]
    else:
        body["generationConfig"]["responseMimeType"] = "application/json"

    models = [settings.GEMINI_MODEL] + [m for m in settings.GEMINI_FALLBACK_MODELS if m != settings.GEMINI_MODEL]
    deadline = time.monotonic() + 105          # stay below the 120 s server timeout
    busy = False
    last_error = ""
    for model in models:
        url = ("https://generativelanguage.googleapis.com/v1beta/models/"
               f"{model}:generateContent?key={settings.GEMINI_API_KEY}")
        for attempt in range(2):
            left = deadline - time.monotonic()
            if left < 8:
                break
            try:
                out = _http_json(url, body, timeout=min(60, left))
                return "".join(p.get("text", "") for p in out["candidates"][0]["content"]["parts"])
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode(errors="ignore")[:300]
                last_error = f"{exc.code}: {detail}"
                if exc.code in (500, 502, 503, 504, 429):
                    busy = True
                    if attempt == 0:
                        time.sleep(3)          # short pause, then retry the same model once
                        continue
                    break                      # then move on to the next model
                if exc.code == 404:
                    break                      # model name not available: try the next one
                if exc.code in (400, 401, 403):
                    raise GenerationError(f"API key problem or bad request: {detail}")
                break
            except (KeyError, IndexError):
                last_error = "empty answer"
                break
            except Exception as exc:           # timeouts / network
                last_error = str(exc)
                break
    if busy:
        raise GenerationError("The free AI is very busy right now. Please wait about a minute and click "
                              "Generate again.")
    raise GenerationError(f"Could not get a paper from the AI ({last_error}). Check GEMINI_MODEL and your key.")


def generate_paper(d: dict) -> dict:
    notes, sources = fetch_web_notes(d)
    prompt = (
        f"Class: {d['student_class']}\nBoard: {d['board']}\n"
        + (f"Stream: {d['stream']}\n" if d.get("stream") else "")
        + f"Subject: {d['subject']}\n"
        f"Chapter: {d['chapter']}\nTotal marks: {d['total_marks']}\n"
        f"Difficulty: {d['difficulty']}\nLanguage of paper: {d['language']}\n"
        f"Extra notes from user: {d.get('extra') or 'none'}\n"
        "Include a mix of question types suitable for this board and class "
        "(MCQ / very short / short / long, or fill-in-the-blanks and match-the-following for lower classes).\n"
    )
    if d["student_class"] >= 11:
        prompt += ("This is a senior secondary (Class 11/12) paper: follow the board's latest exam pattern, "
                   "include numericals/application, case-based or assertion-reason questions where suitable "
                   "for the subject, and use a proper section-wise structure (A, B, C...).\n")
    if notes:
        prompt += f"\nReference notes from the internet:\n{notes}\n"
    paper = _extract_json(_call_gemini(prompt))
    paper["stream"] = d.get("stream", "")
    paper.setdefault("sections", [])
    paper.setdefault("answer_key", [])
    paper["sources"] = list(paper.get("sources") or []) + sources
    return paper
