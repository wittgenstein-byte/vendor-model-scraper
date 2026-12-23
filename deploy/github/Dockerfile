# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
FROM scratch AS source
ADD --checksum=c6b9bc8b4b4a15d8ca8e539c0e8ddcdf359e99fa https://github.com/wittgenstein-byte/vendor-model-scraper.git#c6b9bc8b4b4a15d8ca8e539c0e8ddcdf359e99fa /src/

FROM ghcr.io/astral-sh/uv:0.10.12@sha256:72ab0aeb448090480ccabb99fb5f52b0dc3c71923bffb5e2e26517a1c27b7fec AS uv
FROM python:3.12.16-slim-trixie@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS python
FROM python AS dependencies
WORKDIR /app
COPY --from=uv /uv /usr/local/bin/uv
COPY --from=source /src/pyproject.toml /src/uv.lock ./
RUN UV_PYTHON_DOWNLOADS=never uv sync --locked --no-dev --no-install-project

FROM python AS runtime
LABEL org.opencontainers.image.title="Vendor Model Scraper" \
      org.opencontainers.image.version="0.1.0-c6b9bc8" \
      org.opencontainers.image.revision="c6b9bc8b4b4a15d8ca8e539c0e8ddcdf359e99fa"
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    VMS_DATA=/var/lib/vms \
    VMS_CONTAINER=1
WORKDIR /app
COPY --from=dependencies /app/.venv /app/.venv
COPY --from=source /src/core/ core/
COPY --from=source /src/adapters/ adapters/
COPY --from=source /src/vendors/ vendors/
COPY --from=source /src/migrations/ migrations/
COPY --from=source /src/web/ web/
RUN groupadd -g 10001 vms && useradd -u 10001 -g 10001 -M vms \
    && install -d -o 10001 -g 10001 -m 0750 /var/lib/vms \
    && test -s /etc/ssl/certs/ca-certificates.crt \
    && python -c 'from zoneinfo import ZoneInfo; ZoneInfo("Asia/Bangkok")'
USER 10001:10001
ENTRYPOINT ["python", "-m", "core"]
CMD ["serve"]
