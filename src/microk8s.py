#
# Copyright 2023 Canonical, Ltd.
#
import ipaddress
import json
import logging
import os
import shlex
import subprocess
from pathlib import Path
from typing import Callable, Optional

from ops.model import ActiveStatus, MaintenanceStatus, WaitingStatus

import charm_config
import ops_helpers
import util

LOG = logging.getLogger(__name__)


def snap_dir() -> Path:
    return Path("/snap/microk8s/current")


def snap_data_dir() -> Path:
    return Path("/var/snap/microk8s/current")


def install(channel: str = charm_config.SNAP_CHANNEL):
    """`snap install microk8s`"""
    channel = charm_config.validate_channel(channel)
    LOG.info("Installing MicroK8s (channel %s)", channel)
    cmd = ["snap", "install", "microk8s", "--classic", "--channel", channel]

    util.ensure_call(cmd)
    remove_locked_feature_gates(channel)


def _refresh(channel: str):
    LOG.info("Refresh MicroK8s to channel %s", channel)
    util.ensure_call(["snap", "refresh", "microk8s", "--channel", channel])
    remove_locked_feature_gates(channel)


def remove_locked_feature_gates(channel: str = "latest/edge"):
    """Remove feature-gate settings that Kubernetes 1.38 no longer permits."""
    target_minor = _target_minor(channel)
    if target_minor is not None and target_minor < 38:
        return

    path = snap_data_dir() / "args" / "kube-apiserver"
    if not path.exists():
        return

    contents = path.read_text()
    lines = []
    changed = False
    for line in contents.splitlines(keepends=True):
        argument = line.rstrip("\r\n")
        suffix = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
        prefix = "--feature-gates="
        if not argument.startswith(prefix):
            lines.append(line)
            continue

        gates = argument.replace(prefix, "", 1).split(",")
        kept_gates = [gate for gate in gates if gate.strip() != "WatchList=false"]
        if len(kept_gates) == len(gates):
            lines.append(line)
            continue

        changed = True
        if kept_gates:
            lines.append(f"{prefix}{','.join(kept_gates)}{suffix}")

    if changed:
        LOG.info("Remove obsolete WatchList feature gate from kube-apiserver arguments")
        util.ensure_file(path, "".join(lines))
        util.ensure_call(["snap", "restart", "microk8s.daemon-kubelite"])


def _version_minor(version: str) -> Optional[int]:
    if not version:
        return None

    try:
        major, minor, *_ = version.split(".")
        if major != "1":
            return None
        return int(minor)
    except (ValueError, TypeError):
        return None


def _target_minor(channel: str) -> Optional[int]:
    if not channel.startswith("1."):
        return None

    return _version_minor(channel.split("/", 1)[0])


def upgrade(channel: str = charm_config.SNAP_CHANNEL, after_refresh: Callable[[], None] = None):
    """upgrade microk8s to charm version"""
    channel = charm_config.validate_channel(channel)
    LOG.info("Upgrade MicroK8s (channel %s)", channel or "default")

    current_minor = _version_minor(get_kubernetes_version())
    target_minor = _target_minor(channel)

    if current_minor is None or target_minor is None:
        refresh_channels = [channel]
    elif current_minor > target_minor:
        raise ValueError(f"cannot downgrade MicroK8s from 1.{current_minor} to 1.{target_minor}")
    else:
        refresh_channels = [
            f"1.{minor}/stable" for minor in range(current_minor + 1, target_minor + 1)
        ]
        if not refresh_channels:
            refresh_channels = [channel]

    for refresh_channel in refresh_channels:
        _refresh(refresh_channel)
        wait_ready()
        if after_refresh:
            after_refresh()


def _start_stopped_kubelite():
    """start kubelite if it was left stopped

    After a node joins a cluster, MicroK8s stops kubelite, restarts containerd and starts kubelite.
    If containerd fails to restart, kubelite is never started again, and joining again is refused.
    See https://github.com/canonical/microk8s/issues/5682"""
    service = "snap.microk8s.daemon-kubelite"
    result = util.run(["systemctl", "is-active", service], check=False, capture_output=True)
    # failed if kubelite did not stop cleanly. The state is activating while systemd restarts it
    if result.stdout.decode().strip() not in ("inactive", "failed"):
        return

    LOG.warning("kubelite is stopped, starting it")
    util.run(["snap", "start", "microk8s.daemon-kubelite"], check=False)


def _check_ready(timeout: int):
    try:
        util.run(
            ["microk8s", "status", "--wait-ready", f"--timeout={timeout}"], capture_output=True
        )
    except subprocess.CalledProcessError:
        _start_stopped_kubelite()
        raise


def wait_ready(timeout: int = 30):
    """`microk8s status --wait-ready`"""
    LOG.info("Wait for MicroK8s to become ready")
    util.ensure_func(_check_ready, [timeout], {}, subprocess.CalledProcessError)


def uninstall():
    """`snap remove microk8s --purge`"""
    LOG.info("Uninstall MicroK8s")
    util.ensure_call(["snap", "remove", "microk8s", "--purge"])


def remove_node(hostname: str):
    """`microk8s remove-node --force`"""
    LOG.info("Removing node %s from cluster", hostname)
    util.ensure_call(["microk8s", "remove-node", hostname, "--force"])


def join(join_url: str, worker: bool):
    """`microk8s join`"""
    LOG.info("Joining cluster")
    cmd = ["microk8s", "join", join_url]
    if worker:
        cmd.append("--worker")

    util.ensure_call(cmd)


def add_node() -> str:
    """`microk8s add-node` and return join token"""
    LOG.info("Generating token for new node")
    token = os.urandom(16).hex()
    util.ensure_call(["microk8s", "add-node", "--token", token, "--token-ttl", "7200"])
    return token


def get_unit_status(hostname: str):
    """Retrieve node Ready condition from Kubernetes and convert to Juju unit status."""
    try:
        # use the kubectl binary with the kubelet config directly
        output = util.run(
            [
                f"{snap_dir()}/kubectl",
                f"--kubeconfig={snap_data_dir()}/credentials/kubelet.config",
                "get",
                "node",
                hostname,
                "-o",
                "jsonpath={.status.conditions[?(@.type=='Ready')]}",
            ],
            capture_output=True,
        ).stdout
        node_ready_condition = json.loads(output)
        if node_ready_condition["status"] == "False":
            LOG.warning("node %s is not ready: %s", hostname, node_ready_condition)
            return WaitingStatus(f"node is not ready: {node_ready_condition['reason']}")

        return ActiveStatus("node is ready")

    except (subprocess.CalledProcessError, json.JSONDecodeError, KeyError) as e:
        LOG.warning("could not retrieve status of node %s: %s", hostname, e)
        return MaintenanceStatus("waiting for node")


def set_containerd_proxy_options(http_proxy: str, https_proxy: str, no_proxy: str):
    """update containerd http proxy configuration and restart containerd if changed"""

    proxy_config = []
    if http_proxy:
        proxy_config.append(f"http_proxy={shlex.quote(http_proxy)}")
    if https_proxy:
        proxy_config.append(f"https_proxy={shlex.quote(https_proxy)}")
    if no_proxy:
        proxy_config.append(f"no_proxy={shlex.quote(no_proxy)}")

    if not proxy_config:
        LOG.debug("No containerd proxy configuration specified")
        return

    # do not log the values, proxy URLs can contain credentials
    LOG.info("Set containerd http proxy configuration")

    path = snap_data_dir() / "args" / "containerd-env"
    containerd_env = path.read_text() if path.exists() else ""
    new_containerd_env = util.ensure_block(
        containerd_env, "\n".join(proxy_config), "# {mark} managed by microk8s charm"
    )

    if util.ensure_file(path, new_containerd_env, 0o600, 0, 0):
        LOG.info("Restart containerd to apply environment configuration")
        util.ensure_call(["snap", "restart", "microk8s.daemon-containerd"])


def disable_cert_reissue():
    """disable automatic cert reissue. this must never be done on nodes that have not yet joined"""
    path = snap_data_dir() / "var" / "lock" / "no-cert-reissue"
    if not path.exists():
        LOG.info("Disable automatic certificate reissue")
        util.ensure_file(path, "", 0o600, 0, 0)


def apply_launch_configuration(config: dict):
    """apply a launch configuration on the local node"""
    util.ensure_call(
        [
            "snap",
            "run",
            "--shell",
            "microk8s.daemon-cluster-agent",
            "-c",
            shlex.join(
                [(snap_dir() / "bin" / "cluster-agent").as_posix(), "init", "--config-file", "-"]
            ),
        ],
        input=json.dumps({"version": "0.1.0", **config}).encode(),
    )


def configure_extra_sans(extra_sans_str: str):
    """add a list of extra SANs that are accepted by the kube-apiserver"""

    if not extra_sans_str:
        LOG.debug("No extra SANs will be configured")
        return

    if "%UNIT_PUBLIC_ADDRESS%" in extra_sans_str:
        extra_sans_str = extra_sans_str.replace(
            "%UNIT_PUBLIC_ADDRESS%", ops_helpers.get_unit_public_address()
        )

    extra_sans = extra_sans_str.split(",")

    entries = ["[ alt_names ]"]
    for idx, san in enumerate(extra_sans):
        prefix = "IP"
        try:
            ipaddress.ip_address(san)
        except ValueError:
            prefix = "DNS"

        entries.append(f"{prefix}.{idx + 1000} = {san}")

    path = snap_data_dir() / "certs" / "csr.conf.template"
    csr_conf = path.read_text() if path.exists() else ""
    new_csr_conf = util.ensure_block(
        csr_conf, "\n".join(entries), "# {mark} managed by microk8s charm"
    )

    if util.ensure_file(path, new_csr_conf, 0o600, 0, 0):
        LOG.info("Update kube-apiserver certificate with extra SANs %s", extra_sans)
        util.ensure_snap_service_call(["microk8s", "refresh-certs", "-e", "server.crt"])


def configure_hostpath_storage(enable: bool):
    """configure hostpath-storage on the cluster"""
    p = util.ensure_call(["microk8s", "status", "-a", "hostpath-storage"], capture_output=True)
    stdout = p.stdout.decode().strip()

    storage_enabled = stdout == "enabled"

    if enable == storage_enabled:
        LOG.debug("Hostpath storage is already %s", stdout)
        return

    if enable:
        LOG.info("Enable hostpath-storage")
        util.ensure_call(["microk8s", "enable", "hostpath-storage"])
    else:
        LOG.info("Disable hostpath storage")
        util.ensure_call(["microk8s", "disable", "hostpath-storage"], input=b"n")


def configure_rbac(enable: bool):
    """enable or disable rbac"""
    LOG.info("Ensure RBAC is %s", enable)
    apply_launch_configuration(
        {
            "extraKubeAPIServerArgs": {
                "--authorization-mode": "Node,RBAC" if enable else "AlwaysAllow"
            }
        }
    )


def write_local_kubeconfig():
    """write kubeconfig file for the cluster"""
    p = util.ensure_call(["microk8s", "config"], capture_output=True)
    util.ensure_file(Path("/root/.kube/config"), p.stdout.decode(), 0o600, 0, 0)


def configure_dns(ip: str, domain: str):
    """update kubelet dns configuration"""
    LOG.info("Use DNS %s (domain %s)", ip, domain)
    apply_launch_configuration(
        {
            "extraKubeletArgs": {
                "--cluster-dns": ip,
                "--cluster-domain": domain,
            }
        }
    )


def get_kubernetes_version() -> str:
    """retrieve version of kubernetes running on the unit"""
    try:
        p = util.run(["microk8s", "version"], capture_output=True)
        version = p.stdout.decode().split(" ")[1]
        if version.startswith("v"):
            version = version[1:]

        return version
    except (subprocess.CalledProcessError, ValueError, IndexError, TypeError) as e:
        LOG.warning("could not retrieve microk8s version: %s", e)
        return None
