# Multi-stage build for the supernote-sync sidecar.
# Final image is ~150MB (Pillow + supernotelib pull in their own deps).

FROM python:3.13-slim AS build

WORKDIR /app
COPY pyproject.toml README.md uv.lock ./
COPY src ./src

RUN pip install --no-cache-dir uv && \
    uv export --no-dev --format requirements-txt > /tmp/reqs.txt && \
    pip wheel --no-cache-dir --wheel-dir /tmp/wheels -r /tmp/reqs.txt && \
    pip wheel --no-cache-dir --wheel-dir /tmp/wheels --no-deps .


FROM python:3.13-slim

WORKDIR /app
COPY --from=build /tmp/wheels /tmp/wheels
RUN pip install --no-cache-dir --no-index --find-links=/tmp/wheels supernote-sync && \
    rm -rf /tmp/wheels

# default mount point for the shared volume
RUN mkdir -p /shared

# Drop privileges
RUN useradd --uid 1000 --create-home --shell /bin/bash app && \
    chown -R app:app /shared
USER app

ENTRYPOINT ["supernote-sync"]
CMD ["mirror", "/shared", "--interval", "5"]
