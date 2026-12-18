import { api } from "../api.js";
import { showModal, showToast } from "../app.js";

const SOURCE_LABELS = {
  SOLAR_PANEL: "Solar",
  WIND_TURBINE: "Wind",
  HYDRO_DAM: "Hydro",
  NUCLEAR_PLANT: "Nuclear",
};

export async function renderDevicesView(container) {
  // Manage participant devices, including registration, editing, activation, and deletion.
  let selectedType = "GENERATOR";
  let devices = [];

  async function loadDevices() {
    devices = await api.getDevices();
    render();
  }

  function render() {
    container.innerHTML = `
      <div class="grid-2" style="align-items:start;">
        <div class="card">
          <div class="card-header">
            <div class="card-title-wrap">
              <span class="card-icon" style="background:#e3f5ec;color:#16794f;">+</span>
              <span class="card-title">Register New Device</span>
            </div>
            <div class="switch-pills">
              <button type="button" class="switch-pill ${selectedType === "GENERATOR" ? "active" : ""}" data-dtype="GENERATOR">Generator</button>
              <button type="button" class="switch-pill ${selectedType === "BATTERY" ? "active" : ""}" data-dtype="BATTERY">Battery</button>
            </div>
          </div>

          <form id="device-create-form">
            <div class="form-group">
              <label class="form-label">Name</label>
              <input name="name" class="form-control" placeholder="${selectedType === "GENERATOR" ? "e.g. Rooftop Solar" : "e.g. Home Battery"}" required />
            </div>

            ${selectedType === "GENERATOR" ? `
              <div class="form-group">
                <label class="form-label">Energy source</label>
                <select name="energy_source" class="form-control">
                  <option value="SOLAR_PANEL">Solar</option>
                  <option value="WIND_TURBINE">Wind</option>
                  <option value="HYDRO_DAM">Hydro</option>
                  <option value="NUCLEAR_PLANT">Nuclear</option>
                </select>
              </div>
            ` : ""}

            <div class="form-group">
              <label class="form-label">Device model</label>
              <input name="device_model" class="form-control" placeholder="${selectedType === "GENERATOR" ? "e.g. SunPeak 450" : "e.g. PowerVault 20"}" />
            </div>

            <div class="form-group">
              <label class="form-label">Serial number</label>
              <input name="serial_number" class="form-control" placeholder="#0000-XY" />
            </div>

            ${selectedType === "GENERATOR" ? `
              <div class="form-group">
                <label class="form-label">Max production <span class="muted">(optional, kW)</span></label>
                <input name="production_max_kw" type="number" step="0.1" min="0" class="form-control" placeholder="4.5" />
              </div>
            ` : `
              <div class="form-group">
                <label class="form-label">Max capacity (kWh)</label>
                <input name="capacity_max_kwh" type="number" step="0.1" min="0.1" class="form-control" placeholder="12.5" required />
              </div>
            `}

            <div class="form-group">
              <label class="form-label">Selling price (€/kWh)</label>
              <input name="selling_price_eur_kwh" type="number" step="0.01" min="0" class="form-control" value="0.24" required />
            </div>

            <button type="submit" class="btn btn-primary btn-block">Save</button>
          </form>
        </div>

        <div class="card">
          <div class="card-header">
            <div class="card-title-wrap">
              <span class="card-icon" style="background:#eaf1ff;color:#2f6fed;">🔌</span>
              <span class="card-title">Your Devices</span>
            </div>
          </div>

          <div id="devices-list">
            ${devices.length === 0 ? `<div class="text-muted">No devices registered yet.</div>` : devices.map((d) => {
              const icon = d.device_type === "GENERATOR" ? "☀" : (d.device_type === "BATTERY" ? "🔋" : "⚡");
              const iconBg = d.device_type === "GENERATOR" ? "#e3f5ec" : "#eaf1ff";
              const iconFg = d.device_type === "GENERATOR" ? "#16794f" : "#2f6fed";
              const typeLabel = d.device_type === "GENERATOR"
                ? (SOURCE_LABELS[d.energy_source] || "Generator")
                : (d.device_type === "BATTERY" ? "Battery" : "Consumption Meter");
              const subParts = [typeLabel];
              if (d.device_model) subParts.push(d.device_model);
              if (d.serial_number) subParts.push(`SN ${d.serial_number}`);

              return `
                <div class="device-item">
                  <div class="device-meta">
                    <span class="card-icon" style="background:${iconBg};color:${iconFg};">${icon}</span>
                    <div>
                      <div style="font-weight:700;font-size:0.95rem;">${d.name}</div>
                      <div class="card-subtitle">${subParts.join(" · ")}</div>
                    </div>
                  </div>
                  <div class="device-actions">
                    ${d.selling_price_eur_kwh !== null ? `
                      <div style="text-align:right;">
                        <div style="font-weight:700;">€${Number(d.selling_price_eur_kwh).toFixed(2)} <span class="card-subtitle">/ kWh</span></div>
                        <div class="card-subtitle">Selling price</div>
                      </div>
                    ` : ""}
                    <span class="status-pill ${d.active ? "pill-green" : "pill-gray"}">${d.active ? "● Active" : "○ Off"}</span>
                    <button type="button" class="btn btn-secondary btn-sm" data-edit-device="${d.id}" title="Edit device">✎</button>
                  </div>
                </div>
              `;
            }).join("")}
          </div>
        </div>
      </div>
    `;

    container.querySelectorAll("[data-dtype]").forEach((btn) => {
      btn.addEventListener("click", () => {
        selectedType = btn.dataset.dtype;
        render();
      });
    });

    container.querySelector("#device-create-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      // Include only the capacity or production fields relevant to the selected device type.
      const payload = {
        device_type: selectedType,
        name: fd.get("name"),
        energy_source: selectedType === "GENERATOR" ? fd.get("energy_source") : null,
        device_model: fd.get("device_model") || null,
        serial_number: fd.get("serial_number") || null,
        production_max_kw: selectedType === "GENERATOR" && fd.get("production_max_kw") ? fd.get("production_max_kw") : null,
        capacity_max_kwh: selectedType === "BATTERY" ? fd.get("capacity_max_kwh") : null,
        selling_price_eur_kwh: fd.get("selling_price_eur_kwh"),
        active: true,
      };
      try {
        await api.createDevice(payload);
        showToast("Device registered successfully!", "success");
        await loadDevices();
      } catch (err) {
        showToast(err.detail || "Failed to register device", "error");
      }
    });

    container.querySelectorAll("[data-edit-device]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const dev = devices.find((x) => x.id === btn.dataset.editDevice);
        if (!dev) return;
        showModal({
          title: `Edit ${dev.name}`,
          bodyHtml: `
            <form id="device-edit-form">
              <div class="form-group">
                <label class="form-label">Name</label>
                <input name="name" class="form-control" value="${dev.name}" required />
              </div>
              ${dev.device_type !== "METER" ? `
                <div class="form-group">
                  <label class="form-label">Selling price (€/kWh)</label>
                  <input name="selling_price_eur_kwh" type="number" step="0.01" min="0" class="form-control" value="${Number(dev.selling_price_eur_kwh || 0).toFixed(2)}" required />
                </div>
              ` : ""}
              <div class="form-group">
                <label class="form-label">Status</label>
                <select name="active" class="form-control">
                  <option value="true" ${dev.active ? "selected" : ""}>Active</option>
                  <option value="false" ${!dev.active ? "selected" : ""}>Off</option>
                </select>
              </div>
              <div class="modal-footer" style="justify-content:space-between;">
                ${dev.device_type !== "METER"
                  ? `<button type="button" id="delete-dev-btn" class="btn btn-danger btn-sm">Delete Device</button>`
                  : `<span></span>`}
                <div style="display:flex;gap:0.5rem;">
                  <button type="button" class="btn btn-secondary" data-close-modal>Cancel</button>
                  <button type="submit" class="btn btn-primary">Save Changes</button>
                </div>
              </div>
            </form>
          `,
          onMount: (modal, close) => {
            modal.querySelector("#device-edit-form").addEventListener("submit", async (ev) => {
              ev.preventDefault();
              const fd = new FormData(ev.target);
              const body = {
                name: fd.get("name"),
                active: fd.get("active") === "true",
                version: dev.version,
              };
              if (dev.device_type !== "METER") {
                body.selling_price_eur_kwh = fd.get("selling_price_eur_kwh");
              }
              try {
                await api.updateDevice(dev.id, body);
                close();
                showToast("Device updated", "success");
                await loadDevices();
              } catch (err) {
                if (err.status === 409) {
                  showToast("This device was changed in the meantime, reload and try again", "warn");
                  close();
                  await loadDevices();
                } else {
                  showToast(err.detail || "Update failed", "error");
                }
              }
            });

            const delBtn = modal.querySelector("#delete-dev-btn");
            if (delBtn) {
              delBtn.addEventListener("click", async () => {
                try {
                  await api.deleteDevice(dev.id);
                  close();
                  showToast("Device removed", "success");
                  await loadDevices();
                } catch (err) {
                  showToast(err.detail || "Failed to delete device", "error");
                }
              });
            }
          },
        });
      });
    });
  }

  try {
    await loadDevices();
  } catch (err) {
    container.innerHTML = `<div class="card text-amber">Failed to load devices: ${err.detail || err.message}</div>`;
  }
}
