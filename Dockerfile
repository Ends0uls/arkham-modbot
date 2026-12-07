FROM python:3.13-alpine AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_ROOT_USER_ACTION=ignore
WORKDIR /app
COPY requirements.txt .
# Wheels only: no compiler in the image and no setup scripts run at build time.
RUN pip install --only-binary :all: -r requirements.txt
COPY modbot/ modbot/

# Only built on request: docker build --target test .
FROM base AS test
COPY requirements-dev.txt .
RUN pip install --only-binary :all: -r requirements-dev.txt
COPY tests/ tests/
COPY examples/ examples/
CMD ["python", "-m", "pytest", "-v", "-p", "no:cacheprovider"]

FROM base
# A new named volume takes over the ownership of /cache.
RUN adduser -D -H -u 10001 modbot && mkdir /cache && chown modbot:modbot /cache
USER modbot
# The bot touches this file every minute while it is connected to Discord.
HEALTHCHECK --interval=60s --timeout=5s --start-period=60s --retries=2 \
    CMD find /tmp/heartbeat -mmin -3 2>/dev/null | grep -q .
CMD ["python", "-m", "modbot"]
