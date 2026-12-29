#
# Copyright 2023 Canonical, Ltd.
#
import subprocess
from pathlib import Path
from unittest import mock

import pytest
from ops.model import ActiveStatus, MaintenanceStatus, WaitingStatus

import charm_config
import microk8s


@mock.patch("util.ensure_call")
def test_microk8s_install(ensure_call: mock.MagicMock):
    microk8s.install()
    ensure_call.assert_called_once_with(
        ["snap", "install", "microk8s", "--classic", "--channel", charm_config.SNAP_CHANNEL]
    )

    ensure_call.reset_mock()
    microk8s.install("1.34")
    ensure_call.assert_called_once_with(
        ["snap", "install", "microk8s", "--classic", "--channel", "1.34/stable"]
    )


@mock.patch("microk8s.wait_ready")
@mock.patch("util.ensure_call")
@mock.patch("microk8s.get_kubernetes_version")
def test_microk8s_upgrade(
    get_kubernetes_version: mock.MagicMock,
    ensure_call: mock.MagicMock,
    wait_ready: mock.MagicMock,
):
    after_refresh = mock.Mock()
    wait_ready.side_effect = ensure_call.wait_ready
    get_kubernetes_version.return_value = "1.29.10"

    microk8s.upgrade("1.32/stable", after_refresh=after_refresh)

    assert ensure_call.mock_calls == [
        mock.call(["snap", "refresh", "microk8s", "--channel", "1.30/stable"]),
        mock.call.wait_ready(),
        mock.call(["snap", "refresh", "microk8s", "--channel", "1.31/stable"]),
        mock.call.wait_ready(),
        mock.call(["snap", "refresh", "microk8s", "--channel", "1.32/stable"]),
        mock.call.wait_ready(),
    ]
    assert after_refresh.call_count == 3


@mock.patch("microk8s.wait_ready")
@mock.patch("util.ensure_call")
@mock.patch("microk8s.get_kubernetes_version")
def test_microk8s_upgrade_same_channel(
    get_kubernetes_version: mock.MagicMock,
    ensure_call: mock.MagicMock,
    wait_ready: mock.MagicMock,
):
    get_kubernetes_version.return_value = "1.34.1"
    wait_ready.side_effect = ensure_call.wait_ready

    microk8s.upgrade("1.34/stable")

    assert ensure_call.mock_calls == [
        mock.call(["snap", "refresh", "microk8s", "--channel", "1.34/stable"]),
        mock.call.wait_ready(),
    ]


@mock.patch("microk8s.wait_ready")
@mock.patch("util.ensure_call")
@mock.patch("microk8s.get_kubernetes_version")
def test_microk8s_upgrade_direct_when_current_version_unknown(
    get_kubernetes_version: mock.MagicMock,
    ensure_call: mock.MagicMock,
    wait_ready: mock.MagicMock,
):
    get_kubernetes_version.return_value = None
    wait_ready.side_effect = ensure_call.wait_ready

    microk8s.upgrade("1.36/stable")

    assert ensure_call.mock_calls == [
        mock.call(["snap", "refresh", "microk8s", "--channel", "1.36/stable"]),
        mock.call.wait_ready(),
    ]


@mock.patch("util.ensure_call")
@mock.patch("microk8s.get_kubernetes_version")
def test_microk8s_upgrade_blocks_downgrade(
    get_kubernetes_version: mock.MagicMock, ensure_call: mock.MagicMock
):
    get_kubernetes_version.return_value = "1.36.0"

    with pytest.raises(ValueError, match="cannot downgrade"):
        microk8s.upgrade("1.35/stable")

    ensure_call.assert_not_called()


def test_microk8s_channel_validation():
    assert charm_config.validate_channel("") == "1.35/stable"
    assert charm_config.validate_channel("latest/edge") == "latest/edge"
    assert charm_config.validate_channel("1.28/stable") == "1.28/stable"
    assert charm_config.validate_channel("1.35") == "1.35/stable"
    assert charm_config.validate_channel("1.36/stable") == "1.36/stable"
    assert charm_config.validate_channel("1.38") == "1.38/stable"

    with pytest.raises(ValueError, match="channel must be one of"):
        charm_config.validate_channel("1.27/stable")


@mock.patch("util.ensure_call")
def test_microk8s_uninstall(ensure_call: mock.MagicMock):
    microk8s.uninstall()
    ensure_call.assert_called_once_with(["snap", "remove", "microk8s", "--purge"])


STATUS = mock.call(["microk8s", "status", "--wait-ready", "--timeout=5"], capture_output=True)
IS_ACTIVE = mock.call(
    ["systemctl", "is-active", "snap.microk8s.daemon-kubelite"], check=False, capture_output=True
)
START = mock.call(["snap", "start", "microk8s.daemon-kubelite"], check=False)


@mock.patch("util.run")
def test_microk8s_wait_ready(run: mock.MagicMock):
    microk8s.wait_ready(timeout=5)
    assert run.mock_calls == [STATUS]


@pytest.mark.parametrize(
    "state, start",
    [(b"inactive\n", [START]), (b"active\n", []), (b"activating\n", []), (b"failed\n", [START])],
)
@mock.patch("time.sleep")
@mock.patch("util.run")
def test_microk8s_wait_ready_starts_stopped_kubelite(
    run: mock.MagicMock, sleep: mock.MagicMock, state: bytes, start: list
):
    error = subprocess.CalledProcessError(1, "microk8s status")
    is_active = mock.MagicMock(stdout=state)
    run.side_effect = [error, is_active, *[None for _ in start], None]

    microk8s.wait_ready(timeout=5)
    assert run.mock_calls == [STATUS, IS_ACTIVE, *start, STATUS]


@mock.patch("microk8s.snap_data_dir")
@mock.patch("util.ensure_call")
def test_microk8s_remove_locked_feature_gates(
    ensure_call: mock.MagicMock, snap_data_dir: mock.MagicMock, tmp_path: Path
):
    snap_data_dir.return_value = tmp_path
    args_dir = tmp_path / "args"
    args_dir.mkdir()
    kube_apiserver = args_dir / "kube-apiserver"
    kube_apiserver.write_text(
        "--authorization-mode=Node,RBAC\n"
        "--feature-gates=FeatureA=true, WatchList=false,FeatureB=false\n"
        "--feature-gates=WatchList=false\n"
    )

    microk8s.remove_locked_feature_gates("1.38/stable")

    assert kube_apiserver.read_text() == (
        "--authorization-mode=Node,RBAC\n" "--feature-gates=FeatureA=true,FeatureB=false\n"
    )
    ensure_call.assert_called_once_with(["snap", "restart", "microk8s.daemon-kubelite"])


@mock.patch("microk8s.snap_data_dir")
@mock.patch("util.ensure_call")
def test_microk8s_remove_locked_feature_gates_unchanged(
    ensure_call: mock.MagicMock, snap_data_dir: mock.MagicMock, tmp_path: Path
):
    snap_data_dir.return_value = tmp_path
    args_dir = tmp_path / "args"
    args_dir.mkdir()
    kube_apiserver = args_dir / "kube-apiserver"
    contents = "--feature-gates=WatchList=true\n"
    kube_apiserver.write_text(contents)

    microk8s.remove_locked_feature_gates()

    assert kube_apiserver.read_text() == contents
    ensure_call.assert_not_called()

    kube_apiserver.write_text("--feature-gates=WatchList=false\n")
    microk8s.remove_locked_feature_gates("1.37/stable")
    assert kube_apiserver.read_text() == "--feature-gates=WatchList=false\n"
    ensure_call.assert_not_called()


@mock.patch("util.ensure_call")
def test_microk8s_remove_node(ensure_call: mock.MagicMock):
    microk8s.remove_node("node-1")
    ensure_call.assert_called_once_with(["microk8s", "remove-node", "node-1", "--force"])


@mock.patch("util.ensure_call")
def test_microk8s_join(ensure_call: mock.MagicMock):
    join_url = "10.10.10.10:25000/01010101010101010101010101010101"

    microk8s.join(join_url, False)
    ensure_call.assert_called_once_with(["microk8s", "join", join_url])
    ensure_call.reset_mock()

    microk8s.join(join_url, True)
    ensure_call.assert_called_once_with(["microk8s", "join", join_url, "--worker"])


@mock.patch("util.ensure_call")
@mock.patch("os.urandom")
def test_microk8s_add_node(urandom: mock.MagicMock, ensure_call: mock.MagicMock):
    urandom.return_value = b"\x01" * 16

    token = microk8s.add_node()
    assert token == "01010101010101010101010101010101"
    urandom.assert_called_once_with(16)
    ensure_call.assert_called_once_with(
        ["microk8s", "add-node", "--token", token, "--token-ttl", "7200"]
    )


STATUS_MESSAGES = {
    "NOT_READY_STATUS": """
{
    "lastHeartbeatTime": "2023-05-12T05:54:05Z",
    "lastTransitionTime": "2023-05-12T05:54:05Z",
    "message": "[container runtime network not ready: NetworkReady=false reason:NetworkPluginNotReady message:Network plugin returns error: cni plugin not initialized, CSINode is not yet initialized]",
    "reason": "KubeletNotReady",
    "status": "False",
    "type": "Ready"
}
""",  # noqa
    "READY_STATUS": """
{
    "lastHeartbeatTime": "2023-05-12T05:54:22Z",
    "lastTransitionTime": "2023-05-12T05:54:22Z",
    "message": "kubelet is posting ready status. AppArmor enabled",
    "reason": "KubeletReady",
    "status": "True",
    "type": "Ready"
}
""",
    "INVALID_STATUS": """not a json message""",
}


@mock.patch("util.run")
@pytest.mark.parametrize(
    "message, expect_status",
    [
        ("READY_STATUS", ActiveStatus("node is ready")),
        ("NOT_READY_STATUS", WaitingStatus("node is not ready: KubeletNotReady")),
        ("INVALID_STATUS", MaintenanceStatus("waiting for node")),
    ],
)
def test_microk8s_get_unit_status(run: mock.MagicMock, message: str, expect_status):
    run.return_value.stdout = STATUS_MESSAGES[message].encode()

    status = microk8s.get_unit_status("node-1")
    run.assert_called_once_with(
        [
            "/snap/microk8s/current/kubectl",
            "--kubeconfig=/var/snap/microk8s/current/credentials/kubelet.config",
            "get",
            "node",
            "node-1",
            "-o",
            "jsonpath={.status.conditions[?(@.type=='Ready')]}",
        ],
        capture_output=True,
    )
    assert status == expect_status


@mock.patch("microk8s.snap_data_dir", autospec=True)
@mock.patch("util.ensure_file", autospec=True)
@mock.patch("util.ensure_block", autospec=True)
@mock.patch("util.ensure_call", autospec=True)
@pytest.mark.parametrize("changed", (True, False))
@pytest.mark.parametrize("containerd_env_contents", ("", "ulimit -n 1000"))
def test_microk8s_set_containerd_proxy_options(
    ensure_call: mock.MagicMock,
    ensure_block: mock.MagicMock,
    ensure_file: mock.MagicMock,
    snap_data_dir: mock.MagicMock,
    changed: bool,
    containerd_env_contents: str,
    tmp_path: Path,
    caplog,
):
    caplog.set_level("DEBUG")
    ensure_file.return_value = changed
    snap_data_dir.return_value = tmp_path

    # initial contents
    (tmp_path / "args").mkdir()
    (tmp_path / "args" / "containerd-env").write_text(containerd_env_contents)

    # no change when empty
    microk8s.set_containerd_proxy_options("", "", "")
    ensure_file.assert_not_called()
    ensure_block.assert_not_called()
    ensure_call.assert_not_called()

    # change config and restart service if something changed
    http_proxy, https_proxy = "http://user:fakepw@fake1", "http://user:fakepw@fake2"
    microk8s.set_containerd_proxy_options(http_proxy, https_proxy, "no-proxy")
    assert "Set containerd http proxy configuration" in caplog.text
    assert "fakepw" not in caplog.text
    ensure_block.assert_called_once_with(
        containerd_env_contents,
        f"http_proxy={http_proxy}\nhttps_proxy={https_proxy}\nno_proxy=no-proxy",
        "# {mark} managed by microk8s charm",
    )
    ensure_file.assert_called_once_with(
        tmp_path / "args" / "containerd-env", ensure_block.return_value, 0o600, 0, 0
    )
    if changed:
        ensure_call.assert_called_once_with(["snap", "restart", "microk8s.daemon-containerd"])
    else:
        ensure_call.assert_not_called()


@mock.patch("microk8s.snap_data_dir")
@mock.patch("os.chown")
@mock.patch("os.chmod")
def test_microk8s_disable_cert_reissue(
    chmod: mock.MagicMock, chown: mock.MagicMock, snap_data_dir: mock.MagicMock, tmp_path: Path
):
    snap_data_dir.return_value = tmp_path

    # disable cert reissue, ensure lock file exists
    microk8s.disable_cert_reissue()
    chown.assert_called_once_with(tmp_path / "var" / "lock" / "no-cert-reissue", 0, 0)
    chmod.assert_called_once_with(tmp_path / "var" / "lock" / "no-cert-reissue", 0o600)
    assert (tmp_path / "var" / "lock" / "no-cert-reissue").exists()

    microk8s.disable_cert_reissue()
    assert (tmp_path / "var" / "lock" / "no-cert-reissue").exists()


@mock.patch("microk8s.snap_data_dir", autospec=True)
@mock.patch("util.ensure_file", autospec=True)
@mock.patch("util.ensure_block", autospec=True)
@mock.patch("util.ensure_snap_service_call", autospec=True)
@mock.patch("ops_helpers.get_unit_public_address", autospec=True)
@pytest.mark.parametrize("changed", (True, False))
def test_microk8s_configure_extra_sans(
    get_unit_public_address: mock.MagicMock,
    ensure_snap_service_call: mock.MagicMock,
    ensure_block: mock.MagicMock,
    ensure_file: mock.MagicMock,
    snap_data_dir: mock.MagicMock,
    changed: bool,
    tmp_path: Path,
):
    ensure_file.return_value = changed
    snap_data_dir.return_value = tmp_path
    get_unit_public_address.return_value = "2.2.2.2"

    # no change when empty
    microk8s.configure_extra_sans([])
    ensure_file.assert_not_called()
    ensure_block.assert_not_called()
    ensure_snap_service_call.assert_not_called()
    get_unit_public_address.assert_not_called()

    # change config and restart service if something changed
    microk8s.configure_extra_sans("1.1.1.1,k8s.local")

    get_unit_public_address.assert_not_called()
    ensure_block.assert_called_once_with(
        "",
        "[ alt_names ]\nIP.1000 = 1.1.1.1\nDNS.1001 = k8s.local",
        "# {mark} managed by microk8s charm",
    )
    ensure_file.assert_called_once_with(
        tmp_path / "certs" / "csr.conf.template", ensure_block.return_value, 0o600, 0, 0
    )
    if changed:
        ensure_snap_service_call.assert_called_once_with(
            ["microk8s", "refresh-certs", "-e", "server.crt"]
        )
    else:
        ensure_snap_service_call.assert_not_called()

    ensure_block.reset_mock()

    # change config and pass unit public address
    microk8s.configure_extra_sans("1.1.1.1,k8s.local,%UNIT_PUBLIC_ADDRESS%")

    get_unit_public_address.assert_called_once_with()
    ensure_block.assert_called_once_with(
        "",
        "[ alt_names ]\nIP.1000 = 1.1.1.1\nDNS.1001 = k8s.local\nIP.1002 = 2.2.2.2",
        "# {mark} managed by microk8s charm",
    )


@mock.patch("util.ensure_call")
def test_microk8s_apply_launch_configuration(ensure_call: mock.MagicMock):
    microk8s.apply_launch_configuration({"key": "value"})

    ensure_call.assert_called_once_with(
        [
            "snap",
            "run",
            "--shell",
            "microk8s.daemon-cluster-agent",
            "-c",
            "/snap/microk8s/current/bin/cluster-agent init --config-file -",
        ],
        input=b'{"version": "0.1.0", "key": "value"}',
    )


@pytest.mark.parametrize(
    "status, enable, expect_calls",
    [
        ("enabled", True, []),
        ("disabled", False, []),
        ("enabled", False, [mock.call(["microk8s", "disable", "hostpath-storage"], input=b"n")]),
        ("disabled", True, [mock.call(["microk8s", "enable", "hostpath-storage"])]),
    ],
)
@mock.patch("util.ensure_call")
def test_microk8s_configure_hostpath_storage(
    ensure_call: mock.MagicMock, status: str, enable: bool, expect_calls: list
):
    ensure_call.return_value.stdout = status.encode()

    microk8s.configure_hostpath_storage(enable)

    assert ensure_call.mock_calls == [
        mock.call(["microk8s", "status", "-a", "hostpath-storage"], capture_output=True),
        *expect_calls,
    ]


@pytest.mark.parametrize("enable,method", [(True, "Node,RBAC"), (False, "AlwaysAllow")])
@mock.patch("microk8s.apply_launch_configuration")
def test_microk8s_configure_rbac(
    apply_launch_configuration: mock.MagicMock, enable: bool, method: str
):
    microk8s.configure_rbac(enable)
    apply_launch_configuration.assert_called_once_with(
        {"extraKubeAPIServerArgs": {"--authorization-mode": method}}
    )


@mock.patch("util.ensure_call", autospec=True)
@mock.patch("util.ensure_file", autospec=True)
def test_microk8s_write_local_kubeconfig(ensure_file: mock.MagicMock, ensure_call: mock.MagicMock):
    microk8s.write_local_kubeconfig()

    ensure_call.assert_called_once_with(["microk8s", "config"], capture_output=True)
    ensure_file.assert_called_once_with(
        Path("/root/.kube/config"), ensure_call.return_value.stdout.decode.return_value, 0o600, 0, 0
    )


@mock.patch("microk8s.apply_launch_configuration")
def test_microk8s_configure_dns(apply_launch_configuration: mock.MagicMock):
    microk8s.configure_dns("fakeip", "fakedomain")

    apply_launch_configuration.assert_called_once_with(
        {"extraKubeletArgs": {"--cluster-dns": "fakeip", "--cluster-domain": "fakedomain"}}
    )


@mock.patch("util.run")
def test_microk8s_get_kubernetes_version(run: mock.MagicMock):
    # parse output
    run.return_value.stdout = b"microk8s 1.28.1 revision 4217\n"
    version = microk8s.get_kubernetes_version()
    run.assert_called_once_with(["microk8s", "version"], capture_output=True)
    assert version == "1.28.1"

    # parse output (drop v prefix)
    run.return_value.stdout = b"microk8s v1.28.1 revision 4217\n"
    version = microk8s.get_kubernetes_version()
    assert version == "1.28.1"

    # invalid output
    run.return_value.stdout = b"somethingwithoutspaces"
    version = microk8s.get_kubernetes_version()
    assert version is None

    # exception
    run.side_effect = subprocess.CalledProcessError(returncode=1, cmd="microk8s version")
    version = microk8s.get_kubernetes_version()
    assert version is None
