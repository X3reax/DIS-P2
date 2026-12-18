# Deploying LumiGrid to Azure for Students

This guide deploys the full 3-region LumiGrid stack (`SOUTH_WEST_FINLAND`, `NORTH_FINLAND`, `SOUTH_EAST_FINLAND` — 34 long-running containers) to an Azure Linux VM with automatic HTTPS on your custom domain, using **Azure Cloud Shell** (no local Azure CLI installation required).

## Architecture & Security

- **Single Ubuntu 24.04 LTS VM** (2 vCPU, 8 GB RAM, 64 GB Standard SSD, 4 GB swap) running the full multi-region Docker Compose stack (`compose.yaml` + `deploy/azure/compose.azure.yaml`).
- **Automatic HTTPS via Caddy** (`caddy:2-alpine`): terminates TLS on ports `80`/`443` with a free Let's Encrypt certificate for your custom domain and reverse-proxies traffic to `global-api:8000`.
- **Internal services locked down**:
  - Azure Network Security Group (`lumigrid-vm-nsg`) and UFW allow **only** TCP `22` (SSH, key-only), TCP `80`, TCP `443`, and UDP `443`.
  - `deploy/azure/compose.azure.yaml` strips all host port bindings from PostgreSQL, TimescaleDB, Kafka, Regional APIs, and Analysis API (`global-api` binds strictly to `127.0.0.1:8000`).
  - A cryptographically random `JWT_SECRET` is generated automatically in `/opt/lumigrid/.env` on the VM.
  - Docker log rotation (`10m` x 3 files per container) prevents the 5-second DEMO simulator from filling the disk.

## Cost Estimate (Azure for Students — $100 Credit)

| Resource | Typical SKU | Running Cost | Deallocated Cost |
| --- | --- | --- | --- |
| Linux VM (2 vCPU, 8 GB RAM) | `Standard_B2ms` / `B2as_v2` / `D2s_v3` | ~$1.80–$2.30 / day | **$0.00 / day** |
| OS Disk (64 GB Standard SSD) | `StandardSSD_LRS` | ~$0.17 / day | ~$0.17 / day |
| Static Standard Public IP | `Standard` | ~$0.12 / day | ~$0.12 / day |

Your $100 student credit covers roughly **40+ days of 24/7 uptime**, or **several months** if you deallocate the VM when not needed.

---

## Step 1: Push the Deployment Files to GitHub

From your local repo (`/home/simon/Documents/DIS-P2`), commit and push the `deploy/azure/` files (or upload the repo archive to Azure Cloud Shell):

```bash
git add .dockerignore deploy/azure docs/AZURE_DEPLOYMENT.md
git commit -m "chore: add Azure Cloud Shell deployment for multi-region stack"
git push origin main
```

## Step 2: Open Azure Cloud Shell

1. Go to [https://shell.azure.com](https://shell.azure.com) and sign in with your **LUT University Microsoft account** (`Azure for Students` subscription).
2. Choose **Bash** (not PowerShell). If prompted on first use, create a small storage account (or mount one) in an allowed European region (e.g., `Sweden Central` or `North Europe`).
3. Clone your repository in Cloud Shell:

```bash
git clone https://github.com/X3reax/DIS-P2.git
cd DIS-P2
```

*(If your GitHub repository is private, clone with a GitHub personal access token or upload a zip of the repository via the Cloud Shell toolbar's Upload button.)*

## Step 3: Run the Deployment Script

Replace `lumigrid.yourdomain.fi` with your actual custom domain (or subdomain):

```bash
./deploy/azure/deploy.sh --domain lumigrid.yourdomain.fi
```

What happens automatically:
1. Detects your **Azure for Students** allowed regions and picks the nearest available Nordic/European region (preferring `swedencentral`, `norwayeast`, `northeurope`, etc.) with an available 8 GB RAM VM SKU and free vCPU quota.
2. Creates the resource group (`lumigrid-rg`), Static Standard Public IP, locked-down NSG, and Ubuntu 24.04 VM.
3. Prints your **Static Public IP** and **Azure FQDN** right away so you can add your DNS record while Docker installs and builds (~4–6 minutes total).
4. Builds `lumigrid-app:latest` once on the VM, pulls Postgres/TimescaleDB/Kafka/Caddy, starts all 39 services, and waits for `global-api` to pass its health check.

### Optional Flags

```bash
# Override Azure region or VM SKU manually
./deploy/azure/deploy.sh --domain lumigrid.yourdomain.fi --location swedencentral --vm-size Standard_B2ms

# Enable optional daily auto-shutdown (UTC time, e.g. 2100 = 23:00 Finland winter time)
./deploy/azure/deploy.sh --domain lumigrid.yourdomain.fi --auto-shutdown 2100
```

## Step 4: Point Your Custom Domain DNS

At your domain registrar / DNS provider, add **one** of these records (the exact values are printed by `deploy.sh`):

- **Option A (A record — works for root domains and subdomains):**
  - Type: `A`
  - Name: `lumigrid` (or `@` for root domain)
  - Value: `<STATIC_PUBLIC_IP>`
  - TTL: `300` (5 minutes)
- **Option B (CNAME record — subdomains only):**
  - Type: `CNAME`
  - Name: `lumigrid`
  - Value: `<AZURE_FQDN>` (e.g., `lumigrid-xxxxxxxx.swedencentral.cloudapp.azure.com`)
  - TTL: `300`

> **Note:** If you use Cloudflare DNS, set the proxy status to **DNS only (grey cloud)** initially (or use **Full (strict)** TLS mode once Caddy issues the certificate) so Caddy's HTTP-01 Let's Encrypt challenge succeeds.

Once DNS propagates (typically 1–5 minutes), Caddy automatically obtains and renews a valid Let's Encrypt HTTPS certificate. Verify anytime from Cloud Shell:

```bash
./deploy/azure/manage.sh status
```

---

## Managing the Deployment & Saving Student Credit

All commands run in Azure Cloud Shell from the `DIS-P2` directory:

```bash
# Check VM state, IP, DNS, and live HTTPS health
./deploy/azure/manage.sh status

# Tail live logs (defaults to global-api and caddy)
./deploy/azure/manage.sh logs
./deploy/azure/manage.sh logs caddy

# Pause VM compute billing ($0/hr compute; keeps Static IP, TLS cert, and databases)
./deploy/azure/manage.sh stop

# Resume VM before your teacher evaluates (all 34 containers + Caddy auto-start in ~1 min)
./deploy/azure/manage.sh start

# Deploy updated code to the existing VM
git pull
./deploy/azure/manage.sh redeploy

# Permanently delete all Azure resources after grading (stops 100% of billing)
./deploy/azure/manage.sh destroy
```

---

## Automatic CI/CD Deployment (GitHub Actions)

`.github/workflows/deploy-azure.yml` automatically builds and redeploys the stack whenever changes are pushed to `main` (and can also be triggered manually via **Actions → Deploy LumiGrid to Azure → Run workflow**).

### One-Time Setup (GitHub Repository Secrets)

In your GitHub repository, go to **Settings → Secrets and variables → Actions → New repository secret** and add these three secrets:

| Secret | Value |
| --- | --- |
| `AZURE_VM_HOST` | Your VM's Static Public IP (from `./deploy/azure/manage.sh status`) |
| `LUMIGRID_DOMAIN` | Your custom domain (e.g., `lumigrid.simon-ihrig.de`) |
| `AZURE_VM_SSH_KEY` | Private SSH key from Azure Cloud Shell (`cat ~/.ssh/lumigrid_azure_ed25519`) |

*(Optional: set `AZURE_VM_USER` if you changed the default `azureuser`.)*

Once those secrets are configured and this branch is merged into `main`, every push/merge to `main` will automatically sync the code to the VM, rebuild `lumigrid-app:latest`, run Alembic migrations, update changed containers, and verify `https://<LUMIGRID_DOMAIN>/api/health`.

### Pruning Database Volumes After Schema Changes

Normal pushes to `main` preserve all database volumes and rely on incremental Alembic migrations (`alembic upgrade head`). If you modify an already-applied migration or make a breaking schema change that requires a clean database reset, trigger the workflow manually via **Actions → Deploy LumiGrid to Azure → Run workflow** and enable **`prune_volumes`**. This tears down the stack, removes all 17 PostgreSQL/TimescaleDB volumes from `compose.yaml` (while preserving Caddy's `caddy_data`/`caddy_config` TLS certificate volumes), and re-initializes and re-seeds every database from scratch.

## Sharing with Your Teacher

Once `./deploy/azure/manage.sh status` reports `HTTPS Health: OK`, send your teacher:

- **URL:** `https://<your-domain>`
- **Sign-in:** The login screen includes clickable demo account buttons across all three Finnish regions (`South-West Finland`, `North Finland`, `South-East Finland`) plus Level 1–5 administrator accounts. Password for all demo accounts: `password123`.
