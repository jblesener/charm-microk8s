#
# Copyright 2023 Canonical, Ltd.
#
import logging
import subprocess

import util

LOG = logging.getLogger(__name__)


def get_unit_public_address():
    """return the public unit address, as reported by Juju"""
    try:
        # Juju adds the directory of its hook tools to PATH, it is different for each unit
        p = util.run(["unit-get", "public-address"], capture_output=True)
        return p.stdout.decode().strip()
    except subprocess.CalledProcessError:
        LOG.exception("failed to retrieve public unit address")
        return "127.0.0.1"
