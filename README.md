# Chapter Question Paper Maker (Django) – FREE version, Class 1–12 (incl. PCM/PCB/PCMB/Commerce/Arts)

Uses Google Gemini's free API + Wikipedia notes. No credit card needed.

## Get a free key
1. Go to https://aistudio.google.com/apikey and sign in with a Google account.
2. Click "Create API key" and copy it.

## Run
    pip install -r requirements.txt
    set GEMINI_API_KEY=your-key        (Mac/Linux: export GEMINI_API_KEY=your-key)
    python manage.py runserver
Open http://127.0.0.1:8000

## Settings (environment variables)
- GEMINI_API_KEY (required)
- GEMINI_MODEL   default gemini-3.8-flash. If you see "model not found", pick a free model from aistudio.google.com
- GEMINI_USE_GOOGLE_SEARCH  "auto" (default: tries live Google Search, falls back if the free key is refused), "1" force, "0" off
- GEMINI_API_KEYS  optional, several keys separated by commas (used when one hits its limit)
- GEMINI_FALLBACK_MODELS  backup models; the site also finds other Flash models by itself
- RATE_LIMIT_PER_HOUR default 10 per IP
- DJANGO_SECRET_KEY, DJANGO_DEBUG=0, DJANGO_ALLOWED_HOSTS for production

## Put it online for everyone (free, Render.com)
1. Upload this folder to a GitHub repository.
2. On render.com: New > Web Service > connect the repo.
3. Build command:  pip install -r requirements.txt
   Start command:  gunicorn config.wsgi --workers 2 --threads 4 --timeout 120
4. Environment variables: GEMINI_API_KEY, DJANGO_DEBUG=0, DJANGO_SECRET_KEY (any long random text).
5. Deploy. Render gives you a public https link.

- GEMINI_THINKING_LEVEL default "low" (faster answers on Gemini 3 models; set empty to turn off)
