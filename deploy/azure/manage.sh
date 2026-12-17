#!/usr/bin/env bash
# Manage the deployed LumiGrid Azure VM from Azure Cloud Shell.
#
# Usage:
#   ./deploy/azure/manage.sh status [domain]  - Show VM state, IP, DNS, and live HTTPS health
#   ./deploy/azure/manage.sh stop             - Deallocate VM (stops compute billing; keeps IP & data)
#   ./deploy/azure/manage.sh start            - Start VM back up (Docker auto-starts all 34 containers)
#   ./deploy/azure/manage.sh logs [service]   - Tail container logs (default: global-api caddy)
#   ./deploy/azure/manage.sh ssh              - Open an interactive SSH shell on the VM
#   ./deploy/azure/manage.sh redeploy <dom>   - Re-upload code, rebuild image, and restart services
#   ./deploy/azure/manage.sh destroy          - Permanently delete the entire Azure resource group
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SUBSCRIPTION="${SUBSCRIPTION:-}"
RESOURCE_GROUP="${RESOURCE_GROUP:-lumigrid-rg}"
VM_NAME="${VM_NAME:-lumigrid-vm}"
ADMIN_USER="${ADMIN_USER:-azureuser}"
SSH_KEY_PATH="${SSH_KEY_PATH:-$HOME/.ssh/lumigrid_azure_ed25519}"
SSH_OPTS=(-i "$SSH_KEY_PATH" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10)

if [[ -n "$SUBSCRIPTION" ]]; then
  az account set --subscription "$SUBSCRIPTION"
else
  STUDENT_SUB_ID="$(az account list --query "[?state=='Enabled' && contains(name, 'Azure for Students')].id | [0]" -o tsv 2>/dev/null || true)"
  CUR_SUB_ID="$(az account show --query id -o tsv 2>/dev/null || true)"
  if [[ -n "$STUDENT_SUB_ID" && "$STUDENT_SUB_ID" != "$CUR_SUB_ID" ]]; then
    az account set --subscription "$STUDENT_SUB_ID"
  fi
fi

CMD="${1:-}"
shift || true

get_ip() {
  az vm show -d -g "$RESOURCE_GROUP" -n "$VM_NAME" --query publicIps -o tsv 2>/dev/null || true
}

case "$CMD" in
  status)
    STATE="$(az vm show -d -g "$RESOURCE_GROUP" -n "$VM_NAME" --query powerState -o tsv 2>/dev/null || echo "Not found")"
    IP="$(get_ip)"
    FQDN="$(az network public-ip show -g "$RESOURCE_GROUP" -n "${VM_NAME}-ip" --query dnsSettings.fqdn -o tsv 2>/dev/null || true)"
    echo "Resource Group: $RESOURCE_GROUP"
    echo "VM Name:        $VM_NAME"
    echo "Power State:    $STATE"
    echo "Static IP:      ${IP:-N/A}"
    echo "Azure FQDN:     ${FQDN:-N/A}"

    DOMAIN="${1:-}"
    if [[ -z "$DOMAIN" && -n "$IP" && "$STATE" == *"running"* ]]; then
      DOMAIN="$(ssh "${SSH_OPTS[@]}" "${ADMIN_USER}@${IP}" "grep -E '^DOMAIN=' /opt/lumigrid/.env 2>/dev/null | cut -d= -f2-" 2>/dev/null || true)"
    fi
    if [[ -n "$DOMAIN" ]]; then
      echo "Custom Domain:  $DOMAIN"
      RESOLVED="$(python3 -c "import socket,sys; print(socket.gethostbyname(sys.argv[1]))" "$DOMAIN" 2>/dev/null || echo "unresolved")"
      echo "DNS Resolves:   $RESOLVED"
      if curl -fsS --max-time 8 "https://${DOMAIN}/api/health" >/dev/null 2>&1; then
        echo "HTTPS Health:   OK (https://${DOMAIN}/api/health)"
      else
        echo "HTTPS Health:   Not reachable yet (check DNS or run: $0 logs caddy)"
      fi
    fi
    ;;

  stop)
    echo "==> Deallocating VM '$VM_NAME' (compute billing stops; static IP & data are preserved)..."
    az vm deallocate --resource-group "$RESOURCE_GROUP" --name "$VM_NAME"
    echo "==> VM deallocated. Run '$0 start' before your teacher demo."
    ;;

  start)
    echo "==> Starting VM '$VM_NAME'..."
    az vm start --resource-group "$RESOURCE_GROUP" --name "$VM_NAME"
    IP="$(get_ip)"
    echo "==> VM started ($IP). Waiting for Docker containers to come back up (~30-60s)..."
    for _ in $(seq 1 24); do
      if ssh "${SSH_OPTS[@]}" "${ADMIN_USER}@${IP}" "curl -fsS http://127.0.0.1:8000/api/health" >/dev/null 2>&1; then
        echo "==> LumiGrid Global API is healthy!"
        exit 0
      fi
      sleep 5
    done
    echo "NOTE: Containers are still warming up. Check with '$0 status' or '$0 logs'."
    ;;

  logs)
    IP="$(get_ip)"
    SERVICES="${*:-global-api caddy}"
    # shellcheck disable=SC2029
    ssh "${SSH_OPTS[@]}" "${ADMIN_USER}@${IP}" \
      "cd /opt/lumigrid && sudo docker compose -f compose.yaml -f deploy/azure/compose.azure.yaml logs -f --tail=100 $SERVICES"
    ;;

  ssh)
    IP="$(get_ip)"
    exec ssh "${SSH_OPTS[@]}" "${ADMIN_USER}@${IP}"
    ;;

  redeploy)
    DOMAIN="${1:-}"
    if [[ -z "$DOMAIN" ]]; then
      IP="$(get_ip)"
      DOMAIN="$(ssh "${SSH_OPTS[@]}" "${ADMIN_USER}@${IP}" "grep -E '^DOMAIN=' /opt/lumigrid/.env | cut -d= -f2-" 2>/dev/null || true)"
    fi
    exec "$SCRIPT_DIR/deploy.sh" --domain "$DOMAIN" --resource-group "$RESOURCE_GROUP" --vm-name "$VM_NAME"
    ;;

  destroy)
    echo "WARNING: This will permanently delete resource group '$RESOURCE_GROUP' and ALL Azure resources in it."
    read -r -p "Type '$RESOURCE_GROUP' to confirm deletion: " CONFIRM
    if [[ "$CONFIRM" != "$RESOURCE_GROUP" ]]; then
      echo "Aborted."
      exit 1
    fi
    az group delete --name "$RESOURCE_GROUP" --yes --no-wait
    echo "==> Deletion started in background. All billing will stop once completed."
    ;;

  *)
    sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
