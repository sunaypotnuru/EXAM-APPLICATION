#!/usr/bin/env bash
# ExamProctor - stop the Docker server stack (macOS / Linux hosts). Equivalent of stop_server.bat.
cd "$(dirname "$0")" || exit 1
if docker compose version >/dev/null 2>&1; then COMPOSE="docker compose"; else COMPOSE="docker-compose"; fi
echo "Stopping the ExamProctor container stack..."
[ -f docker-compose.https.yml ] && $COMPOSE -f docker-compose.yml -f docker-compose.https.yml down >/dev/null 2>&1
$COMPOSE down
docker rm -f exam-server exam-mysql exam-postgres exam-caddy uai-exam-server uai-exam-mysql uai-exam-postgres uai-exam-caddy >/dev/null 2>&1
echo "[DONE] All examination server containers have been stopped."
