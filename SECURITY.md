# Security policy

This policy covers the `microk8s-ng` charm: the code in this repository and the charm published on [Charmhub](https://charmhub.io/microk8s-ng). The charm is maintained by a third party, not by Canonical.

## Supported versions

| Version | Security fixes |
| --- | --- |
| Latest charm revision in `latest/edge` | Yes |
| Older charm revisions | No, use `juju refresh` to get the latest revision |

`latest/edge` is currently the only channel that the charm is published to. This table will be updated when there is a stable release.

The charm installs the MicroK8s snap, which gets its own security updates. The charm still accepts MicroK8s versions that [Kubernetes no longer supports](https://kubernetes.io/releases/). Those versions do not get security fixes, so use a supported version in the `channel` option.

## Reporting a vulnerability

**Do not open a public issue or pull request for a vulnerability.**

[Report it privately on GitHub](https://github.com/jblesener/charm-microk8s/security/advisories/new). Please include:

- the charm revision, MicroK8s version, Juju version and cloud
- what an attacker could do, and what access they need
- steps to reproduce the problem
- a suggested fix, if you have one

We will use the private report to discuss the problem with you, agree on when to publish it, and credit you if you wish. Fixes are published as a new charm revision, with a GitHub security advisory.

Report vulnerabilities in other components to their own projects:

- [MicroK8s](https://github.com/canonical/microk8s/security)
- [Kubernetes](https://kubernetes.io/docs/reference/issues-security/security/)
- [Juju](https://github.com/juju/juju/security)

## Running the charm securely

- **RBAC is off by default.** Without it, any valid Kubernetes credential has full access to the cluster. Turn it on with `juju config microk8s rbac=true`.
- **Limit who can reach the Kubernetes API.** The charm opens port 16443, and `juju expose` makes it reachable from outside the model on clouds where Juju manages the firewall.
- **Protect the kubeconfig.** The output of `microk8s config` and the file `/root/.kube/config` on control plane units give administrator access to the cluster.
- **Limit access to the Juju model.** Anyone who can read the model configuration can read the registry credentials in `containerd_custom_registries`. Relation data holds the tokens that nodes use to join the cluster.
- **Check logs before you share them.** The charm logs its proxy settings, including any password in the proxy URL. With debug logging on, it also logs the commands that it runs, including join tokens.
- **LXD containers are less isolated.** On LXD, the charm uses a [profile](lxd-profile.yaml) that makes its containers privileged. Use virtual or physical machines for workloads that you do not trust.
