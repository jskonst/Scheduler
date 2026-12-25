FROM --platform=$BUILDPLATFORM golang:1.26.12-alpine AS tools
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY cmd ./cmd
COPY internal ./internal
COPY migration ./migration
COPY connector ./connector
COPY parser ./parser
COPY integrations ./integrations
COPY pkg ./pkg
COPY web/admin/index.html ./internal/adminui/dist/index.html
COPY web/site/index.html ./internal/siteui/dist/index.html
ARG TARGETARCH
ENV CGO_ENABLED=0 GOOS=linux GOARCH=$TARGETARCH
RUN set -eu; \
    for name in ai-catalog ai-replay; do \
      go build -trimpath -ldflags="-s -w" -o "/out/$name" "./cmd/$name"; \
    done; \
    for name in admin maxbot assistant; do \
      go test -c -trimpath -ldflags="-s -w" -o "/out/internal/$name/check" "./internal/$name"; \
    done

FROM python:3.12-slim
WORKDIR /app
COPY ai/requirements.txt ai/requirements-worker.txt ./ai/
RUN pip install --no-cache-dir -r ai/requirements-worker.txt && mkdir -p /run/scheduler-ai && chown 65532:65532 /run/scheduler-ai
COPY --from=tools /out/ ./
COPY ai/*.py ./ai/
COPY ai/model ./ai/model
COPY ai/dialogue ./ai/dialogue
COPY ai/training ./ai/training
COPY ai/evaluation ./ai/evaluation
COPY ai/data ./ai/data
USER 65532:65532
ENV PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 SCHEDULER_AI_TOOLS=/app
ENTRYPOINT ["python", "-m", "ai.server"]
