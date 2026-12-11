#!/bin/bash
# Double-click this file in Finder to install and start Smart Vitals (runs ./start.sh).
cd "$(dirname "$0")" || exit 1
./start.sh "$@"
echo ""
read -r -p "Press Enter to close this window (the servers keep running; stop them with ./start.sh stop)." _
