#!/bin/sh
# Docker entrypoint: install PAQuant from mounted volume, then run freqtrade
pip install -q -e /PAQuant 2>/dev/null
exec freqtrade "$@"
