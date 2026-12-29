# MicroK8s-NG

`microk8s-ng` is a [Juju](https://canonical.com/juju) charm that deploys and manages [MicroK8s](https://canonical.com/microk8s), a small, single-package Kubernetes. It installs MicroK8s on each machine, forms a cluster, adds and removes nodes as you scale, and connects the cluster to other charms.

This is a third-party fork of Canonical's [`microk8s` charm](https://github.com/canonical/charm-microk8s), which is no longer developed. It adds support for newer MicroK8s versions, as a medium-term bridge for people who have not yet moved to the newer [`k8s` charm](https://charmhub.io/k8s).

New to the charm? Follow the [tutorial](docs/tutorial.md) to build a small cluster on your own machine.

## Usage

This charm deploys and manages a MicroK8s cluster. It can handle scaling up and down.

**Minimum Requirements**: 1 vCPU and 2GB RAM.

**Recommended Requirements**: 2 vCPUs and 4GB RAM, 20GB disk.

Make sure to account for extra requirements depending on the workload you are planning to deploy.

**Juju 4 on LXD**: MicroK8s does not install in LXD containers with Juju 4.1.0, because that version does not apply the LXD profile of the charm. Use Juju 3.6 to deploy on LXD.

The charm is only published to the `edge` channel for now, so `--channel edge` is required:

```bash
juju deploy microk8s-ng microk8s --channel edge --constraints 'cores=2 mem=4G root-disk=20G'
```

The last `microk8s` before the options is the name of the application. The examples below use it.

To choose the MicroK8s version, set the `channel` option. This is the channel of the MicroK8s snap, not of the charm:

```bash
juju deploy microk8s-ng microk8s --channel edge --constraints 'cores=2 mem=4G root-disk=20G' --config channel=1.35/stable
```

### Control plane and worker nodes

By default, every unit is a control plane node that also runs workloads. The units form one cluster by themselves. Use at least three of them for high availability:

```bash
juju add-unit microk8s -n 2
```

Worker nodes only run workloads. Deploy them as a second application with `role=worker`, then integrate it with the control plane. Workers wait in `waiting` status until you do:

```bash
juju deploy microk8s-ng microk8s-worker --channel edge --constraints 'cores=2 mem=4G root-disk=20G' --config role=worker
juju integrate microk8s:workers microk8s-worker:control-plane
```

To add or remove nodes later, use `juju add-unit` and `juju remove-unit`.

### Access the cluster

Run `kubectl` on a control plane unit:

```bash
juju exec --unit microk8s/leader -- microk8s kubectl get nodes
```

Or get a kubeconfig file to use from another machine that can reach the units. Keep it safe, as it gives administrator access:

```bash
juju expose microk8s
(umask 077; juju exec --unit microk8s/leader -- microk8s config > microk8s.kubeconfig)
kubectl --kubeconfig microk8s.kubeconfig get nodes
```

## Configuration

Set options with `juju config microk8s <option>=<value>`. See `config` in [charmcraft.yaml](charmcraft.yaml) for the full descriptions.

| Option | Default | Description | Applies to |
| --- | --- | --- | --- |
| `role` | `""` | `""` or `control-plane` for control plane nodes, `worker` for workers. Cannot change after deployment | All |
| `channel` | `1.35/stable` | MicroK8s snap channel: `latest/edge`, or `1.28/stable` to `1.38/stable` | All |
| `containerd_http_proxy`, `containerd_https_proxy`, `containerd_no_proxy` | `""` | Proxy settings for pulling images | All |
| `containerd_custom_registries` | `[]` | JSON list of image registries, with credentials and certificates | All |
| `hostpath_storage` | `false` | Enable the MicroK8s hostpath storage provisioner | Control plane |
| `rbac` | `false` | Enable role-based access control | Control plane |
| `extra_sans` | `%UNIT_PUBLIC_ADDRESS%` | Extra addresses and names for the API server certificate | Control plane |
| `automatic_certificate_reissue` | `true` | Set to `false` to stop MicroK8s from renewing certificates when the address of the machine changes. Ignored on clusters with more than one node | Control plane |

MicroK8s installs only if the snap store has a release in the channel that you choose. Check with `snap info microk8s`.

### Upgrade MicroK8s

Changing `channel` on a running application does not upgrade MicroK8s right away. The charm applies it the next time that the charm itself is refreshed to a different revision:

```bash
juju config microk8s channel=1.36/stable
juju refresh microk8s
```

The charm goes through each Kubernetes minor version in turn. It cannot downgrade. If there is no newer charm revision, `juju refresh` does nothing and MicroK8s stays on its current version.

Upgrade the control plane before the workers, and back up your data first.

## Integrations

| Endpoint | Interface | Use it to |
| --- | --- | --- |
| `workers` | `microk8s-info` | Add worker nodes. Integrate it with `control-plane` on the worker application |
| `control-plane` | `microk8s-info` | Join a worker application to a control plane. Integrate it with `workers` |
| `cos-agent` | `cos_agent` | Send metrics, alert rules and dashboards to the [Canonical Observability Stack](docs/observability.md) through `grafana-agent`. Control plane only |
| `dns` | `kube-dns` | Use the `coredns` charm for cluster DNS |
| `kubernetes-info` | `kubernetes-info` | Tell charms such as `ceph-csi` where MicroK8s keeps its kubelet and CNI files. Control plane only |

### DNS

MicroK8s comes with its own CoreDNS, so you only need the `dns` endpoint if you want to manage CoreDNS with Juju. The two conflict, so remove the CoreDNS of MicroK8s first. DNS in the cluster does not work until the last step is done:

```bash
juju exec --unit microk8s/leader -- microk8s kubectl delete -f /snap/microk8s/current/addons/core/addons/dns/coredns.yaml --ignore-not-found
```

Then [add the cluster to Juju](docs/observability.md#add-microk8s-to-juju-as-a-kubernetes-cloud), deploy `coredns` in a Kubernetes model, and integrate the two across models:

```bash
juju add-model dns k8s
juju deploy coredns --trust
juju offer coredns:dns-provider coredns

juju switch microk8s
juju consume admin/dns.coredns coredns
juju integrate microk8s:dns coredns
```

If you have workers, integrate them too: `juju integrate microk8s-worker:dns coredns`.

### Ceph storage

```bash
juju integrate microk8s:kubernetes-info ceph-csi:kubernetes-info
```

The automated tests of this charm do not cover this integration yet.

## Differences from plain MicroK8s

If you know MicroK8s from `snap install microk8s`, note that:

- Juju adds and removes nodes. Use `juju add-unit` and `juju remove-unit`, not `microk8s add-node`, `join`, `leave` or `remove-node`.
- The charm chooses the snap channel. Do not change it with `snap refresh`. Updates within the channel still install automatically.
- The charm sets the options above each time that it handles a configuration change, so it overwrites manual changes to the same settings. For example, use the `rbac` option and not `microk8s enable rbac`.
- The charm only manages the hostpath storage addon. You can enable other addons yourself with `microk8s enable` on a control plane unit, but the charm does not keep track of them.
- The charm adds the public address of each control plane unit to its API server certificate.

## Limitations

- There is no stable release yet, and only `amd64` machines are supported.
- MicroK8s does not install on LXD with Juju 4.1.0.
- On LXD, the charm may restart the container of a new unit once during the installation. See [LXD profile](docs/development.md#lxd-profile).
- `role` cannot change after deployment. The units are blocked until you change it back.
- MicroK8s is only upgraded when the charm is refreshed, and cannot be downgraded.
- The charm does not coordinate upgrades between units, so several nodes can restart at the same time.
- Clearing the proxy, registry or `extra_sans` options, or setting `automatic_certificate_reissue` back to `true`, does not undo the earlier setting on the machines.
- Workers do not send metrics to the observability stack.
- Hostpath storage keeps each volume on one node. Data is not replicated, and is lost with that node.

## More information

- [Documentation](docs/README.md)
- [Report a bug](https://github.com/jblesener/charm-microk8s/issues)
- [Report a vulnerability](SECURITY.md)
- [Contribute](CONTRIBUTING.md)
- [MicroK8s documentation](https://canonical.com/microk8s/docs)
