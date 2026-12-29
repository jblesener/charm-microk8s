#
# Copyright 2023 Canonical, Ltd.
#
import logging
import os
import re
import shlex
import subprocess
import time
from pathlib import Path
from typing import List, Union

LOG = logging.getLogger(__name__)

# absolute paths of the programs that the charm runs as root, so that they do not depend on PATH
EXECUTABLES = {
    "apt-get": "/usr/bin/apt-get",
    "microk8s": "/snap/bin/microk8s",
    "openssl": "/usr/bin/openssl",
    "snap": "/usr/bin/snap",
    "systemctl": "/usr/bin/systemctl",
}


def _join_secrets(cmd: List[str]) -> List[str]:
    """return the cluster join tokens in the arguments of a command"""
    secrets = []
    for previous, arg in zip(cmd, cmd[1:]):
        if previous == "--token":
            secrets.append(arg)
        elif previous == "join":
            # host:port/token or host:port/token/fingerprint
            secrets.extend(arg.split("/")[1:])

    return [secret for secret in secrets if secret]


def _redact(text: Union[str, bytes, None], secrets: List[str]) -> Union[str, bytes, None]:
    """return a copy of text without the secrets, and without credentials in URLs"""
    if not text:
        return text
    if isinstance(text, bytes):
        return _redact(text.decode(errors="surrogateescape"), secrets).encode(
            errors="surrogateescape"
        )

    for secret in secrets:
        text = text.replace(secret, "[redacted]")
    return re.sub(r"://[^/\s]+@", "://[redacted]@", text)


def _printable(output: Union[str, bytes, None]) -> str:
    """return the output of a command as text that juju-log accepts"""
    if isinstance(output, bytes):
        output = output.decode(errors="replace")
    return (output or "").replace("\0", "").strip()


def run(cmd: List[str], **kwargs) -> subprocess.CompletedProcess:
    """log and run command. secrets are removed from the logs and from any exception. the input and
    the environment are never logged, and neither is stdout if the caller captures the output"""
    check = kwargs.pop("check", True)
    log_output = not kwargs.keys() & {"capture_output", "stdout", "stderr"}
    if log_output:
        kwargs["capture_output"] = True

    secrets = _join_secrets(cmd)
    cmd = [EXECUTABLES.get(cmd[0], cmd[0]), *cmd[1:]]
    safe_cmd = [_redact(arg, secrets) for arg in cmd]
    safe_cmd_str = shlex.join(safe_cmd)

    LOG.debug("Execute: %s", safe_cmd_str)
    timeout = None
    try:
        p = subprocess.run(cmd, check=False, **kwargs)
        returncode, stdout, stderr = p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as e:
        timeout = e.timeout
        returncode, stdout, stderr = None, e.stdout, e.stderr

    stdout, stderr = _redact(stdout, secrets), _redact(stderr, secrets)

    # same levels that Juju uses for the output of a hook
    if log_output and stdout:
        LOG.debug("Output of %s: %s", safe_cmd_str, _printable(stdout))
    if returncode:
        LOG.warning(
            "Command %s failed (return code %d): %s", safe_cmd_str, returncode, _printable(stderr)
        )
    elif log_output and stderr:
        LOG.warning("Error output of %s: %s", safe_cmd_str, _printable(stderr))

    # do not raise the exceptions of subprocess.run, because they contain the original command
    if timeout is not None:
        raise subprocess.TimeoutExpired(safe_cmd, timeout, stdout, stderr)
    if check and returncode:
        raise subprocess.CalledProcessError(returncode, safe_cmd, stdout, stderr)

    return p


def install_required_packages():
    """install useful apt packages for microk8s"""

    # FIXME(neoaggelos): these are only really required for OpenEBS. Perhaps we can skip them
    packages = ["nfs-common", "open-iscsi"]

    try:
        packages.append(f"linux-modules-extra-{os.uname().release}")
    except OSError:
        LOG.warning("unknown kernel version, will not install extra modules", exc_info=1)

    LOG.info("Installing required packages %s", packages)

    for package in packages:
        try:
            LOG.info("Installing package %s", package)
            run(["apt-get", "install", "--yes", package])
        except subprocess.CalledProcessError:
            LOG.warning("failed to install package %s, charm may misbehave", package, exc_info=1)


def is_unprivileged_container() -> bool:
    """return True if root on this machine is not root on its host. MicroK8s cannot run like that"""
    try:
        # each line has the first ID in the container, the first ID on the host, and the length
        _, host_uid, _ = Path("/proc/self/uid_map").read_text().split(maxsplit=2)
        return int(host_uid) != 0
    except (OSError, ValueError):
        LOG.warning("could not read the user ID mapping of the machine", exc_info=1)
        return False


def ensure_file(
    file: Path, data: str, permissions: int = None, uid: int = None, gid: int = None
) -> bool:
    """ensure file with specific contents, owner:group and permissions exists on disk.
    returns `True` if file contents have changed"""

    # ensure directory exists
    file.parent.mkdir(parents=True, exist_ok=True)

    changed = False
    if not file.exists() or file.read_text() != data:
        file.write_text(data)
        changed = True

    if permissions is not None:
        os.chmod(file, permissions)

    if uid is not None and gid is not None:
        os.chown(file, uid, gid)

    return changed


def ensure_block(data: str, block: str, block_marker: str) -> str:
    """return a copy of data and ensure that it contains `block`, surrounded by the specified
    `block_marker`. `block_marker` can contain `{mark}`, which is replaced with begin and end
    """

    if block_marker:
        marker_begin = "\n" + block_marker.replace("{mark}", "begin") + "\n"
        marker_end = "\n" + block_marker.replace("{mark}", "end") + "\n"
    else:
        marker_begin, marker_end = "\n", "\n"

    begin_index = data.rfind(marker_begin)
    end_index = data.find(marker_end, begin_index + 1)

    if begin_index == -1 or end_index == -1:
        return f"{data}{marker_begin}{block}{marker_end}"

    return f"{data[:begin_index]}{marker_begin}{block}{data[end_index:]}"


def _ensure_func(
    f: callable, args: list, kwargs: dict, retry_on, max_retries: int = 10, backoff: int = 2
):
    """run a function until it does not raise one of the exceptions from retry_on"""
    for idx in range(max_retries - 1):
        try:
            return f(*args, **kwargs)
        except retry_on:
            LOG.warning("action not successful (try %d of %d)", idx + 1, max_retries, exc_info=1)
            time.sleep(backoff)

    # last time run unprotected and raise any exception
    return f(*args, **kwargs)


def ensure_call(*args, **kwargs) -> subprocess.CompletedProcess:
    """repeatedly run a command until it succeeds. any args are passed to subprocess.run"""
    return _ensure_func(run, args, kwargs, subprocess.CalledProcessError)


def _run_after_snap_services(*args, **kwargs) -> subprocess.CompletedProcess:
    """wait for pending snap service changes to finish, then run a command"""
    try:
        # the question mark means that it is not an error if there are no changes
        run(["snap", "watch", "--last=service-control?"], check=False, timeout=120)
    except subprocess.TimeoutExpired:
        LOG.warning("timed out waiting for snap service changes to finish")

    return run(*args, **kwargs)


def ensure_snap_service_call(*args, **kwargs) -> subprocess.CompletedProcess:
    """like `ensure_call`, for commands that restart snap services. these commands fail while snapd
    is still working on another service change, so wait for it to finish before each try"""
    return _ensure_func(_run_after_snap_services, args, kwargs, subprocess.CalledProcessError)


def charm_dir() -> Path:
    """return top-level directory of the charm source code"""
    return Path(__file__).absolute().parent.parent
