#!/bin/bash
# Double-click this file in Finder to stop all Smart Vitals servers (runs ./start.sh stop).
cd "$(dirname "$0")" || exit 1
./start.sh stop
./start.sh status
