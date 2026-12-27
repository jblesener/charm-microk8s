# Contributing

Bug reports, fixes and documentation improvements are welcome.

- **Bugs and ideas**: [open an issue](https://github.com/jblesener/charm-microk8s/issues). For a bug, include the output of `juju status` and `juju debug-log --replay`. Remove passwords and tokens first.
- **Vulnerabilities**: do not open an issue. See [SECURITY.md](SECURITY.md).
- **Large changes**: open an issue to discuss them before you start.

This is a fork, and its changes are not sent to Canonical's `charm-microk8s`. Report problems in MicroK8s itself to [canonical/microk8s](https://github.com/canonical/microk8s/issues).

## Set up

You need Linux or macOS, Git, Python 3.10 and [tox](https://tox.wiki) 4. To run integration tests or build the charm, you also need the tools in the sections below.

```shell
git clone https://github.com/jblesener/charm-microk8s.git
cd charm-microk8s
tox devenv -e unit venv      # create a virtual environment for your editor
source venv/bin/activate
```

## Test

Run these before you open a pull request:

```shell
tox -e format      # format the code
tox -e lint        # check the style and spelling
tox -e unit        # run the unit tests
```

`tox` without options formats and lints the code, and runs the unit tests on each supported Python version that you have installed.

To run some of the unit tests, use pytest in the virtual environment from above:

```shell
PYTHONPATH=lib:src pytest tests/unit/test_util.py
```

### Integration tests

The integration tests deploy real clusters. They need Linux, LXD and a Juju 3.6 controller. Build the charm first, then for example:

```shell
export MK8S_CHARM=./microk8s-ng_ubuntu@22.04-amd64.charm MK8S_SERIES=jammy
tox -e integration-3 -- -k test_microk8s_cluster
```

This takes about 15 minutes. See [docs/development.md](docs/development.md#run-integration-tests) for the setup and more options.

## Build the charm

Install [Charmcraft](https://canonical.com/juju/docs/charmcraft/4/) and LXD 6. The Ubuntu 26.04 build does not work with LXD 5.0.

```shell
charmcraft pack
```

This creates one `.charm` file for each Ubuntu version. To build only one of them, use for example `charmcraft pack --platform ubuntu@22.04:amd64`.

## Propose a change

1. Fork the repository, and create a branch from `master`.
2. Make your change. Add or update unit tests, and update the documentation if the behaviour of the charm changes.
3. Run the checks above.
4. Open a pull request against `master`. Explain what it changes and why, and how you tested it.

Keep each pull request to one topic. Start commit messages with the type of change, such as `fix:`, `feat:`, `docs:`, `test:` or `ci:`.

GitHub Actions runs the lint, unit and integration tests on each pull request. Everything must pass, except the jobs for Juju 4, which are expected to fail on LXD for now.

Changes that reach `master` are published to the `latest/edge` channel on Charmhub after the tests pass.

## Licence

The charm is under the [Apache License 2.0](LICENSE). By contributing, you agree that your contribution is under the same licence.
