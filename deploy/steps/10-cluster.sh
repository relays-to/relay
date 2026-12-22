#!/usr/bin/env bash
#
# Provisioning step: install the cluster add-ons Talos does not bundle.
#
# Inputs: the admin kubeconfig at $TALOS_DIR/kubeconfig, written by the
#         environment step.

set -euo pipefail

STEPS_DIRECTORY="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../config.sh
source "$(dirname "$STEPS_DIRECTORY")/config.sh"

TALOS_DIR="${TALOS_DIR:-$STATE_DIRECTORY/talos}"
KUBECONFIG_FILE="$TALOS_DIR/kubeconfig"

run_admin_kubectl() {
    kubectl --kubeconfig "$KUBECONFIG_FILE" "$@"
}

deployment_is_available() {
    local desired_count available_count
    desired_count="$(run_admin_kubectl -n "$1" get deployment "$2" -o jsonpath='{.spec.replicas}' 2>/dev/null)" || return 1
    available_count="$(run_admin_kubectl -n "$1" get deployment "$2" -o jsonpath='{.status.availableReplicas}' 2>/dev/null)"
    [ "$desired_count" = "${available_count:-0}" ]
}

# The kubelet-serving-cert-approver is what lets metrics-server skip
# --kubelet-insecure-tls: the machine config turns on serverTLSBootstrap, and
# until the approver signs the kubelet serving CSRs, the kubelet answers with a
# self-signed certificate that metrics-server refuses to trust.
cluster_addons_are_ready() {
    local namespace_labels config_json
    [ -f "$KUBECONFIG_FILE" ] || return 1
    deployment_is_available local-path-storage local-path-provisioner || return 1
    deployment_is_available kube-system metrics-server || return 1
    deployment_is_available kubelet-serving-cert-approver kubelet-serving-cert-approver || return 1
    namespace_labels="$(run_admin_kubectl get namespace local-path-storage \
        -o jsonpath='{.metadata.labels.pod-security\.kubernetes\.io/enforce}' 2>/dev/null)" || return 1
    grep -q '^privileged$' <<<"$namespace_labels" || return 1
    config_json="$(run_admin_kubectl get configmap local-path-config -n local-path-storage \
        -o jsonpath='{.data.config\.json}' 2>/dev/null)" || return 1
    grep -q '"/var/local-path-provisioner"' <<<"$config_json"
}

if [ "${1:-}" = "--check" ]; then
    cluster_addons_are_ready
    exit "$?"
fi

require_command kubectl
[ -f "$KUBECONFIG_FILE" ] ||
fail "no admin kubeconfig at $KUBECONFIG_FILE. Run ./deploy/provision.sh environment first"

# Always apply: the readiness check cannot tell whether the pinned manifests
# are the ones deployed, so a bumped pin would otherwise never land.
note "Applying the pinned add-ons in deploy/cluster"
run_admin_kubectl apply -k "$DEPLOY_DIRECTORY/cluster"

if ! wait_until "the cluster add-ons" cluster_addons_are_ready; then
    warn "the add-ons did not become ready within ${WAIT_TIMEOUT_SECS}s. See what they say:"
    warn "  kubectl --kubeconfig $KUBECONFIG_FILE get pods -n local-path-storage"
    warn "  kubectl --kubeconfig $KUBECONFIG_FILE get pods -n kube-system -l k8s-app=metrics-server"
    warn "  kubectl --kubeconfig $KUBECONFIG_FILE get pods -n kubelet-serving-cert-approver"
    exit "$EXIT_INCOMPLETE"
fi

record_step cluster "applied the local-path, metrics-server and kubelet-serving-cert-approver add-ons"

note "Dozzle reads CPU and memory from metrics.k8s.io. Check the source with:"
note "  kubectl --kubeconfig $KUBECONFIG_FILE top nodes"
