FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN adduser --disabled-password --gecos "" app

COPY pyproject.toml ./
COPY src/ ./src/
RUN pip install --no-cache-dir .

COPY --chown=app:app . .

USER app

# Render injects a PORT environment variable and routes public traffic to the
# port the process binds. If the app ignores PORT, Render assumes 10000, which
# is a different port from the one we bind - the deploy would then fail to
# route. So the start command reads PORT and falls back to 8000 for local and
# Docker Compose use.
#
# The container must listen on 0.0.0.0 (not 127.0.0.1) for Render to reach it.
#
# ONE worker, always. Multiple workers would split the per-session state across
# separate process memories, and every night taking more than one request would
# diverge from the expected answers.
ENV PORT=8000
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:'+__import__('os').environ.get('PORT','8000')+'/health',timeout=4).status==200 else 1)"

CMD ["sh", "-c", "exec uvicorn nightwatch.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
