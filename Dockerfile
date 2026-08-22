# AutoPilot runtime image.
#
# Built on selenium/standalone-chrome so that Chrome and a matching chromedriver are
# already present and version-matched. Installing Chrome by hand into a python image is the
# usual alternative, and it is the usual source of "works locally, chromedriver version
# mismatch in CI".
#
# The tag is pinned. A floating :latest here would mean the browser under test could change
# without a single line of this repository changing - which is exactly the failure mode
# that makes a suite mysteriously go red on a Tuesday.
FROM selenium/standalone-chrome:130.0

LABEL org.opencontainers.image.title="AutoPilot" \
      org.opencontainers.image.description="Selenium browser-automation bot" \
      org.opencontainers.image.source="https://github.com/example/autopilot"

# Unbuffered so container logs stream in real time instead of appearing at exit; no .pyc
# files because the container filesystem is thrown away anyway.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    AUTOPILOT_BROWSER__HEADLESS=true

# The base image runs as the unprivileged "seluser". Package installation needs root, so
# switch up for that step only and drop straight back down.
USER root

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-pip python3-venv \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy the dependency manifests first so that a change to application code does not
# invalidate the cached dependency layer.
COPY requirements.txt pyproject.toml README.md ./
RUN python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt

ENV PATH="/opt/venv/bin:${PATH}"

COPY src/ ./src/
COPY configs/ ./configs/
RUN /opt/venv/bin/pip install --no-cache-dir --no-deps -e . \
    && mkdir -p /app/artifacts /app/reports \
    && chown -R seluser:seluser /app /opt/venv

USER seluser

# Fail fast if the package cannot even be imported, rather than at the first scheduled run.
HEALTHCHECK --interval=1m --timeout=10s --start-period=10s --retries=3 \
    CMD ["python3", "-c", "import autopilot; print(autopilot.__version__)"]

ENTRYPOINT ["python3", "-m", "autopilot"]
CMD ["list-flows"]
