#!/usr/bin/env bash
# First-time setup on Linux (or macOS): checks the prerequisites, installs the small ones on
# Debian/Ubuntu, then starts everything with run_all.sh.
#
#   ./scripts/setup-linux.sh
set -euo pipefail
cd "$(dirname "$0")/.."

missing=()
command -v git     >/dev/null || missing+=(git)
command -v curl    >/dev/null || missing+=(curl)
command -v python3 >/dev/null || missing+=(python3)
python3 -c 'import venv, ensurepip' 2>/dev/null || missing+=(python3-venv)

if ((${#missing[@]})); then
  if command -v apt-get >/dev/null; then
    echo "==> Installing: ${missing[*]}"
    sudo apt-get update -qq && sudo apt-get install -y -qq "${missing[@]}"
  else
    echo "Please install: ${missing[*]}"; exit 1
  fi
fi

python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' ||
  echo "Warning: $(python3 -V) found; the project is tested on Python 3.12."

if ! command -v docker >/dev/null; then
  echo "Docker is not installed."
  echo "  Linux: https://docs.docker.com/engine/install/  (then: sudo usermod -aG docker \$USER, and log in again)"
  echo "  macOS: install Docker Desktop: https://www.docker.com/products/docker-desktop/"
  exit 1
fi
docker compose version >/dev/null 2>&1 || { echo "Docker Compose v2 is missing (package: docker-compose-plugin)."; exit 1; }
docker info >/dev/null 2>&1 || { echo "Docker is installed but not reachable. Start Docker, or add your user to the docker group."; exit 1; }

for port in 5432 5678 8000; do
  if (exec 3<>/dev/tcp/127.0.0.1/$port) 2>/dev/null; then
    echo "Note: port $port is in use (fine if it is this project already running; otherwise stop that program)."
  fi
done

echo "==> Prerequisites OK. Starting (first run downloads the Docker images, about 1 GB)."
exec ./scripts/run_all.sh --create-customers
