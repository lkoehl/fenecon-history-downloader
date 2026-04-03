#!/bin/sh
set -eu

needs_xvfb="false"

if [ "${HEADLESS:-true}" = "false" ]; then
  needs_xvfb="true"
fi

for arg in "$@"; do
  if [ "$arg" = "--headful" ]; then
    needs_xvfb="true"
    break
  fi
done

if [ "$needs_xvfb" = "true" ]; then
  exec xvfb-run -a download_yesterday "$@"
fi

exec download_yesterday "$@"
