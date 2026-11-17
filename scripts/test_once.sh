#!/usr/bin/env bash
# 공유 DB에 쓰기 전 pytest. 서버(self-hosted)에는 통과한 코드·패키지 묶음을 적어 두고 그대로면 다시 돌리지 않는다.
set -eu
passed="$RUNNER_TOOL_CACHE/ststat-tests-passed"
key="$(git rev-parse 'HEAD^{tree}') $(command -v python)"
if [ "$(cat "$passed" 2> /dev/null)" = "$key" ]; then
  echo "이 코드는 이미 통과했습니다"
  exit 0
fi
python -m pytest -q
echo "$key" > "$passed"
