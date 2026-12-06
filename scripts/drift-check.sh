#!/usr/bin/env bash
# Drift check: the full playbook in --check --diff, in the two passes the repo needs.
#   1. routine pass  - every host, the connection user from the inventory (prod on the boxes):
#                      llama-swap, ds41-guard, opencode, the DS41 launchers.
#   2. root pass     - the model boxes over the root connection with every root gate on
#                      (system_base, stuff_overlay, strix_kernel_policy, wired_lan; amd_gtt and the
#                      DS41 root layer are gated in host_vars): ttm/GRUB input, DKMS policy, NM profile.
# Check mode cannot mutate, so passing a gate here only lets the role be INSPECTED. usb4_rdma is left
# out on purpose: it refuses on a Strix lab kernel (strix_kernel_policy keeps its module out).
# Exit status: 0 = no drift, 2 = something would change, 1 = a pass failed or was unreachable.
#
#   INVENTORY=../site-config/inventory.yaml ROOT_KEY=~/.ssh/keys/root.key scripts/drift-check.sh
#   WIRED_LAN_WIFI_OFF=true  also checks that the Wi-Fi radio is off (Ethernet-only boxes)
set -u
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
playbook="$here/../ansible/playbook.yaml"
inv="${INVENTORY:?set INVENTORY to the private inventory (site-config/inventory.yaml)}"
status=0

run() {  # name, then ansible-playbook args; prints the recap, records the status
  local name="$1"; shift
  local out; out="$(ansible-playbook -i "$inv" "$playbook" --check --diff "$@" 2>&1)"; local rc=$?
  echo "=== $name"
  echo "$out" | awk '/^PLAY RECAP/{p=1} p'
  if [ $rc -ne 0 ] || echo "$out" | grep -Eq 'failed=[1-9]|unreachable=[1-9]'; then
    echo "$out" | grep -E '^(fatal|\[ERROR\])' | head -5; status=1
  elif echo "$out" | grep -Eq 'changed=[1-9]'; then
    echo "$out" | awk '/^TASK/{t=$0} /^changed:/{print "  would change: " t " " $0}' | sed 's/\*\*\*//' ; [ $status -eq 0 ] && status=2
  fi
}

run "routine pass (all hosts)"
if [ -n "${ROOT_KEY:-}" ]; then
  run "root pass (model boxes)" -l 'vllm:!localhost' \
    -e ansible_user=root -e "ansible_private_key_file=$ROOT_KEY" \
    -e system_base_managed=true -e stuff_overlay_managed=true \
    -e strix_kernel_policy_managed=true -e wired_lan_managed=true \
    -e "wired_lan_wifi_off=${WIRED_LAN_WIFI_OFF:-false}"
else
  echo "=== root pass skipped (set ROOT_KEY to include it)"
fi
case $status in 0) echo "NO DRIFT";; 2) echo "DRIFT: see 'would change' above";; *) echo "CHECK FAILED";; esac
exit $status
