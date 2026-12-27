#!/usr/bin/env python3
#
# Copyright 2023 Canonical, Ltd.
#

import logging
import time

import config
import jubilant
import pytest

from conftest import (
    deploy_microk8s,
    get_unit_name,
    microk8s_kubernetes_cloud_and_model,
    run_unit,
    wait_for_apps,
)

LOG = logging.getLogger(__name__)

INGRESS_IP = "10.42.42.42"
MAX_TRIES = 60
RETRY_DELAY = 5


def test_metallb_traefik(juju: jubilant.Juju, charm_config: dict):
    # deploy microk8s
    if "microk8s" not in juju.status().apps:
        deploy_microk8s(
            juju,
            app="microk8s",
            charm_config=charm_config,
            extra_config={"hostpath_storage": True},
        )
        wait_for_apps(juju, ["microk8s"], timeout=20 * 60)

    unit = get_unit_name(juju, "microk8s")

    # bootstrap a juju cloud on the deployed microk8s
    with microk8s_kubernetes_cloud_and_model(juju, "microk8s") as (k8s_juju, ns):
        LOG.info("Deploy MetalLB")
        k8s_juju.deploy(
            config.MK8S_METALLB_CHARM,
            app="metallb",
            config={"iprange": f"{INGRESS_IP}-{INGRESS_IP}"},
            channel=config.MK8S_METALLB_CHANNEL,
        )
        wait_for_apps(k8s_juju, ["metallb"])
        LOG.info("Deploy Traefik")
        k8s_juju.deploy(
            config.MK8S_TRAEFIK_K8S_CHARM,
            app="traefik",
            channel=config.MK8S_TRAEFIK_K8S_CHANNEL,
            trust=True,
        )
        LOG.info("Deploy catalogue")
        k8s_juju.deploy(
            config.MK8S_CATALOGUE_CHARM,
            app="catalogue",
            channel=config.MK8S_CATALOGUE_CHANNEL,
        )
        wait_for_apps(k8s_juju, ["traefik", "catalogue"])
        k8s_juju.integrate("traefik:ingress", "catalogue:ingress")

        # Make sure the LoadBalancer service gets an IP address from MetalLB
        for _ in range(MAX_TRIES):
            rc, stdout, stderr = run_unit(juju, unit, f"microk8s kubectl get svc -n {ns}")
            LOG.info("Check LoadBalancer service %s on %s", (rc, stdout, stderr), ns)
            if INGRESS_IP in stdout:
                break
            time.sleep(RETRY_DELAY)
        else:
            pytest.fail(f"no LoadBalancer service with IP address {INGRESS_IP}")

        # Make sure catalogue is available from ingress
        for _ in range(MAX_TRIES):
            rc, stdout, stderr = run_unit(
                juju, unit, f"curl --fail --silent --show-error http://{INGRESS_IP}/{ns}-catalogue/"
            )
            LOG.info("Waiting for catalogue %s", (rc, stderr))
            if rc == 0:
                break
            time.sleep(RETRY_DELAY)
        else:
            pytest.fail("catalogue is not available from ingress")
