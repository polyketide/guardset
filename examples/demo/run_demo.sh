#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
python3 -m guardset ck_dud script_mix identifier reference_script --repo examples/demo/sample_project > examples/demo/guardset_clean_output.txt
