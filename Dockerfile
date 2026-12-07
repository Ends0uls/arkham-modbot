FROM python:3.13-alpine AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_ROOT_USER_ACTION=ignore
WORKDIR /app
COPY requirements.txt .
RUN pip install --only-binary :all: -r requirements.txt
COPY modbot/ modbot/

FROM base AS test
COPY requirements-dev.txt .
RUN pip install --only-binary :all: -r requirements-dev.txt
COPY tests/ tests/
COPY examples/ examples/
CMD ["python", "-m", "pytest", "-v", "-p", "no:cacheprovider"]

FROM base
# the volume inherits ownership from here
RUN adduser -D -H -u 10001 modbot && mkdir /cache && chown modbot:modbot /cache
USER modbot
HEALTHCHECK --interval=60s --timeout=5s --start-period=60s --retries=2 \
    CMD find /tmp/heartbeat -mmin -3 2>/dev/null | grep -q .
CMD ["python", "-m", "modbot"]
