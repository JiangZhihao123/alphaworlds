#!/bin/sh
# Install on a fresh dedicated Debian 13 ARM64 VM from a root-owned staging directory.
# Usage: ./install.sh ARTIFACT_DIRECTORY
set -eu
base=/opt/aw-evaluator
test "$(id -u)" = 0
test "$(uname -m)" = aarch64
test -f /etc/aw-evaluator-dedicated
test ! -e "$base"
test "$(stat -fc %T /sys/fs/cgroup)" = cgroup2fs
artifacts=$(realpath "$1")
cd "$(dirname "$0")"
src=$(pwd)
(cd "$artifacts" && sha256sum -c "$src/artifacts.sha256")
umask 022
install -d -m 755 "$base/bin" "$base/bundle/rootfs"
tar --zstd -xf "$artifacts/gvisor.tar.zstd" --no-same-owner -C "$base/bin"
root="$base/bundle/rootfs"
tar -xpf "$artifacts/rootfs.tar" --numeric-owner -C "$root"
for wheel in $(awk '/\.whl$/ {print $2}' artifacts.sha256); do
    python3 -m zipfile -e "$artifacts/$wheel" "$root/usr/local/lib/python3.13/site-packages"
done
# The image only carries the evaluator's runtime, never resolver or host configuration.
: > "$root/etc/resolv.conf"
printf '%s\n' '127.0.0.1 localhost' > "$root/etc/hosts"
rm -rf "$root"/usr/local/lib/python3.13/ensurepip "$root"/usr/local/lib/python3.13/site-packages/pip*
rm -f "$root"/usr/local/bin/pip*
install -d -m 755 "$root/opt"
install -m 644 predictor.py "$root/opt/"
install -m 644 config.json "$base/bundle/"
install -m 755 broker.py "$base/"
digest=$(sha256sum artifacts.sha256 config.json predictor.py broker.py install.sh | sha256sum | cut -d' ' -f1)
printf 'sha256:%s\n' "$digest" > "$base/runtime"

# The service account can use only root-controlled, forced-command keys.
useradd --system --no-create-home --home-dir /nonexistent --shell /bin/sh aw-eval
install -d -m 755 /etc/aw-evaluator-keys
install -m 644 /dev/null /etc/aw-evaluator-keys/aw-eval
cat > /etc/ssh/sshd_config.d/50-aw-eval.conf <<'EOF'
Match User aw-eval
    AuthorizedKeysFile /etc/aw-evaluator-keys/aw-eval
    AuthenticationMethods publickey
    DisableForwarding yes
    PermitTTY no
    PermitUserRC no
Match all
EOF
cat > /etc/sudoers.d/aw-eval <<'EOF'
Defaults:aw-eval !use_pty
aw-eval ALL=(root) NOPASSWD: /opt/aw-evaluator/broker.py "", /opt/aw-evaluator/broker.py --qualify
EOF
chmod 440 /etc/sudoers.d/aw-eval
visudo -cf /etc/sudoers.d/aw-eval
sshd -t
systemctl reload ssh
cat "$base/runtime"
