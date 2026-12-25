#!/bin/bash
set -euo pipefail

test "${GITHUB_ACTIONS:-}" = true
case "${1:-}" in
  prepare)
    sudo install -d -o 65532 -g 65532 -m 755 "${SCHEDULER_AI_MODELS_DIR:?}"
    docker run --rm --network none --read-only --tmpfs /tmp \
      -v "$SCHEDULER_AI_MODELS_DIR:/models" --entrypoint sh "${SCHEDULER_AI_IMAGE:?}" -ec '
        python -m ai.train --epochs 1 --variants 1 --out /tmp/fixture >/dev/null
        cp /tmp/fixture/model.npz /models/model.npz
      '
    ;;
  verify)
    docker compose --profile ci up -d --no-build --no-deps --wait --wait-timeout 90 scheduler-ai scheduler-ai-checks
    docker compose exec -T -e SCHEDULER_AI_TEST_SOCKET=/run/scheduler-ai/model.sock scheduler-ai \
      /app/internal/assistant/check -test.run '^TestDeployedModel$' -test.v
    for client in bot admin; do
      docker compose exec -T "$client" sh -ec 'test -S "$SCHEDULER_AI_SOCKET"'
    done
    docker compose run --rm --no-deps --pull never -T --entrypoint python scheduler-ai-worker - <<'PY'
import os
from pathlib import Path
import tempfile

import psycopg

from ai.worker import claim
from ai.release import verify_runtime
from ai.training.dialogue.shorthand.data import lexicon
from ai.training.pipeline import training_environment

tools = Path(os.environ["SCHEDULER_AI_TOOLS"])
assert lexicon(tools / "ai-catalog")
assert (tools / "ai-replay").is_file()
with tempfile.TemporaryDirectory(dir="/models"):
    pass
with psycopg.connect(autocommit=True) as db, db.transaction(force_rollback=True):
    assert db.execute("SELECT current_user").fetchone()[0] == "scheduler_ai"
    assert not db.execute("SELECT has_table_privilege('users','SELECT')").fetchone()[0]
    assert claim(db) is not None
assert verify_runtime(dict(training_environment(), TEST_DATABASE_URL=os.environ["TEST_DATABASE_URL"]))
PY
    ;;
  *) exit 2 ;;
esac
