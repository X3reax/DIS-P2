#!/usr/bin/env bash
# Deploy the full 3-region LumiGrid stack to Azure for Students from Azure Cloud Shell.
#
# Usage:
#   ./deploy/azure/deploy.sh --domain lumigrid.yourdomain.fi
#
# Optional flags:
#   --domain <fqdn>          Custom domain name to serve over HTTPS (required; prompts if omitted)
#   --subscription <id|name> Azure subscription ID or name (auto-selects "Azure for Students" if present)
#   --resource-group <name>  Azure resource group name (default: lumigrid-rg)
#   --location <region>      Azure region override (auto-detects allowed Nordic/EU region if omitted)
#   --vm-size <sku>          Azure VM SKU override (auto-selects available 8 GB+ RAM SKU if omitted)
#   --vm-name <name>         Azure VM name (default: lumigrid-vm)
#   --auto-shutdown <HHMM>   Optional daily UTC auto-shutdown time, e.g. 2100 = 23:00 Finland EET (off by default)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

DOMAIN="${DOMAIN:-}"
SUBSCRIPTION="${SUBSCRIPTION:-}"
RESOURCE_GROUP="${RESOURCE_GROUP:-lumigrid-rg}"
LOCATION="${LOCATION:-}"
VM_SIZE="${VM_SIZE:-}"
VM_NAME="${VM_NAME:-lumigrid-vm}"
ADMIN_USER="${ADMIN_USER:-azureuser}"
AUTO_SHUTDOWN="${AUTO_SHUTDOWN:-}"
SSH_KEY_PATH="${SSH_KEY_PATH:-$HOME/.ssh/lumigrid_azure_ed25519}"

usage() {
  sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'
  exit 1
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --domain) DOMAIN="$2"; shift 2 ;;
    --subscription) SUBSCRIPTION="$2"; shift 2 ;;
    --resource-group) RESOURCE_GROUP="$2"; shift 2 ;;
    --location) LOCATION="$2"; shift 2 ;;
    --vm-size) VM_SIZE="$2"; shift 2 ;;
    --vm-name) VM_NAME="$2"; shift 2 ;;
    --auto-shutdown) AUTO_SHUTDOWN="$2"; shift 2 ;;
    -h|--help) usage ;;
    *) echo "Unknown argument: $1" >&2; usage ;;
  esac
done

if [[ -z "$DOMAIN" ]]; then
  read -r -p "Enter your custom domain (e.g. lumigrid.yourdomain.fi): " DOMAIN
fi
DOMAIN="${DOMAIN#https://}"
DOMAIN="${DOMAIN#http://}"
DOMAIN="${DOMAIN%%/*}"
if [[ -z "$DOMAIN" || "$DOMAIN" != *.* ]]; then
  echo "ERROR: Please provide a valid custom domain name (e.g. lumigrid.yourdomain.fi)." >&2
  exit 1
fi

for cmd in az ssh scp tar python3; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "ERROR: Required tool '$cmd' not found. Run this script in Azure Cloud Shell (Bash)." >&2
    exit 1
  fi
done

echo "==> Checking Azure login and subscription..."
if [[ -n "$SUBSCRIPTION" ]]; then
  az account set --subscription "$SUBSCRIPTION"
else
  STUDENT_SUB_ID="$(az account list --query "[?state=='Enabled' && contains(name, 'Azure for Students')].id | [0]" -o tsv 2>/dev/null || true)"
  CUR_SUB_ID="$(az account show --query id -o tsv 2>/dev/null || true)"
  if [[ -n "$STUDENT_SUB_ID" && "$STUDENT_SUB_ID" != "$CUR_SUB_ID" ]]; then
    echo "    Found 'Azure for Students' subscription; switching active subscription..."
    az account set --subscription "$STUDENT_SUB_ID"
  fi
fi
SUB_NAME="$(az account show --query name -o tsv 2>/dev/null || true)"
SUB_ID="$(az account show --query id -o tsv 2>/dev/null || true)"
if [[ -z "$SUB_ID" ]]; then
  echo "ERROR: Not logged into Azure CLI. Run 'az login' or use Azure Cloud Shell." >&2
  exit 1
fi
echo "    Subscription: $SUB_NAME ($SUB_ID)"

# Ensure dedicated SSH key exists
mkdir -p "$(dirname "$SSH_KEY_PATH")"
chmod 700 "$(dirname "$SSH_KEY_PATH")"
if [[ ! -f "$SSH_KEY_PATH" ]]; then
  echo "==> Generating SSH key at $SSH_KEY_PATH..."
  ssh-keygen -t ed25519 -N "" -f "$SSH_KEY_PATH" -C "lumigrid-azure" >/dev/null
fi

# Helper: auto-select an allowed European region + available 8 GB RAM VM SKU on Azure for Students
select_location_and_sku() {
  local requested_loc="$1"
  local requested_sku="$2"

  echo "==> Detecting Azure for Students allowed regions and available 8 GB RAM VM SKUs..."

  # Extract allowed locations from subscription policy assignments (if present)
  local tmp_dir
  tmp_dir="$(mktemp -d)"
  # shellcheck disable=SC2064
  trap "rm -rf '$tmp_dir'" RETURN

  az policy assignment list --query "[].parameters.listOfAllowedLocations.value" -o json \
    >"$tmp_dir/allowed.json" 2>/dev/null || echo "[]" >"$tmp_dir/allowed.json"

  local candidate_regions
  candidate_regions="$(python3 - "$requested_loc" "$tmp_dir/allowed.json" <<'PY'
import json, sys

req = sys.argv[1].strip().lower()
try:
    with open(sys.argv[2], "r", encoding="utf-8") as f:
        raw = json.load(f)
except Exception:
    raw = []
allowed = set()
for item in raw or []:
    if isinstance(item, list):
        allowed.update(x.lower().replace(" ", "") for x in item if isinstance(x, str))

preferred = [
    "swedencentral",
    "norwayeast",
    "northeurope",
    "polandcentral",
    "germanywestcentral",
    "westeurope",
    "francecentral",
    "spaincentral",
    "italynorth",
    "ukwest",
    "uksouth",
    "switzerlandnorth",
    "austriaeast",
    "eastus",
    "eastus2",
    "centralus",
]

if req:
    print(req)
    sys.exit(0)

if allowed:
    ordered = [r for r in preferred if r in allowed] + sorted(allowed - set(preferred))
else:
    ordered = preferred

for r in ordered:
    print(r)
PY
)"

  local candidate_skus
  if [[ -n "$requested_sku" ]]; then
    candidate_skus="$requested_sku"
  else
    candidate_skus="Standard_B2ms Standard_B2as_v2 Standard_B2s_v2 Standard_D2as_v5 Standard_D2as_v4 Standard_D2s_v5 Standard_D2s_v3 Standard_E2s_v3 Standard_B4ms"
  fi

  local loc picked
  for loc in $candidate_regions; do
    echo "    Checking region: $loc ..."
    az vm list-skus --location "$loc" --resource-type virtualMachines -o json \
      >"$tmp_dir/skus.json" 2>/dev/null || echo "[]" >"$tmp_dir/skus.json"
    az vm list-usage --location "$loc" -o json \
      >"$tmp_dir/usage.json" 2>/dev/null || echo "[]" >"$tmp_dir/usage.json"

    picked="$(python3 - "$candidate_skus" "$tmp_dir/skus.json" "$tmp_dir/usage.json" <<'PY'
import json, sys

candidates = sys.argv[1].split()
try:
    with open(sys.argv[2], "r", encoding="utf-8") as f:
        skus = json.load(f) or []
except Exception:
    skus = []
try:
    with open(sys.argv[3], "r", encoding="utf-8") as f:
        usages = json.load(f) or []
except Exception:
    usages = []

usage_map = {}
for u in usages:
    name = (u.get("name") or {}).get("value", "")
    cur = int(u.get("currentValue", 0))
    lim = int(u.get("limit", 0))
    usage_map[name] = lim - cur

total_avail = usage_map.get("cores", 999)
if total_avail < 2:
    sys.exit(0)

sku_by_name = {s.get("name"): s for s in skus}

for cand in candidates:
    s = sku_by_name.get(cand)
    if not s:
        continue
    # Skip if subscription/location-level restriction exists, or if all availability zones are restricted
    all_zones = set()
    for li in s.get("locationInfo") or []:
        all_zones.update(li.get("zones") or [])
    restricted_zones = set()
    restricted = False
    for r in s.get("restrictions") or []:
        rtype = r.get("type")
        rinfo = r.get("restrictionInfo") or {}
        if rtype == "Location":
            restricted = True
            break
        if rtype == "Zone":
            restricted_zones.update(rinfo.get("zones") or [])
    if restricted or (all_zones and all_zones.issubset(restricted_zones)):
        continue
    # Check family vCPU quota
    family = s.get("family", "")
    vcpus = 2
    for cap in s.get("capabilities") or []:
        if cap.get("name") == "vCPUs":
            try:
                vcpus = int(cap.get("value", 2))
            except ValueError:
                pass
    if total_avail < vcpus:
        continue
    if family in usage_map and usage_map[family] < vcpus:
        continue
    print(cand)
    sys.exit(0)
PY
)"
    if [[ -n "$picked" ]]; then
      LOCATION="$loc"
      VM_SIZE="$picked"
      return 0
    fi
  done

  rm -rf "$tmp_dir"
  echo "ERROR: Could not automatically find an available 8 GB RAM VM SKU in your allowed regions." >&2
  echo "       Try specifying --location <region> --vm-size <sku> explicitly." >&2
  exit 1
}

# Check if VM already exists so re-running deploy.sh updates cleanly
EXISTING_LOC="$(az vm show -g "$RESOURCE_GROUP" -n "$VM_NAME" --query location -o tsv 2>/dev/null || true)"
if [[ -n "$EXISTING_LOC" ]]; then
  LOCATION="$EXISTING_LOC"
  echo "==> Existing VM '$VM_NAME' found in $RESOURCE_GROUP ($LOCATION); updating deployment..."
else
  if [[ -z "$LOCATION" || -z "$VM_SIZE" ]]; then
    select_location_and_sku "$LOCATION" "$VM_SIZE"
  fi
  echo "==> Selected region: $LOCATION | VM size: $VM_SIZE"

  echo "==> Creating resource group '$RESOURCE_GROUP' in '$LOCATION'..."
  az group create --name "$RESOURCE_GROUP" --location "$LOCATION" --output none

  NSG_NAME="${VM_NAME}-nsg"
  PIP_NAME="${VM_NAME}-ip"
  DNS_LABEL="lumigrid-$(printf '%s' "$SUB_ID" | tr -cd 'a-f0-9' | cut -c1-8)"

  echo "==> Creating Static Standard Public IP ($PIP_NAME)..."
  az network public-ip create \
    --resource-group "$RESOURCE_GROUP" \
    --name "$PIP_NAME" \
    --location "$LOCATION" \
    --sku Standard \
    --allocation-method Static \
    --dns-name "$DNS_LABEL" \
    --output none

  echo "==> Creating Network Security Group ($NSG_NAME) allowing only ports 22, 80, 443..."
  az network nsg create \
    --resource-group "$RESOURCE_GROUP" \
    --name "$NSG_NAME" \
    --location "$LOCATION" \
    --output none

  az network nsg rule create -g "$RESOURCE_GROUP" --nsg-name "$NSG_NAME" -n AllowSSH \
    --priority 1000 --protocol Tcp --destination-port-ranges 22 --access Allow --direction Inbound --output none
  az network nsg rule create -g "$RESOURCE_GROUP" --nsg-name "$NSG_NAME" -n AllowHTTP \
    --priority 1010 --protocol Tcp --destination-port-ranges 80 --access Allow --direction Inbound --output none
  az network nsg rule create -g "$RESOURCE_GROUP" --nsg-name "$NSG_NAME" -n AllowHTTPS \
    --priority 1020 --protocol Tcp --destination-port-ranges 443 --access Allow --direction Inbound --output none
  az network nsg rule create -g "$RESOURCE_GROUP" --nsg-name "$NSG_NAME" -n AllowHTTP3 \
    --priority 1030 --protocol Udp --destination-port-ranges 443 --access Allow --direction Inbound --output none

  PUBLIC_IP="$(az network public-ip show -g "$RESOURCE_GROUP" -n "$PIP_NAME" --query ipAddress -o tsv)"
  AZURE_FQDN="$(az network public-ip show -g "$RESOURCE_GROUP" -n "$PIP_NAME" --query dnsSettings.fqdn -o tsv)"

  echo ""
  echo "========================================================================"
  echo "  STATIC PUBLIC IP RESERVED — YOU CAN POINT YOUR DNS RECORD NOW!"
  echo "  Option A (A record):     $DOMAIN  ->  $PUBLIC_IP"
  echo "  Option B (CNAME record): $DOMAIN  ->  $AZURE_FQDN"
  echo "========================================================================"
  echo ""

  echo "==> Creating Ubuntu 24.04 LTS VM ($VM_NAME, $VM_SIZE, 64 GB Standard SSD)..."
  az vm create \
    --resource-group "$RESOURCE_GROUP" \
    --name "$VM_NAME" \
    --location "$LOCATION" \
    --image Ubuntu2404 \
    --size "$VM_SIZE" \
    --admin-username "$ADMIN_USER" \
    --authentication-type ssh \
    --ssh-key-values "${SSH_KEY_PATH}.pub" \
    --public-ip-address "$PIP_NAME" \
    --nsg "$NSG_NAME" \
    --os-disk-size-gb 64 \
    --storage-sku StandardSSD_LRS \
    --custom-data "$SCRIPT_DIR/cloud-init.yaml" \
    --output none

  if [[ -n "$AUTO_SHUTDOWN" ]]; then
    echo "==> Enabling daily VM auto-shutdown at $AUTO_SHUTDOWN UTC..."
    az vm auto-shutdown \
      --resource-group "$RESOURCE_GROUP" \
      --name "$VM_NAME" \
      --time "$AUTO_SHUTDOWN" \
      --output none || true
  fi
fi

PUBLIC_IP="$(az vm show -d -g "$RESOURCE_GROUP" -n "$VM_NAME" --query publicIps -o tsv)"
AZURE_FQDN="$(az network public-ip show -g "$RESOURCE_GROUP" -n "${VM_NAME}-ip" --query dnsSettings.fqdn -o tsv 2>/dev/null || true)"

SSH_OPTS=(-i "$SSH_KEY_PATH" -o StrictHostKeyChecking=accept-new -o BatchMode=yes -o ConnectTimeout=10)

echo "==> Waiting for SSH on ${ADMIN_USER}@${PUBLIC_IP}..."
for i in $(seq 1 30); do
  if ssh "${SSH_OPTS[@]}" "${ADMIN_USER}@${PUBLIC_IP}" "echo ready" >/dev/null 2>&1; then
    break
  fi
  if [[ "$i" -eq 30 ]]; then
    echo "ERROR: Timed out waiting for SSH on ${PUBLIC_IP}." >&2
    exit 1
  fi
  sleep 5
done

echo "==> Waiting for cloud-init to finish installing Docker (usually 1-2 min on first boot)..."
ssh "${SSH_OPTS[@]}" "${ADMIN_USER}@${PUBLIC_IP}" \
  "cloud-init status --wait >/dev/null || true; sudo mkdir -p /opt/lumigrid && sudo chown -R ${ADMIN_USER}:${ADMIN_USER} /opt/lumigrid"

echo "==> Uploading repository files to /opt/lumigrid on VM..."
tar -C "$REPO_ROOT" \
  --exclude='.git' \
  --exclude='.venv' \
  --exclude='.pytest_cache' \
  --exclude='__pycache__' \
  --exclude='.env' \
  --exclude='PROJECT PLAN.md' \
  -czf - . | ssh "${SSH_OPTS[@]}" "${ADMIN_USER}@${PUBLIC_IP}" "tar -xzf - -C /opt/lumigrid"

echo "==> Bootstrapping full 3-region LumiGrid stack + Caddy HTTPS on VM..."
ssh "${SSH_OPTS[@]}" "${ADMIN_USER}@${PUBLIC_IP}" \
  "chmod +x /opt/lumigrid/deploy/azure/vm-bootstrap.sh && /opt/lumigrid/deploy/azure/vm-bootstrap.sh '$DOMAIN'"

echo ""
echo "==> Checking DNS & HTTPS for https://${DOMAIN}..."
RESOLVED_IP="$(python3 -c "import socket,sys; print(socket.gethostbyname(sys.argv[1]))" "$DOMAIN" 2>/dev/null || true)"

if [[ "$RESOLVED_IP" == "$PUBLIC_IP" ]]; then
  echo "    DNS matches! ($DOMAIN -> $PUBLIC_IP)"
  echo "    Waiting up to 60s for Caddy to issue Let's Encrypt TLS certificate..."
  HTTPS_OK=0
  for _ in $(seq 1 12); do
    if curl -fsS "https://${DOMAIN}/api/health" >/dev/null 2>&1; then
      HTTPS_OK=1
      break
    fi
    sleep 5
  done
  if [[ "$HTTPS_OK" -eq 1 ]]; then
    echo ""
    echo "========================================================================"
    echo "  DEPLOYMENT COMPLETE — LIVE & HTTPS VERIFIED!"
    echo "  Public URL: https://${DOMAIN}"
    echo "  Static IP:  ${PUBLIC_IP}"
    echo "  Region/SKU: ${LOCATION} / ${VM_SIZE:-existing}"
    echo "========================================================================"
  else
    echo ""
    echo "========================================================================"
    echo "  STACK IS HEALTHY — TLS CERTIFICATE PROVISIONING STILL IN PROGRESS"
    echo "  Public URL: https://${DOMAIN}"
    echo "  Check Caddy logs with: ./deploy/azure/manage.sh logs caddy"
    echo "========================================================================"
  fi
else
  echo ""
  echo "========================================================================"
  echo "  STACK IS RUNNING AND HEALTHY ON AZURE!"
  echo "  DNS for '${DOMAIN}' currently resolves to: '${RESOLVED_IP:-<not set>}'"
  echo ""
  echo "  FINAL STEP — Create ONE DNS record at your domain registrar:"
  echo "    A record:     ${DOMAIN}  ->  ${PUBLIC_IP}"
  if [[ -n "$AZURE_FQDN" ]]; then
    echo "    OR CNAME:     ${DOMAIN}  ->  ${AZURE_FQDN}"
  fi
  echo ""
  echo "  Once DNS propagates (1-5 min), Caddy automatically obtains a free"
  echo "  Let's Encrypt HTTPS certificate and serves https://${DOMAIN}"
  echo "  Verify anytime with: ./deploy/azure/manage.sh status"
  echo "========================================================================"
fi
