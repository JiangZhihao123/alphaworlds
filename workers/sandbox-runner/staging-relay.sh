#!/bin/sh
# Foreground process for the trusted Mac's staging launchd job.
set -eu
stage=${1:?private Lima provisioning directory}
port=$(awk '/^  Port /{print $2}' "$stage/lima/eval/ssh.config")
case "$port" in ''|*[!0-9]*) exit 1;; esac
sock=/srv/alphaworlds-staging/runner/socket/broker.sock
# OpenSSH may leave a socket inode after a broken transport. Keep live listeners intact.
ssh -T -a -x -oBatchMode=yes us-2 'set -eu
    sock=/srv/alphaworlds-staging/runner/socket/broker.sock
    if test -S "$sock"; then
        listeners=$(ss -Hxl)
        case "$listeners" in *"$sock"*) exit 1;; esac
        rm -- "$sock"
    fi'
exec ssh -T -a -x -M -S "$stage/relay.ctl" -oBatchMode=yes -oControlPersist=no \
  -oExitOnForwardFailure=yes -oServerAliveInterval=15 -oServerAliveCountMax=3 \
  -R "$sock:127.0.0.1:$port" us-2 "chmod 0660 '$sock' && exec sleep infinity"
