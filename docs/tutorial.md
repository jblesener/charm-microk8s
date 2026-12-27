# Tutorial: build a MicroK8s cluster with Juju

In this tutorial you deploy a Kubernetes cluster with one control plane node and one worker node, run an application on it, and then remove everything. The nodes are LXD containers on your own machine, so you do not need a cloud account.

It takes about 30 minutes, most of it waiting.

## What you need

- A machine or virtual machine with Ubuntu 24.04 on `amd64`, at least 4 CPU cores, 8 GB of memory and 40 GB of free disk space
- An internet connection
- A user that can run `sudo`

A virtual machine is best, as you can delete it afterwards. With [Multipass](https://canonical.com/multipass):

```bash
multipass launch 24.04 --name microk8s-tutorial --cpus 4 --memory 8G --disk 40G
multipass shell microk8s-tutorial
```

Run all the commands below on that machine.

## 1. Set up LXD and Juju

Install LXD, which provides the containers:

```bash
sudo snap install lxd || sudo snap refresh lxd
sudo lxd init --auto
sudo lxc network set lxdbr0 ipv6.address none
sudo usermod -aG lxd $USER
newgrp lxd
```

Install Juju 3.6, and create a controller on LXD. Use Juju 3.6 and not 4, as MicroK8s does not install on LXD with Juju 4.1.0:

```bash
sudo snap install juju --channel 3.6/stable
mkdir -p ~/.local/share
juju bootstrap localhost lxd
```

Create a model, which is a workspace for your applications:

```bash
juju add-model microk8s
```

## 2. Deploy the control plane

```bash
juju deploy microk8s-ng microk8s --channel edge --base ubuntu@24.04 --constraints 'mem=4G'
```

Watch the progress:

```bash
juju status --watch 5s
```

Juju creates a container and installs MicroK8s in it, which takes several minutes. Wait until the unit is `active` with the message `node is ready`, then press Ctrl+C:

```text
Unit         Workload  Agent  Machine  Public address  Ports      Message
microk8s/0*  active    idle   0        10.121.8.42     16443/tcp  node is ready
```

You now have a working Kubernetes cluster with one node:

```bash
juju exec --unit microk8s/leader -- microk8s kubectl get nodes
```

## 3. Add a worker

Deploy the same charm again, under another name and with the `worker` role:

```bash
juju deploy microk8s-ng microk8s-worker --channel edge --base ubuntu@24.04 --constraints 'mem=4G' --config role=worker
```

Tell Juju that the worker belongs to your control plane:

```bash
juju integrate microk8s:workers microk8s-worker:control-plane
```

Run `juju status --watch 5s` again. When both units are `active` with the message `node is ready`, press Ctrl+C and list the nodes:

```bash
juju exec --unit microk8s/leader -- microk8s kubectl get nodes
```

There are now two, both `Ready`.

## 4. Run an application

Start two copies of the nginx web server, and make them available on a port of each node:

```bash
juju exec --unit microk8s/leader -- microk8s kubectl create deployment web --image=nginx --replicas=2
juju exec --unit microk8s/leader -- microk8s kubectl expose deployment web --type=NodePort --port=80
juju exec --unit microk8s/leader -- microk8s kubectl rollout status deployment web --timeout=5m
```

See which nodes they run on:

```bash
juju exec --unit microk8s/leader -- microk8s kubectl get pods -o wide
```

Find the address of the control plane node and the port that Kubernetes chose, and open the page:

```bash
ADDRESS=$(juju exec --unit microk8s/leader -- unit-get private-address)
PORT=$(juju exec --unit microk8s/leader -- microk8s kubectl get service web -o 'jsonpath={.spec.ports[0].nodePort}')
curl http://$ADDRESS:$PORT
```

You see the HTML of the `Welcome to nginx!` page.

## 5. Change the configuration

The charm manages settings of the whole cluster. For example, turn on role-based access control (RBAC), which is off by default:

```bash
juju config microk8s rbac=true
```

Wait until `juju status` shows both units as `active` again. Then check for a role that only exists when RBAC is on:

```bash
juju exec --unit microk8s/leader -- microk8s kubectl get clusterrole system:node
```

## 6. Clean up

If you used Multipass, leave the virtual machine with `exit` (twice, as `newgrp` started a second shell) and delete it:

```bash
multipass delete --purge microk8s-tutorial
```

Otherwise, remove the cluster and the Juju controller. This deletes everything that you deployed with this controller:

```bash
juju destroy-controller lxd --destroy-all-models --destroy-storage --force --no-prompt
```

## Next steps

- Deploy to a real cloud or to physical machines. See the [Juju documentation](https://canonical.com/juju/docs/juju-cli/3.6/).
- Use three control plane nodes for high availability. See [Control plane and worker nodes](../README.md#control-plane-and-worker-nodes).
- [Set up monitoring](observability.md).
- Read about the [limitations](../README.md#limitations) before you depend on the cluster.
