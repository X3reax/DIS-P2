import { api, setSession } from "../api.js";
import { showModal, showToast } from "../app.js";

const DEMO_ACCOUNTS = [
  { label: "Johannes Virtanen (Battery + Other, SW)", email: "johannes.virtanen@lumigrid.fi", pass: "password123" },
  { label: "Olavi Mäkinen (Battery, North)",          email: "olavi.makinen@lumigrid.fi",     pass: "password123" },
  { label: "Juhani Korhonen (Wind + Battery, SE)",    email: "juhani.korhonen@lumigrid.fi",   pass: "password123" },
  { label: "Matteo Vellei (Solar + Battery, SW)",      email: "matteo.vellei@lumigrid.fi",     pass: "password123" },
  { label: "Andrea Laisa (Wind + Battery, SW)",        email: "andrea.laisa@lumigrid.fi",      pass: "password123" },
  { label: "Antonio Oliva (Solar + Battery, SW)",      email: "antonio.oliva@lumigrid.fi",     pass: "password123" },
  { label: "Simon Ihrig (Consumer, SW)",               email: "simon.ihrig@lumigrid.fi",       pass: "password123" },

  // Administrators emails
  { label: "Roberto Fellini (Admin L5)", email: "admin5@lumigrid.fi", pass: "password123" },
  { label: "Valentino Rossi (Admin L4)", email: "admin4@lumigrid.fi", pass: "password123" },
  { label: "Michael Jackson (Admin L3)", email: "admin3@lumigrid.fi", pass: "password123" },
  { label: "Francesco Totti (Admin L2)", email: "admin2@lumigrid.fi", pass: "password123" },
  { label: "Michele Cocco (Admin L1)", email: "admin1@lumigrid.fi", pass: "password123" },
];

export function renderLoginView(root, onAuthenticated) {
  root.innerHTML = `
    <div class="login-page">
      <svg class="login-wave" viewBox="0 0 400 200" aria-hidden="true">
        <path d="M0,140 Q90,60 200,150 T400,180" fill="none" stroke="#bce6da" stroke-width="1.6"/>
        <path d="M0,160 Q100,85 210,165 T400,190" fill="none" stroke="#cdece3" stroke-width="1.4"/>
        <path d="M0,180 Q110,110 220,180 T400,198" fill="none" stroke="#ddf3ec" stroke-width="1.2"/>
      </svg>

      <div class="login-box">
        <div class="brand-lockup">
          <svg width="36" height="36" viewBox="0 0 36 36" aria-hidden="true">
            <polygon points="18,2 32,10 32,26 18,34 4,26 4,10" fill="#1db98a"/>
            <path d="M19,9 L12,19 L17,19 L16,27 L24,16 L19,16 Z" fill="#ffffff"/>
          </svg>
          <div class="brand-lockup-text">
            <div class="brand-name">Lumi<span>Grid</span></div>
            <div class="brand-sub">PEOPLE · POWER · TOGETHER</div>
          </div>
        </div>

        <div>
          <div class="lock-badge">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2">
              <rect x="4" y="11" width="16" height="10" rx="2"/>
              <path d="M8 11V7a4 4 0 0 1 8 0v4"/>
            </svg>
          </div>
        </div>

        <h1 class="login-title">Sign in to LumiGrid</h1>
        <p class="login-subtitle">Access the open energy marketplace.</p>

        <form id="login-form" class="login-form">
          <div class="form-group">
            <label class="form-label" for="login-email">Email</label>
            <input id="login-email" name="email" class="form-control" type="email" autocomplete="username" placeholder="name@example.com" required />
          </div>
          <div class="form-group">
            <label class="form-label" for="login-password">Password</label>
            <div class="input-wrap">
              <input id="login-password" name="password" class="form-control" type="password" autocomplete="current-password" placeholder="Your password" required />
              <button type="button" id="toggle-pwd" class="eye-btn" title="Show/hide password">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                  <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/>
                  <circle cx="12" cy="12" r="3"/>
                </svg>
              </button>
            </div>
          </div>
          <button type="submit" id="login-submit" class="btn btn-primary btn-block">Sign in</button>
        </form>

        <div class="login-links">
          <button type="button" id="open-register" class="link-btn">Create Participant Account</button>
        </div>

        <div class="demo-accounts-card">
          <div class="demo-accounts-title">Autofill a demo account</div>
          <p class="demo-accounts-hint">
            Select an account to fill in the credentials, then press Sign in.
          </p>
          <div class="demo-chips">
            ${DEMO_ACCOUNTS.map((a, idx) => `<button type="button" class="demo-chip" data-demo-idx="${idx}" aria-pressed="false">${a.label}</button>`).join("")}
          </div>
        </div>
      </div>
    </div>
  `;

  const emailEl = root.querySelector("#login-email");
  const pwdEl = root.querySelector("#login-password");
  root.querySelector("#toggle-pwd").addEventListener("click", () => {
    pwdEl.type = pwdEl.type === "password" ? "text" : "password";
  });

  root.querySelectorAll("[data-demo-idx]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const acc = DEMO_ACCOUNTS[Number(btn.dataset.demoIdx)];
      emailEl.value = acc.email;
      pwdEl.value = acc.pass;
      root.querySelectorAll("[data-demo-idx]").forEach((accountButton) => {
        const selected = accountButton === btn;
        accountButton.classList.toggle("is-selected", selected);
        accountButton.setAttribute("aria-pressed", String(selected));
      });
    });
  });

  root.querySelector("#login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = root.querySelector("#login-submit");
    btn.disabled = true;
    btn.textContent = "Signing in...";
    try {
      const res = await api.login(emailEl.value.trim(), pwdEl.value);
      setSession(res.access_token, res.user);
      showToast(`Welcome back, ${res.user.legal_full_name}`, "success");
      onAuthenticated(res.user);
    } catch (err) {
      showToast(err.detail || "Sign-in failed", "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "Sign in";
    }
  });

  root.querySelector("#open-register").addEventListener("click", () => {
    showModal({
      title: "Create Market Participant Account",
      bodyHtml: `
        <form id="register-form">
          <div class="form-group">
            <label class="form-label">Full Name</label>
            <input name="name" class="form-control" placeholder="e.g. Maria Virtanen" required />
          </div>
          <div class="form-group">
            <label class="form-label">Email</label>
            <input name="email" type="email" class="form-control" placeholder="maria@example.fi" required />
          </div>
          <div class="form-group">
            <label class="form-label">Password</label>
            <input name="password" type="password" class="form-control" minlength="4" required />
          </div>
          <div class="form-group">
            <label class="form-label">Region</label>
            <select name="region_id" class="form-control">
              <option value="SOUTH_WEST_FINLAND">South-West Finland</option>
              <option value="NORTH_FINLAND">North Finland</option>
              <option value="SOUTH_EAST_FINLAND">South-East Finland</option>
            </select>
          </div>
          <div class="modal-footer">
            <button type="button" class="btn btn-secondary" data-close-modal>Cancel</button>
            <button type="submit" class="btn btn-primary">Register</button>
          </div>
        </form>
      `,
      onMount: (modal, close) => {
        modal.querySelector("#register-form").addEventListener("submit", async (ev) => {
          ev.preventDefault();
          const fd = new FormData(ev.target);
          try {
            const res = await api.register({
              legal_full_name: fd.get("name"),
              email: fd.get("email"),
              password: fd.get("password"),
              region_id: fd.get("region_id"),
            });
            setSession(res.access_token, res.user);
            close();
            showToast("Account created! Your monthly wallet starts at €0.00.", "success");
            onAuthenticated(res.user);
          } catch (err) {
            showToast(err.detail || "Registration failed", "error");
          }
        });
      },
    });
  });
}
