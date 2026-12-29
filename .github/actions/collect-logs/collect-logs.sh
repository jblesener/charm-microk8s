#!/bin/bash
#
# Save the state and the logs of MicroK8s from all LXD containers, to find out why a test failed.
#
# Usage: collect-logs.sh <directory>

directory="$1"
mkdir -p "$directory"

# errors are part of the output, and must not stop the script
for container in $(sudo lxc list --format csv --columns n status=running); do
    sudo lxc exec "$container" -- test -d /snap/microk8s/current < /dev/null || continue

    echo "Collecting logs from $container"
    sudo timeout 120 lxc exec "$container" -- bash > "$directory/microk8s-$container.log" 2>&1 << 'EOF'
        set -x
        snap services microk8s
        snap changes
        systemctl list-units --all --no-pager 'snap.microk8s.*'
        df -h /
        free -m
        ss -ltnp
        # the same query that the charm uses for the status of the unit
        timeout 20 /snap/microk8s/current/kubectl \
            --kubeconfig=/var/snap/microk8s/current/credentials/kubelet.config get node
        timeout 20 microk8s kubectl get nodes,pods -A -o wide
        journalctl --no-pager --output=short-precise --lines=20000 --unit='snap.microk8s.*'
EOF
done

exit 0
