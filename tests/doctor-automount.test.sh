#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -I -B tests/test_doctor_automount.py
