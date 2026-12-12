from django.conf import settings
from django.core.cache import cache
from django.shortcuts import render

from .forms import BOARDS, PaperForm
from .services import GenerationError, generate_paper


def _client_ip(request):
    fwd = request.META.get("HTTP_X_FORWARDED_FOR")
    return fwd.split(",")[0].strip() if fwd else request.META.get("REMOTE_ADDR", "unknown")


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
                try:
                    ctx["paper"] = generate_paper(form.cleaned_data)
                except GenerationError as exc:
                    ctx["error"] = str(exc)
    else:
        ctx["form"] = PaperForm()
    return render(request, "papers/home.html", ctx)
