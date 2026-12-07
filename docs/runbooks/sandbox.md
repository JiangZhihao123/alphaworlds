# Isolated Python evaluator

The evaluation worker calls `aw_api.sandbox.run_python(source, observations)` synchronously, once for each independent path. Run it in a worker thread if the calling service uses an async event loop. Only the trusted evaluator opens private data and scores predictions. The execution VM receives predictor code and observable rows over a private SSH session. The staging build supports Linux ARM64 with systemd and cgroup v2.

## Predictor contract

`predict(history: polars.DataFrame) -> polars.DataFrame` receives all observable history through the current UTC timestamp, including every asset at that timestamp. It can return the current cross section or a `row_id, score` frame for the whole history. The evaluation worker sends up to 32 timestamp groups per authenticated SSH envelope to the trusted VM broker. The broker owns the buffered observations outside runsc. It sends one group on the private child stdin, validates one finite numeric score per current ID, and commits an immutable tuple before releasing the next group. The caller checks the sequence, groups and IDs again. A failed path returns no partial result. Predictors should keep stdout free for the protocol. Stderr is discarded. Dependencies include the Python standard library and Polars 1.44.2.

The caller first explicitly selects `row_id`, `asset_id`, `timestamp`, and the public market/feature columns from the path manifest. Identifiers are strings, time is timezone-aware UTC, and observable numeric columns are Float64 (nullable). The adapter rejects unrecognized or private columns, duplicate IDs, repeated asset/timestamp pairs, oversized paths and groups with more than four assets. The numeric feature namespace is `feature_00` through `feature_99`. Allowed market columns are OHLC, volume, funding_rate and open_interest. It rejects labels, oracle and private paired returns even when the caller mistakenly passes them.

Persist the UTF-8 source SHA-256, runtime digest and split/path IDs when creating the evaluation. Check these pins when claiming or retrying a job. Use the exact stored source on every path. The adapter fixes its source hash and runtime once per invocation and verifies the peer's runtime before sending code. The queue owns retry and fencing. `SandboxError.code` distinguishes `INVALID_SUBMISSION`, `RESOURCE_LIMIT` and `INTERNAL_RETRYABLE`. Only the last is retryable. Errors do not produce research scores.

## Provision a dedicated host

1. Create a fresh, disposable ARM64 Debian 13 VM with systemd, OpenSSH, sudo, zstd and a unified cgroup hierarchy. Keep all host directories unmounted and restrict inbound access to the broker's SSH connection. The supplied Lima template uses Apple VZ, two vCPUs, 2 GiB RAM, a 10 GiB disk and plain mode. Set a new `LIMA_HOME` on the external SSD before starting it with `limactl start --name=eval workers/sandbox-runner/lima.yaml`. The template checks the published image digest. If the upstream rolling URL changes, use the original verified image or qualify a new pin.
2. From an empty directory on a trusted build machine, run `/path/to/workers/sandbox-runner/fetch.sh` with crane 0.21.5. It exports the locked official Python 3.13.18 ARM64 OCI child manifest, fetches gVisor release-20261130.0 and downloads the two pinned Polars wheels. Check the archive/wheel hashes against `artifacts.sha256`. Upstream publishes the gVisor tarball SHA-512 `bf540b950619dfc9fff9941914314c2cf892914c0b871eb7281314fcb8c4690156f50d4c3fa7a317c82842049dec0374a0d5d3cbd2fb649e2254f9761e0ce4ca`. [gVisor installation](https://gvisor.dev/docs/user_guide/install/)
3. Copy artifacts and the runner files into a root-owned staging directory on the guest using the VM administrator's channel. Create the empty root-owned marker `/etc/aw-evaluator-dedicated` on this guest. As root run `./install.sh /path/to/artifacts` from the runner directory. It verifies all four payloads before extracting, installs an immutable-by-policy root-owned bundle and prints the runtime digest. On partial installation keep admission disabled and rebuild the disposable host. The install requires a fresh target.
4. Create two separate Ed25519 keypairs on the trusted caller. Keep both private keys outside the repository, mode 0600. Install **only public keys** in root-owned `/etc/aw-evaluator-keys/aw-eval`, one per line in the following format. Pin the SSH host public key from the authenticated provisioning channel in a dedicated known_hosts file using `[host]:port` for a nonstandard port.

```text
restrict,command="/usr/bin/sudo -n /opt/aw-evaluator/broker.py" ssh-ed25519 PUBLIC_BROKER_KEY
restrict,command="/usr/bin/sudo -n /opt/aw-evaluator/broker.py --qualify" ssh-ed25519 TEMPORARY_TEST_KEY
```

5. Set the following variables on the trusted evaluator. Use the temporary key for qualification. The production/application environment starts with these variables absent.

| Variable | Value |
| --- | --- |
| AW_SANDBOX_HOST | Private DNS name or IPv4 address |
| AW_SANDBOX_PORT | Dedicated SSH port |
| AW_SANDBOX_KEY | Absolute path to the restricted private key |
| AW_SANDBOX_KNOWN_HOSTS | Absolute path to the independently pinned host key file |
| AW_SANDBOX_RUNTIME | Exact `sha256:…` from `/opt/aw-evaluator/runtime` |

6. Run `uv run --frozen pytest -q tests/security/test_sandbox.py`, followed by `AW_SANDBOX_CONFORMANCE=1 uv run --frozen pytest -q tests/security/test_sandbox_live.py` against the dedicated VM. While the wall-clock test sleeps, inspect `systemctl show aw-python-job.service` and the actual `cpu.max`, `memory.max`, `memory.swap.max` and `pids.max` under its cgroup. Check that the normal broker key fails before qualification. Test a mismatched runtime and confirm SSH host pinning rejects a wrong host key. Keep qualification and real credentials separate.
7. After verifying the live evidence for this exact build, copy `/opt/aw-evaluator/runtime` to `/opt/aw-evaluator/qualified` as root. Remove the temporary test key from the guest, switch the caller to the normal restricted key and run a scoring smoke. Rebuild and requalify on every runtime/policy change. Store evidence per environment. A passing local VM does not authorize production admission.

## Runtime and incident handling

A fixed service name and a nonblocking host lock admit one job. Each invocation uses a fresh gVisor sandbox and writable tmpfs. Its process runs as uid/gid 65534 with an empty capability set, no new privileges, read-only root, 64 MiB tmpfs, bounded file descriptors and a 64-process rlimit. No host bind mounts are configured. runsc disables external networking and uses virtual proc/dev. The host wraps runsc in a private network namespace with an IP deny-all cgroup policy. systemd enforces one CPU, 1 GiB memory, zero swap, 128 host tasks and a 120-second wall clock. Only the SSH endpoint and trusted broker see the connection. The broker bounds each untrusted score frame to 16 KiB. The worker bounds the trusted batched reply to 256 KiB. Runtime mismatch is checked before acquiring a job slot.

To pause, remove the root-owned `qualified` marker, revoke qualification keys and stop `aw-python-job.service`. Remove the caller's routing variables. Affected infrastructure jobs can retry with their original pins after recovery. For suspected compromise, revoke the broker key, disconnect the VM, retain systemd lifecycle/audit events and rebuild from verified artifacts on a fresh host. Rotate host and client keys and requalify before admission. Keep submitted code, visible/private path contents, signed links and credentials out of logs. If private data was exposed, retire affected splits and escalate to the trusted data owner.

## Private staging route

The staging worker on us-2 uses a read-only bind of its project runner directory at `/run/aw-runner`, `network_mode: none`, OpenSSH and OpenBSD nc. It sets `AW_SANDBOX_HOST=aw-runner-vm`, `AW_SANDBOX_PORT=22` and `AW_SANDBOX_SOCKET=/run/aw-runner/socket/broker.sock`. OpenSSH reaches the guest SSH server through this local Unix socket and checks the pinned `aw-runner-vm` host key. Only the worker receives the project SSH private key, which authenticates to the fixed broker command on the guest. The queue, API and world generator do not need a management key.

The trusted Mac holds the existing management SSH credential. It connects to us-2 and opens a reverse StreamLocal forward from `/srv/alphaworlds-staging/runner/socket/broker.sock` to the VM's loopback-only SSH port on the Mac. The project parent directory is owned by root, the socket subdirectory is owned by the SSH login and has setgid mode 2750, and the socket has mode 0660 in the worker group. The guest public key is installed through the provisioning channel. No public or bridge listener is created.

The Mac LaunchAgent `local.alphaworlds.staging-relay` runs the provided `staging-relay.sh` in the foreground and reconnects on failure. It reads the current guest SSH port from the private Lima configuration. Its only remote listener is the project Unix socket. The helper checks for active listeners before removing a stale project socket. A live Mac control connection can be checked with `ssh -S "$stage/relay.ctl" -O check us-2`. The unattended job requires the Mac to be logged in, the SSD and guest to be available and the management SSH alias to authenticate without a prompt.

To pause the route, boot out the project LaunchAgent and revoke the worker's forced-command key on the VM. Resume by bootstrapping its plist after starting the guest. A missing guest, mount, tunnel or key fails the evaluation as infrastructure. Production requires a separately provisioned and qualified execution host close to the trusted evaluator.

## Qualification evidence, 2026-12-07 UTC

The local disposable Apple VZ guest ran Debian 13, Linux 6.12.118+deb13-cloud-arm64, gVisor release-20261130.0 (systrap), official Python 3.13.18 and Polars 1.44.2. Its guest had no 9p or virtiofs mounts. The initial per-timestamp SSH transport completed 16 timestamp groups from us-2 in 8.76 seconds and reached the host timeout on a 512-group run. This motivated the bounded VM-side broker in protocol 2.

The guest returned correct current cross-section scores on unsorted multi-asset input with a nullable feature. Probes verified read-only root, 64 MiB tmpfs, uid/gid 65534, zero effective capabilities, blocked external connection, empty resolver configuration, inaccessible host-only paths/credentials and fresh temp storage across two executions. Oversized output, malformed source, wrong IDs and non-finite scores returned their expected errors. A single bounded allocation hit the host cgroup OOM at a 1 GiB peak and the 125-second sleeper hit the host's 120-second cutoff. systemd recorded `oom-kill` and `timeout`. The guest SSH service stayed responsive. The observed cgroup settings were CPU 100000/100000, memory 1073741824, swap 0 and pids 128. Concurrent admission returned a retryable infrastructure error. A 40-timestamp probe checked both Python's stdin buffer and OS readability at every prediction, including across the 32-group boundary. Only the current and previous rows were available.

Protocol 2 qualified with runtime `sha256:d9140a0afbf01468c50ae13d657099b5ab5f01e4199fdf92d36768d37fce93e2`. The combined suite returned 24 passes in 128.86 seconds, including nine live VM cases. After adding an explicit regression that a rejected first score prevents writing the next group to the child pipe, the trusted unit suite returned 16 passes. A mismatched runtime, unknown SSH host key and an ordinary broker key before qualification all failed closed. The qualification key was removed before enabling normal staging access.

On us-2, a trusted protocol smoke ran as the actual worker identity (UID 990/GID 986), reached the VM using its restricted project key and Unix socket, and checked all 512 returned scores against their original row IDs. End-to-end elapsed time was **8.71 seconds**, including 4.98 seconds after initialization. The source string ran only inside gVisor. This evidence covers the deployed staging transport and execution host. The full queue/container integration is a separate staging check.
