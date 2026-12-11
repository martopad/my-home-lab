#!/bin/bash
# Offline checks of the firewall role. Touches no host and needs no root: the kernel is only asked to check
# rules (`nft -c`) or to load them inside a throwaway user+network namespace (`unshare -rn`).
#   1. render every fixture host (ansible/tests/firewall) through the real firewall.yaml, render-only;
#   2. compare with the committed result in ansible/tests/firewall/expected (a rule change shows up as a diff);
#   3. nft -c on every rendered main.nft, fragments included;
#   4. the load sequence against a stub systemctl: first load, no-op rerun, a change, a failed load reverted to the
#      last good set, a failed first rollout, a typo caught before anything is armed, and the SSH-address guard.
# usage: scripts/check-firewall.sh [--update]       --update rewrites expected/ after an intended rule change
# Needs: ansible-playbook, nft, unshare (user namespaces, as rootless podman does).
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
FIX=$HERE/ansible/tests/firewall

# ---------------------------------------------------------------- 4. inside the namespace
if [ "${1:-}" = "--simulate" ]; then
  T=$2; mkdir -p "$T"/{bin,state,rules}
  cat > "$T/bin/systemctl" <<'EOF'
#!/bin/sh
echo "systemctl $*" >> "$STATE/calls"
case "$1" in
  is-active) [ -f "$STATE/active" ] && echo active || { echo inactive; exit 3; } ;;
  is-enabled) [ -f "$STATE/enabled" ] && echo enabled || { echo disabled; exit 1; } ;;
  reload-or-restart) [ -f "$STATE/failload" ] && exit 1; nft "flush ruleset; include \"$RULES/main.nft\"" && touch "$STATE/active" ;;
  enable) touch "$STATE/enabled" ;;
  disable) rm -f "$STATE/enabled" ;;
esac
exit 0
EOF
  printf '#!/bin/sh\necho "systemd-run $*" >> "$STATE/calls"\n' > "$T/bin/systemd-run"
  printf '#!/bin/sh\n:\n' > "$T/bin/logger"
  chmod +x "$T"/bin/*
  export PATH=$T/bin:$PATH STATE=$T/state RULES=$T/rules ANSIBLE_CONFIG=$T/ansible.cfg
  FAILS=0
  play() {  # $1 = extra vars (JSON); runs the role as the namespace's root over a local connection
    ansible-playbook -i localhost, -c local "$FIX/run-role.yaml" -e firewall_managed=true \
      -e firewall_rules_dir="$RULES" -e firewall_revert_bin="$T/bin/fw-revert" -e "$1" > "$T/out" 2>&1
  }
  ok() { if eval "$2"; then echo "  ok   $1"; else echo "  FAIL $1"; sed -n '/fatal\|ERROR/p' "$T/out" | head -3 | cut -c1-200; FAILS=$((FAILS+1)); fi; }
  SSH='"firewall_ssh_from":["192.0.2.185"]'
  WEB() { echo "{$SSH,\"firewall_rules\":[{\"name\":\"web\",\"proto\":\"tcp\",\"ports\":[$1],\"from\":[\"192.0.2.185\"]}]}"; }

  echo "[a] first load"
  play "$(WEB 8000)"
  ok "the play succeeded" "grep -q 'failed=0' $T/out"
  ok "rules are live (ssh and web)" "nft list chain inet filter services | grep -q 'dport 22' && nft list chain inet filter services | grep -q 'dport 8000'"
  ok "dead-man switch armed for 300 s" "grep -q 'systemd-run --on-active=300s --unit=fw-rollback' $STATE/calls"
  ok "switch disarmed after the new-connection check" "grep -q 'systemctl stop fw-rollback.timer' $STATE/calls"
  ok "enabled at boot" "[ -f $STATE/enabled ]"
  ok "last good rule set saved" "[ -f $RULES/last-good/main.nft ] && [ -f $RULES/.applied ]"

  echo "[b] rerun with nothing changed"
  cp "$STATE/calls" "$STATE/calls0"
  play "$(WEB 8000)"
  ok "no second load" "! diff $STATE/calls0 $STATE/calls | grep -q 'reload-or-restart'"
  ok "reports the rule set as already loaded" "grep -q 'loaded rule set is the one on disk' $T/out"

  echo "[c] a changed rule is loaded and becomes the last good one"
  play "$(WEB 8001)"
  ok "new rule live, old rule gone" "nft list chain inet filter services | grep -q 'dport 8001' && ! nft list chain inet filter services | grep -q 'dport 8000'"
  ok "last good follows" "grep -q 8001 $RULES/last-good/conf.d/50-web.nft"

  echo "[d] a load that fails goes back to the last good set"
  touch "$STATE/failload"; play "$(WEB 9999)"; rm -f "$STATE/failload"
  ok "the play failed" "grep -q 'failed=1' $T/out"
  ok "files restored (8001, not 9999)" "grep -q 8001 $RULES/conf.d/50-web.nft && ! grep -q 9999 $RULES/conf.d/50-web.nft"
  ok "live rules are the last good ones" "nft list chain inet filter services | grep -q 'dport 8001'"
  ok "the bad set is kept for inspection" "grep -q 9999 $RULES/conf.d.bad/50-web.nft"

  echo "[e] a first rollout that fails removes the firewall"
  rm -rf "$RULES" "$STATE/active" "$STATE/enabled"; mkdir -p "$RULES"; nft flush ruleset
  touch "$STATE/failload"; play "{$SSH}"; rm -f "$STATE/failload"
  ok "the play failed" "grep -q 'failed=1' $T/out"
  ok "no rules left" "[ -z \"\$(nft list ruleset)\" ]"
  ok "not enabled at boot" "[ ! -f $STATE/enabled ]"

  echo "[f] a typo in a fragment is caught before anything is armed or loaded"
  rm -rf "$RULES"; mkdir -p "$RULES"; play "{$SSH}"
  echo 'add rule inet filter services tcp dport { nonsense } accept' > "$RULES/conf.d/60-typo.nft"
  rm -f "$STATE/calls"; play "{$SSH}"
  ok "the play failed" "grep -q 'failed=1' $T/out"
  ok "nothing armed" "! grep -q 'systemd-run' $STATE/calls"
  ok "nothing loaded" "! grep -q 'reload-or-restart' $STATE/calls"

  echo "[g] the SSH-address guard"
  guard() {  # $1 = SSH_CLIENT address, $2 = extra vars
    rm -rf "$RULES"; mkdir -p "$RULES"; nft flush ruleset
    SSH_CLIENT="$1 40000 22" ansible-playbook -i localhost, -c local "$FIX/run-role.yaml" -e firewall_managed=true \
      -e firewall_check_client=true -e firewall_rules_dir="$RULES" -e firewall_revert_bin="$T/bin/fw-revert" -e "$2" > "$T/out" 2>&1
  }
  guard 192.0.2.185 "{$SSH}"
  ok "an address on the list passes" "grep -q 'failed=0' $T/out"
  guard 192.0.2.99 "{$SSH}"
  ok "an address that is not listed is refused" "grep -q 'failed=1' $T/out && grep -q 'not in firewall_ssh_from' $T/out"
  ok "and nothing was written" "[ ! -f $RULES/main.nft ] || ! grep -q 'jump services' $RULES/main.nft"
  guard 'fe80::1%enp1s0' "{$SSH}"
  ok "an IPv6 link-local client is refused when only IPv4 is listed (the NAS case)" "grep -q 'failed=1' $T/out"
  guard 'fe80::1%enp1s0' '{"firewall_ssh_from":["192.0.2.185"],"firewall_ssh_from6":["fe80::/10"]}'
  ok "and passes once fe80::/10 is listed" "grep -q 'failed=0' $T/out"
  guard 192.0.2.185 '{"firewall_ssh_from":[]}'
  ok "an empty list is refused on a host reached over SSH" "grep -q 'failed=1' $T/out && grep -q 'firewall_ssh_from is empty' $T/out"

  echo; [ $FAILS = 0 ] && echo "load sequence: all ok" || echo "load sequence: $FAILS failed"
  exit $FAILS
fi

# ---------------------------------------------------------------- 1-3. render, compare, nft -c
for t in ansible-playbook nft unshare; do command -v $t >/dev/null || { echo "check-firewall: $t is needed" >&2; exit 2; }; done
unshare -rn true 2>/dev/null || { echo "check-firewall: user namespaces are needed (unshare -rn)" >&2; exit 2; }
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
printf '[defaults]\nlocalhost_warning=False\nretry_files_enabled=False\n' > "$W/ansible.cfg"
export ANSIBLE_CONFIG=$W/ansible.cfg
rc=0

echo "== render the fixture hosts"
if ! ansible-playbook -i "$FIX/inventory.yaml" "$HERE/ansible/firewall.yaml" --tags firewall \
     -e ansible_connection=local -e ansible_become=false -e firewall_render_only=true \
     -e "firewall_rules_dir=$W/render/{{ inventory_hostname }}" > "$W/render.log" 2>&1; then
  cat "$W/render.log"; echo "render failed" >&2; exit 1
fi
ls "$W/render"

echo "== nft -c on every rendered rule set"
for d in "$W"/render/*/; do
  h=$(basename "$d")
  if unshare -rn nft -c -f "$d/main.nft" 2>"$W/nft.err"; then echo "  ok   $h"; else echo "  FAIL $h"; cat "$W/nft.err"; rc=1; fi
done

# the temp directory is in the include line: show the path the files would have on a host
cp -r "$W/render" "$W/norm"
for d in "$W"/norm/*/; do sed -i "s#$W/render/$(basename "$d")#/etc/nftables/rules#" "$d/main.nft"; done
if [ "${1:-}" = "--update" ]; then
  rm -rf "$FIX/expected"; cp -r "$W/norm" "$FIX/expected"; echo "== expected/ updated"
else
  echo "== compare with ansible/tests/firewall/expected"
  diff -ru "$FIX/expected" "$W/norm" && echo "  rendered rules match" || { echo "  rendered rules differ: scripts/check-firewall.sh --update if intended" >&2; rc=1; }
fi

# ---------------------------------------------------------------- 4. the load sequence
echo "== the load sequence (stub systemctl, throwaway namespace)"
cp "$HERE/ansible/roles/firewall/files/fw-revert" "$W/fw-revert"
mkdir -p "$W/sim/bin"; cp "$W/fw-revert" "$W/sim/bin/fw-revert"
cp "$W/ansible.cfg" "$W/sim/ansible.cfg"
FIX=$FIX ANSIBLE_ROLES_PATH=$HERE/ansible/roles unshare -rn bash "$0" --simulate "$W/sim" || rc=1

[ $rc = 0 ] && echo "firewall checks passed" || echo "firewall checks FAILED" >&2
exit $rc
