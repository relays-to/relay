#!/usr/bin/env bash

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")" || exit 1
source config.sh

ACCESS_DIR="${ACCESS_DIR:-$STATE_DIRECTORY/access}"
ACCESS_LABEL="relay-access/collaborator"
TOKEN_TTL="${TOKEN_TTL:-8760h}"
TOKEN_REFRESH_SECONDS="${TOKEN_REFRESH_SECONDS:-2592000}"

require_env GH_TOKEN GITHUB_REPOSITORY KUBECONFIG
require_command age gh kubectl python3

mkdir -p "$ACCESS_DIR"

SCRATCH_DIRECTORY="$(mktemp -d)"
trap 'rm -rf "$SCRATCH_DIRECTORY"' EXIT

CLUSTER_SERVER="$(kubectl config view --minify -o jsonpath='{.clusters[0].cluster.server}')"
CLUSTER_CA="$(kubectl config view --raw --minify -o jsonpath='{.clusters[0].cluster.certificate-authority-data}')"
[ -n "$CLUSTER_SERVER" ] && [ -n "$CLUSTER_CA" ] ||
fail "the kubeconfig carries no server address or CA, so no collaborator kubeconfig can be written"

apply_service_account() {
    kubectl apply -f - <<EOF
apiVersion: v1
kind: ServiceAccount
metadata:
  name: $1
  labels:
    $ACCESS_LABEL: $1
EOF
}

issue_service_account_token() {
    local service_account="$1" token="" expires_at_ts=0
    token="$(kubectl get secret "$service_account-token" \
        -o go-template='{{index .data "token" | base64decode}}' 2>/dev/null || true)"
    if [ -n "$token" ]; then
        expires_at_ts="$(printf '%s' "$token" | python3 -c 'import base64,json,sys; payload=sys.stdin.read().split(".")[1]; print(json.loads(base64.urlsafe_b64decode(payload+"="*(-len(payload)%4))).get("exp",0))' 2>/dev/null || printf '0')"
    fi
    if [ "$expires_at_ts" -gt "$(( $(date +%s) + TOKEN_REFRESH_SECONDS ))" ]; then
        printf '%s' "$token"
        return
    fi
    token="$(kubectl create token "$service_account" --duration="$TOKEN_TTL")" || return 1
    kubectl delete secret "$service_account-token" --ignore-not-found >/dev/null
    kubectl apply -f - >/dev/null <<EOF
apiVersion: v1
kind: Secret
metadata:
  name: $service_account-token
  labels:
    $ACCESS_LABEL: $service_account
type: Opaque
stringData:
  token: "$token"
EOF
    printf '%s' "$token"
}

write_kubeconfig() {
    cat > "$2" <<EOF
apiVersion: v1
kind: Config
clusters:
  - name: relay
    cluster:
      server: $CLUSTER_SERVER
      certificate-authority-data: $CLUSTER_CA
contexts:
  - name: relay
    context:
      cluster: relay
      user: $1
current-context: relay
users:
  - name: $1
    user:
      token: $3
EOF
}

gh api "repos/$GITHUB_REPOSITORY/collaborators" --paginate --jq '.[].login' > "$SCRATCH_DIRECTORY/collaborators"
[ -s "$SCRATCH_DIRECTORY/collaborators" ] ||
fail "the collaborator list came back empty, so nothing would be issued and every credential would be revoked"

: > "$SCRATCH_DIRECTORY/current"

while read -r login; do
    # Prefixed, so a login cannot adopt the deploy or dozzle ServiceAccount.
    service_account="relay-access-$(printf '%s' "$login" | tr '[:upper:]' '[:lower:]')"
    printf '%s\n' "$service_account" >> "$SCRATCH_DIRECTORY/current"
    recipients_file="$SCRATCH_DIRECTORY/recipients-$service_account"
    gh api "users/$login/keys" --paginate --jq '.[].key' |
    awk '$1 == "ssh-ed25519" || $1 == "ssh-rsa" {print $1, $2}' > "$recipients_file"
    if [ ! -s "$recipients_file" ]; then
        echo "::notice::$login has no SSH key on GitHub that age can encrypt to, so no credential is issued for them"
        continue
    fi
    apply_service_account "$service_account"
    # Checked here, because errexit does not reach into a command substitution.
    token="$(issue_service_account_token "$service_account")" ||
    fail "no token for $service_account, so no credential is issued for $login"
    write_kubeconfig "$service_account" "$SCRATCH_DIRECTORY/kubeconfig-$login" "$token"
    age --encrypt --recipients-file "$recipients_file" \
        --output "$ACCESS_DIR/$login-kubeconfig.age" "$SCRATCH_DIRECTORY/kubeconfig-$login"
    note "issued $login"
done < "$SCRATCH_DIRECTORY/collaborators"

while read -r stale_service_account; do
    [ -n "$stale_service_account" ] || continue
    grep -qx "$stale_service_account" "$SCRATCH_DIRECTORY/current" && continue
    kubectl delete serviceaccount,secret -l "$ACCESS_LABEL=$stale_service_account" --ignore-not-found
    note "removed $stale_service_account"
    done < <(kubectl get serviceaccount -l "$ACCESS_LABEL" \
    -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{end}')
