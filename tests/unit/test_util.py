#
# Copyright 2023 Canonical, Ltd.
#
import logging
import subprocess
from pathlib import Path
from unittest import mock

import pytest

import util


@mock.patch("os.uname")
@mock.patch("util.run")
def test_install_required_packages(run: mock.MagicMock, uname: mock.MagicMock):
    uname.return_value.release = "fakerelease"
    util.install_required_packages()

    assert run.mock_calls == [
        mock.call(["apt-get", "install", "--yes", "nfs-common"]),
        mock.call(["apt-get", "install", "--yes", "open-iscsi"]),
        mock.call(["apt-get", "install", "--yes", "linux-modules-extra-fakerelease"]),
    ]


@mock.patch("os.uname")
@mock.patch("util.run")
def test_install_required_packages_exceptions(run: mock.MagicMock, uname: mock.MagicMock):
    uname.side_effect = OSError("fake exception")
    run.side_effect = subprocess.CalledProcessError(1, "fake exception")

    util.install_required_packages()

    assert run.mock_calls == [
        mock.call(["apt-get", "install", "--yes", "nfs-common"]),
        mock.call(["apt-get", "install", "--yes", "open-iscsi"]),
    ]


@mock.patch("os.chown")
@mock.patch("os.chmod")
def test_ensure_file(chmod: mock.MagicMock, chown: mock.MagicMock, tmp_path: Path):
    # test create dir and then file
    changed = util.ensure_file(tmp_path / "a" / "b" / "file", "test", None, None, None)
    assert Path(tmp_path / "a" / "b").is_dir()
    assert Path(tmp_path / "a" / "b" / "file").read_text() == "test", "failed to write file"
    assert changed, "creating a file that does not exist previously should return True"
    chmod.assert_not_called()
    chown.assert_not_called()

    # test create file
    changed = util.ensure_file(tmp_path / "file", "faketext", 0o600, 0, 1000)
    assert Path(tmp_path / "file").read_text() == "faketext", "failed to write file"
    assert changed, "creating a file that does not exist previously should return True"
    chmod.assert_called_with(tmp_path / "file", 0o600)
    chown.assert_called_with(tmp_path / "file", 0, 1000)

    # test overwrite file with same contents
    changed = util.ensure_file(tmp_path / "file", "faketext", 0o600, 1000, 1001)
    assert Path(tmp_path / "file").read_text() == "faketext", "contents should not change"
    assert not changed, "file must not have changed"

    # test overwrite file with new contents
    changed = util.ensure_file(tmp_path / "file", "faketext2", 0o600, 1000, 1000)
    assert Path(tmp_path / "file").read_text() == "faketext2", "contents should change"
    assert changed, "file must have changed"

    # test chown and chmod file
    changed = util.ensure_file(tmp_path / "file", "faketext2", 0o600, 1000, 1001)
    assert Path(tmp_path / "file").read_text() == "faketext2", "contents should not change"
    assert not changed, "file has not changed if permissions change"
    chmod.assert_called_with(tmp_path / "file", 0o600)
    chown.assert_called_with(tmp_path / "file", 1000, 1001)


@pytest.mark.parametrize(
    "name, text, block, mark, expected",
    [
        (
            "add to end of file if missing",
            "l1\nl2",
            "myblock",
            "# {mark} block",
            "l1\nl2\n# begin block\nmyblock\n# end block\n",
        ),
        (
            "change existing block",
            "l1\n# begin\nl2\n# end\n",
            "l2\nl3",
            "# {mark}",
            "l1\n# begin\nl2\nl3\n# end\n",
        ),
        (
            "change existing block and preserve data afterwards",
            "l1\n# begin\nl2\n# end\nl4\nl5",
            "l2\nl3",
            "# {mark}",
            "l1\n# begin\nl2\nl3\n# end\nl4\nl5",
        ),
    ],
)
def test_ensure_block(name: str, text: str, block: str, mark: str, expected: list):
    _ = name
    assert util.ensure_block(text, block, mark) == expected


@mock.patch("time.sleep")
@mock.patch("subprocess.run")
def test_ensure_call(run: mock.MagicMock, sleep: mock.MagicMock):
    # first time fails, second time succeeds
    success = subprocess.CompletedProcess(["echo"], 0, b"", b"")
    run.side_effect = (subprocess.CompletedProcess(["echo"], 1, b"", b""), success)

    r = util.ensure_call(["echo"], env={"KEY": "VALUE"})
    assert r is success
    assert (
        run.mock_calls
        == [mock.call(["echo"], env={"KEY": "VALUE"}, capture_output=True, check=False)] * 2
    )
    sleep.assert_called_once_with(2)


TOKEN = "0123456789abcdef0123456789abcdef"
PROXY_PASSWORD = "fakeproxypassword"


@pytest.fixture
def fake_microk8s(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog):
    """run a script instead of MicroK8s. it prints its arguments and a proxy URL to stdout and
    stderr, and exits with the return code in the RC environment variable"""
    caplog.set_level(logging.DEBUG)
    script = tmp_path / "microk8s"
    script.write_text(
        "#!/bin/sh\ncat > /dev/null\n"
        f'echo "stdout $* http://user:{PROXY_PASSWORD}@proxy:3128"\n'
        f'echo "stderr $* http://user:{PROXY_PASSWORD}@proxy:3128" >&2\n'
        "exit $RC\n"
    )
    script.chmod(0o755)
    monkeypatch.setitem(util.EXECUTABLES, "microk8s", script.as_posix())
    monkeypatch.setattr("time.sleep", lambda _: None)


@pytest.mark.parametrize("returncode", [0, 3])
@pytest.mark.parametrize(
    "cmd",
    [
        ["microk8s", "join", f"10.0.0.1:25000/{TOKEN}"],
        ["microk8s", "join", f"10.0.0.1:25000/{TOKEN}/fakefingerprint", "--worker"],
        ["microk8s", "add-node", "--token", TOKEN, "--token-ttl", "7200"],
    ],
)
def test_run_does_not_log_secrets(fake_microk8s, caplog, cmd: list, returncode: int):
    kwargs = {
        "input": b"fakeinput",
        "env": {"RC": str(returncode), "KEY": "fakeenv", "PATH": "/usr/bin:/bin"},
    }

    if returncode:
        with pytest.raises(subprocess.CalledProcessError) as exc_info:
            util.ensure_call(cmd, **kwargs)
        # like an exception that a hook does not catch
        logging.getLogger().error("uncaught", exc_info=exc_info.value)
        assert TOKEN not in repr(exc_info.value)
        assert exc_info.value.returncode == returncode
        assert "Traceback" in caplog.text
        assert "failed (return code 3): stderr" in caplog.text
    else:
        # the caller still gets the original output
        assert TOKEN.encode() in util.ensure_call(cmd, **kwargs).stdout

    # operators can still see the output
    assert "stdout" in caplog.text
    assert "stderr" in caplog.text
    assert "10.0.0.1:25000/[redacted]" in caplog.text or "--token '[redacted]'" in caplog.text
    for secret in (TOKEN, PROXY_PASSWORD, "fakeinput", "fakeenv"):
        assert secret not in caplog.text


@pytest.mark.parametrize("returncode", [0, 3])
def test_run_does_not_log_captured_stdout(fake_microk8s, caplog, returncode: int):
    p = util.run(
        ["microk8s", "config"], capture_output=True, check=False, env={"RC": str(returncode)}
    )
    assert p.returncode == returncode
    assert p.stdout.startswith(b"stdout config")
    assert "stdout" not in caplog.text
    # a failure is always logged, with the error output
    assert ("failed (return code 3): stderr config" in caplog.text) is bool(returncode)


def test_run_timeout(caplog):
    caplog.set_level(logging.DEBUG)
    with pytest.raises(subprocess.TimeoutExpired) as exc_info:
        util.run(["sh", "-c", "echo partial; exec sleep 10", "join", f"host/{TOKEN}"], timeout=0.5)

    logging.getLogger().error("uncaught", exc_info=exc_info.value)
    assert "partial" in caplog.text
    assert "timed out after 0.5 seconds" in caplog.text
    assert TOKEN not in caplog.text


def test_run_output_text(caplog):
    caplog.set_level(logging.DEBUG)
    # juju-log does not accept null characters
    p = util.run(["printf", r"a\0b\377"])
    assert p.stdout == b"a\0b\xff"
    assert "ab\ufffd" in caplog.text

    assert util.run(["printf", "text"], text=True).stdout == "text"


@mock.patch("subprocess.run")
def test_run_absolute_paths(run: mock.MagicMock):
    run.return_value = subprocess.CompletedProcess([], 0, b"", b"")
    for name, path in (
        ("apt-get", "/usr/bin/apt-get"),
        ("microk8s", "/snap/bin/microk8s"),
        ("openssl", "/usr/bin/openssl"),
        ("snap", "/usr/bin/snap"),
        ("/snap/microk8s/current/kubectl", "/snap/microk8s/current/kubectl"),
    ):
        util.run([name, "arg"])
        assert run.call_args.args == ([path, "arg"],)


@mock.patch("time.sleep")
def test_ensure_func(sleep: mock.MagicMock):
    m = mock.MagicMock()

    args = [1, 2, 3]
    kwargs = {"key": "value"}

    # other exceptions are raised
    m.side_effect = ValueError("some error")
    with pytest.raises(ValueError):
        util._ensure_func(m, args, kwargs, retry_on=KeyError, backoff=20)

    m.assert_called_once_with(*args, **kwargs)
    sleep.assert_not_called()

    # eventually succeeds (side effect raises 5 exceptions, then succeeds)
    m.reset_mock()
    m.side_effect = [ValueError("some error")] * 5 + ["retval"]
    r = util._ensure_func(m, args, kwargs, retry_on=ValueError, backoff=20)
    assert m.mock_calls == [mock.call(*args, **kwargs)] * 6
    assert sleep.mock_calls == [mock.call(20)] * 5
    assert r == "retval"

    # exception is raised after max_retries
    sleep.reset_mock()
    m.reset_mock()
    m.side_effect = [ValueError("some error")] * 5
    with pytest.raises(ValueError):
        util._ensure_func(m, args, kwargs, retry_on=ValueError, max_retries=3, backoff=20)

    assert m.mock_calls == [mock.call(*args, **kwargs)] * 3
    assert sleep.mock_calls == [mock.call(20)] * 2


def test_charm_dir():
    assert (util.charm_dir() / "metadata.yaml").exists()
    assert (util.charm_dir() / "src" / "charm.py").exists()


@mock.patch("time.sleep")
@mock.patch("util.run")
def test_ensure_snap_service_call(run: mock.MagicMock, sleep: mock.MagicMock):
    watch = mock.call(["snap", "watch", "--last=service-control?"], check=False, timeout=120)

    # waits for snap service changes before each try
    run.side_effect = [None, subprocess.CalledProcessError(4, "cmd"), None, "result"]
    assert util.ensure_snap_service_call(["echo"], input=b"n") == "result"
    assert run.mock_calls == [watch, mock.call(["echo"], input=b"n")] * 2
    sleep.assert_called_once_with(2)

    # still runs the command if snap service changes take too long
    run.reset_mock()
    run.side_effect = [subprocess.TimeoutExpired("snap", 120), "result"]
    assert util.ensure_snap_service_call(["echo"]) == "result"
    assert run.mock_calls == [watch, mock.call(["echo"])]


@pytest.mark.parametrize(
    "uid_map, expected",
    [
        ("         0          0 4294967295\n", False),
        ("         0    1000000 1000000000\n", True),
        ("         0    1000000      65536\n     65536    2000000      65536\n", True),
        ("", False),
    ],
)
def test_is_unprivileged_container(uid_map: str, expected: bool):
    with mock.patch("pathlib.Path.read_text", autospec=True, return_value=uid_map):
        assert util.is_unprivileged_container() is expected

    with mock.patch("pathlib.Path.read_text", autospec=True, side_effect=OSError):
        assert util.is_unprivileged_container() is False
