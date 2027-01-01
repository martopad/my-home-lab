#!/bin/bash
# Fail when the committed example files differ from what make-examples.sh generates from the my-home-lab-site-config.
# usage: scripts/check-examples.sh [SITE_CONFIG_DIR]
set -eu
HERE=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
"$HERE/scripts/make-examples.sh" "${1:-$HERE/../my-home-lab-site-config}" "$T"
rc=0
for f in inventory.example.yaml host_vars/m5ai01.example.yaml host_vars/m5ai02.example.yaml host_vars/desktop.example.yaml host_vars/un100d03.example.yaml host_vars/un100d04.example.yaml host_vars/hap.example.yaml; do
  diff -u "$HERE/ansible/$f" "$T/$f" || rc=1
done
[ $rc = 0 ] && echo "examples up to date" || echo "examples out of date: run scripts/make-examples.sh" >&2
exit $rc
