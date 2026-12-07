#!/bin/sh
# Foreground process for one project-specific launchd job on the trusted Mac.
set -eu
stage=${1:?private Lima provisioning directory}
port=$(awk '/^  Port /{print $2}' "$stage/lima/eval/ssh.config")
case "$port" in ''|*[!0-9]*) exit 1;; esac
case ${2:-staging} in
  staging)
    sock=/srv/alphaworlds-staging/runner/socket/broker.sock
    control="$stage/relay.ctl"
    ;;
  production)
    sock=/etc/alphaworlds-production/runner/socket/broker.sock
    control="$stage/production-relay.ctl"
    ;;
  *) exit 1;;
esac
# OpenSSH may leave a socket inode after a broken transport. Keep live listeners intact.
ssh -T -a -x -oBatchMode=yes us-2 "sh -s -- '$sock'" <<'REMOTE'
    set -eu
    sock=$1
    if test -S "$sock"; then
        listeners=$(ss -Hxl)
        case "$listeners" in *"$sock"*) exit 1;; esac
        rm -- "$sock"
    fi
REMOTE
exec ssh -T -a -x -M -S "$control" -oBatchMode=yes -oControlPersist=no \
  -oExitOnForwardFailure=yes -oServerAliveInterval=15 -oServerAliveCountMax=3 \
  -R "$sock:127.0.0.1:$port" us-2 "chmod 0660 '$sock' && exec sleep infinity"
