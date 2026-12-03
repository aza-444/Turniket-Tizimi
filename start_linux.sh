#!/bin/bash
# Hikvision Terminal Bot — Linux auto-restart script
cd "$(dirname "$0")"

while true; do
    echo "[$(date)] Bot ishga tushmoqda..."
    python3 main.py
    echo "[$(date)] Bot to'xtadi. 5 soniyadan so'ng qayta ishga tushadi..."
    sleep 5
done
