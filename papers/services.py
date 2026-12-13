"""Builds a chapter-wise question paper using a FREE AI API (Google Gemini)
plus free internet info (Wikipedia) as reference material."""
import json
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.core.cache import cache

SYSTEM = """You are an experienced Indian school teacher and paper-setter.
Set a fair, accurate question paper ONLY on the given chapter, in the style of the given board
and class level (age-appropriate language; for classes 1-5 use simple, short questions).
Use your knowledge of the board's syllabus/textbook, and the reference notes from the internet if provided.
Write original questions; never copy from websites.
Write ALL maths, formulas, equations, powers, roots, fractions and Greek letters in LaTeX and wrap EVERY expression in $...$ (also inside MCQ options). Chemical formulas may be written as $\\mathrm{H_2O}$. IMPORTANT: your whole reply is JSON, so every LaTeX backslash must be DOUBLED inside the JSON strings, e.g. "$\\\\frac{\\\\sqrt{5}}{2}$" and "$\\\\omega$". Do not label options with letters; just list the option texts.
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


_LATEX_EXACT = ("frac|theta|tan|tau|times|therefore|to|tilde|top|tfrac|beta|bar|begin|binom|because|bot|"
                "forall|flat|fbox|frown|nu|neq|ne|neg|nabla|notin|not|ni|rho|rangle|rbrace|rceil|rfloor|rm|real|"
                "upsilon|underline|uparrow|uplus|bullet")
_LATEX_PREFIX = "text|right|big|triangle"
_RE_LATEX_ESC = re.compile(r"(?<!\\)\\(?=(?:(?:" + _LATEX_EXACT + r")(?![a-zA-Z])|(?:" + _LATEX_PREFIX + r")))")
_RE_BAD_ESC = re.compile(r'(?<!\\)\\(?![\\"/bfnrtu])')


def _extract_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise GenerationError("The AI did not return a valid paper. Please try again.")
    raw = text[start:end + 1]
    # LaTeX such as \\frac or \\sqrt inside JSON strings: make the backslashes valid JSON escapes
    fixed = _RE_BAD_ESC.sub(r"\\\\", _RE_LATEX_ESC.sub(r"\\\\", raw))
    for candidate in (fixed, raw):
        try:
            return json.loads(candidate, strict=False)
        except json.JSONDecodeError:
            continue
    raise GenerationError("Could not read the generated paper. Please try again.")


def _discover_models(key: str) -> list:
    """Asks Google which Flash models this key can use right now (so old model names never break the site)."""
    cached = cache.get("gemini_models")
    if cached is not None:
        return cached
    found = []
    try:
        out = _http_json("https://generativelanguage.googleapis.com/v1beta/models"
                         f"?pageSize=200&key={key}", timeout=15)
        for m in out.get("models", []):
            name = m.get("name", "").replace("models/", "")
            if ("generateContent" in m.get("supportedGenerationMethods", []) and "flash" in name
                    and not any(x in name for x in ("image", "tts", "audio", "live", "embed", "robotics", "computer"))):
                found.append(name)
    except Exception:
        pass
    # stable names before previews, 'lite' last, newest version first
    found.sort(key=lambda n: ("preview" in n or "exp" in n, "lite" in n, [-ord(c) for c in n]))
    cache.set("gemini_models", found, 6 * 3600)
    return found


def _call_gemini(prompt: str, budget: float = 170):
    """Returns (text, web_sources).
    - Tries Google Search grounding (live internet) first when allowed; if the free key is refused it
      switches to normal mode for an hour.
    - Retries when busy (503), tries backup models and backup keys, and finally asks Google for every
      Flash model the key can use right now."""
    keys = settings.GEMINI_API_KEYS
    if not keys:
        raise GenerationError("Server is missing GEMINI_API_KEY (free key from aistudio.google.com/apikey).")

    def make_body(search: bool, model: str = "") -> dict:
        body = {
            "systemInstruction": {"parts": [{"text": SYSTEM}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.7, "maxOutputTokens": 16000},
        }
        if (settings.GEMINI_THINKING_LEVEL and "gemini-3" in model and not state.get("no_thinking")):
            body["generationConfig"]["thinkingConfig"] = {"thinkingLevel": settings.GEMINI_THINKING_LEVEL}
        if search:
            body["tools"] = [{"google_search": {}}]
        else:
            body["generationConfig"]["responseMimeType"] = "application/json"
        return body

    mode = str(settings.GEMINI_USE_GOOGLE_SEARCH).lower()
    deadline = time.monotonic() + budget       # stay below the 120 s server timeout
    seen = {}                                  # status code -> count, for a clear final message
    state = {"last_error": "", "tried": set(), "first": True,
             "search": mode == "1" or (mode == "auto" and not cache.get("gemini_no_search"))}

    def try_pairs(pairs):
        for model, key in pairs:
            if (model, key) in state["tried"]:
                continue
            state["tried"].add((model, key))
            tries = 0
            while tries < (2 if state["first"] else 1):
                tries += 1
                left = deadline - time.monotonic()
                if left < 8:
                    return None
                url = ("https://generativelanguage.googleapis.com/v1beta/models/"
                       f"{model}:generateContent?key={key}")
                try:
                    out = _http_json(url, make_body(state["search"], model), timeout=min(25 if state["search"] else 90, left))
                    cand = out["candidates"][0]
                    text = "".join(p.get("text", "") for p in cand["content"]["parts"])
                    web = []
                    for ch in cand.get("groundingMetadata", {}).get("groundingChunks", []):
                        w = ch.get("web") or {}
                        if w.get("title"):
                            web.append(w["title"])
                    return text, web
                except urllib.error.HTTPError as exc:
                    detail = exc.read().decode(errors="ignore")[:300]
                    state["last_error"] = f"{exc.code} on {model}: {detail}"
                    if exc.code == 400 and "thinking" in detail.lower() and not state.get("no_thinking"):
                        state["no_thinking"] = True
                        tries -= 1
                        continue
                    if state["search"] and mode == "auto" and exc.code in (400, 403, 429):
                        # live search is not allowed on this free key: turn it off and retry this model
                        state["search"] = False
                        cache.set("gemini_no_search", True, 3600)
                        tries -= 1
                        continue
                    seen[exc.code] = seen.get(exc.code, 0) + 1
                    if exc.code in (400, 401, 403) and "quota" not in detail.lower():
                        if len(keys) == 1:
                            raise GenerationError(f"API key problem or bad request: {detail}")
                        break
                    if exc.code in (500, 502, 503, 504) and tries == 1 and state["first"]:
                        time.sleep(3)
                        continue
                    break
                except (KeyError, IndexError):
                    state["last_error"] = "empty answer"
                    break
                except Exception as exc:       # timeouts / network
                    state["last_error"] = str(exc)
                    slow = isinstance(exc, (TimeoutError, socket.timeout)) or "timed out" in str(exc).lower()
                    if state["search"] and mode == "auto":
                        # live search is slow or blocked: switch it off for a while and retry this model
                        state["search"] = False
                        cache.set("gemini_no_search", True, 1800)
                        tries -= 1
                        continue
                    if slow:
                        seen["timeout"] = seen.get("timeout", 0) + 1
                    break
            state["first"] = False
        return None

    models = [settings.GEMINI_MODEL] + [m for m in settings.GEMINI_FALLBACK_MODELS if m != settings.GEMINI_MODEL]
    result = try_pairs([(m, k) for m in models for k in keys])
    if result is None and time.monotonic() < deadline - 10:
        # use every other Flash model this key can currently use (each has its own free limit)
        result = try_pairs([(m, k) for m in _discover_models(keys[0])[:6] for k in keys])
    if result is not None:
        return result
    if seen.get("timeout") and not (seen.get(429) or seen.get(503)):
        raise GenerationError("The AI took too long to answer. Please click Generate again (the second try is "
                              "often faster). A smaller 'Total marks' value also makes it faster.")
    if seen.get(429) and not seen.get(503):
        raise GenerationError("The free usage limit of the AI key is finished for now (too many papers in a short "
                              "time). Please try again after a few minutes, or later today.")
    if seen.get(503) or seen.get(429) or seen.get(500):
        raise GenerationError("Google's free AI is very busy right now. Please wait a minute and click Generate again.")
    raise GenerationError(f"Could not get a paper from the AI ({state['last_error']}). Check GEMINI_MODEL and your key.")


def _clean(text) -> str:
    """Plain, tidy text: real line breaks, no markdown stars."""
    if isinstance(text, (list, tuple)):
        text = "\n".join(str(x) for x in text)
    text = re.sub(r"\\n(?![a-z])", "\n", str(text))        # a literal backslash-n -> real line break
    return re.sub(r"\*\*|__", "", text).strip()


def _tidy_paper(paper: dict) -> None:
    """Makes the answer key and the questions clean and consistent."""
    out = []
    for i, a in enumerate(paper.get("answer_key") or [], 1):
        no, ans = (a.get("no", i), a.get("answer", "")) if isinstance(a, dict) else (i, a)
        out.append({"no": no, "answer": _clean(ans)})
    paper["answer_key"] = out
    for sec in paper.get("sections") or []:
        for q in sec.get("questions") or []:
            q["text"] = _clean(q.get("text", ""))
            q["options"] = [_clean(o) for o in (q.get("options") or [])]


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
    t0 = time.monotonic()
    text, web_sources = _call_gemini(prompt)
    try:
        paper = _extract_json(text)
    except GenerationError:
        left = 175 - (time.monotonic() - t0)
        if left < 40:
            raise
        # one more try (the AI sometimes cuts the answer short or breaks the format)
        text, web_sources = _call_gemini(prompt + "\nKeep the paper compact and make sure the JSON is complete.", left)
        paper = _extract_json(text)
    paper["stream"] = d.get("stream", "")
    paper.setdefault("sections", [])
    _tidy_paper(paper)
    paper["sources"] = list(dict.fromkeys(list(paper.get("sources") or []) + web_sources + sources))
    return paper
