#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
export R3_LIVE=1 PORT=8080
exec bash start.sh
