import re
import threading
import uuid

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import render
from django.template.loader import render_to_string

from .forms import BOARDS, PaperForm
from .services import GenerationError, generate_paper


def _client_ip(request):
    fwd = request.META.get("HTTP_X_FORWARDED_FOR")
    return fwd.split(",")[0].strip() if fwd else request.META.get("REMOTE_ADDR", "unknown")


def _run_job(job_id, data):
    """Runs in the background so the browser never waits on one long request."""
    key = f"job:{job_id}"
    try:
        paper = generate_paper(data)
        html = render_to_string("papers/_paper.html", {"paper": paper})
        cache.set(key, {"status": "done", "html": html}, 1800)
    except GenerationError as exc:
        cache.set(key, {"status": "error", "error": str(exc)}, 1800)
    except Exception:
        cache.set(key, {"status": "error", "error": "Something went wrong. Please try again."}, 1800)


def home(request):
    ctx = {"boards": BOARDS}
    if request.method == "POST":
        form = PaperForm(request.POST)
        ctx["form"] = form
        if form.is_valid():
            key = f"rl:{_client_ip(request)}"
            used = cache.get(key, 0)
            if used >= settings.RATE_LIMIT_PER_HOUR:
                ctx["error"] = "Hourly limit reached. Please try again later."
            else:
                cache.set(key, used + 1, 3600)
                job_id = uuid.uuid4().hex
                cache.set(f"job:{job_id}", {"status": "running"}, 1800)
                threading.Thread(target=_run_job, args=(job_id, form.cleaned_data), daemon=True).start()
                ctx["job_id"] = job_id
    else:
        ctx["form"] = PaperForm()
    return render(request, "papers/home.html", ctx)


def job_status(request, job_id):
    if not re.fullmatch(r"[0-9a-f]{32}", job_id):
        return JsonResponse({"status": "error", "error": "Invalid request."}, status=404)
    data = cache.get(f"job:{job_id}") or {"status": "error", "error": "This request expired. Please generate again."}
    resp = JsonResponse(data)
    resp["Cache-Control"] = "no-store"
    return resp
