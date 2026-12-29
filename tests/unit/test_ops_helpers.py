#
# Copyright 2023 Canonical, Ltd.
#
import subprocess
from unittest import mock

import ops_helpers


@mock.patch("util.run")
def test_get_unit_public_address(run: mock.MagicMock):
    run.return_value.stdout = b"fakeaddr"

    assert ops_helpers.get_unit_public_address() == "fakeaddr"
    run.assert_called_once_with(["unit-get", "public-address"], capture_output=True)


@mock.patch("util.run")
def test_get_unit_public_address_exception(run: mock.MagicMock):
    run.side_effect = subprocess.CalledProcessError(1, "fakecmd")

    assert ops_helpers.get_unit_public_address() == "127.0.0.1"
