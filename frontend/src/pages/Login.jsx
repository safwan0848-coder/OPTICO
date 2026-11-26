import { useState } from "react";
import { useNavigate } from "react-router-dom";
import api from "../api";
import { saveSession } from "../auth";

import icon from "../assets/figma/icon.svg";
import refractionGrid from "../assets/figma/refraction-grid.svg";
import icon1 from "../assets/figma/icon-1.svg";
import icon5 from "../assets/figma/icon-5.svg";
import icon12 from "../assets/figma/icon-12.svg";
import icon13 from "../assets/figma/icon-13.svg";
import icon14 from "../assets/figma/icon-14.svg";
import icon15 from "../assets/figma/icon-15.svg";
import icon16 from "../assets/figma/icon-16.svg";
import icon17 from "../assets/figma/icon-17.svg";

export default function LoginPage() {
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      const { data } = await api.post("/auth/login/", { email, password });
      saveSession(data);
      navigate("/stock", { replace: true });
    } catch (err) {
      setError(
        err.response?.data?.detail || "Unable to sign in. Check your credentials.",
      );
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="login-frame" data-node-id="66:3">
      <header className="login-header" data-node-id="66:4">
        <div className="login-header-brand" data-node-id="66:5">
          <div className="login-header-mark" data-node-id="66:6">
            <img src={icon} alt="" />
          </div>
          <div className="login-header-brand-text">
            <span className="login-header-name" data-node-id="66:12">OPTICO</span>
            <span className="login-header-subtitle" data-node-id="66:14">Clinical Optical OS</span>
          </div>
        </div>
      </header>

      <section className="login-main" data-node-id="66:19">
        <div className="login-container" data-node-id="66:20">
          <div className="login-glow login-glow-left" data-node-id="66:21" />
          <div className="login-glow login-glow-right" data-node-id="66:22" />

          <div className="login-card" data-node-id="66:23">
            <aside className="login-left" data-node-id="66:24">
              <img className="login-watermark" src={refractionGrid} alt="" data-node-id="66:27" />
              <div className="login-left-content">
                <div className="login-brand-row" data-node-id="66:35">
                  <div className="login-brand-lockup" data-node-id="66:36">
                    <div className="login-brand-mark" data-node-id="66:37">
                      <img src={icon1} alt="" />
                    </div>
                    <div className="login-brand-copy">
                      <span className="login-brand-title" data-node-id="66:44">OPTICO</span>
                      <span className="login-brand-tag" data-node-id="66:46">Branch Inventory</span>
                    </div>
                  </div>
                </div>

                <div className="login-headline-block" data-node-id="66:50">
                  <h2 className="login-headline" data-node-id="66:52">
                    Branch-scoped stock visibility for every OPTICO location.
                  </h2>
                  <p className="login-value-prop" data-node-id="66:54">
                    Sign in with your work email to view the inventory available to your
                    assigned branch.
                  </p>
                </div>

                <div className="login-role-callout" data-node-id="66:90">
                  <span className="login-role-icon"><img src={icon5} alt="" /></span>
                  <p data-node-id="66:95">
                    <strong>Branch access:</strong> Your account determines which branch
                    stock you can view. Super Admin accounts can view all branches.
                  </p>
                </div>
              </div>

              <div className="login-left-bottom">
                <p className="login-scope-note">Authorized OPTICO staff only.</p>
              </div>
            </aside>

            <section className="login-right" data-node-id="66:127">
              <div className="login-right-top" data-node-id="66:128">
                <div className="login-form-heading" data-node-id="66:142">
                  <h1 data-node-id="66:144">Sign In to OPTICO</h1>
                  <p data-node-id="66:146">
                    Enter your work email and password to continue.
                  </p>
                </div>

                <form className="login-form" onSubmit={handleSubmit} data-node-id="66:147">
                  {error && (
                    <div className="login-error" role="alert">{error}</div>
                  )}

                  <div className="login-field" data-node-id="66:148">
                    <div className="login-field-label-row" data-node-id="66:149">
                      <div className="login-label" data-node-id="66:150">
                        <label htmlFor="login-email" data-node-id="66:151">Work email</label>
                        <span className="login-required" data-node-id="66:153">*</span>
                      </div>
                      <span className="login-field-hint" data-node-id="66:155">name@company.com</span>
                    </div>
                    <div className="login-input-wrap" data-node-id="66:156">
                      <span className="login-input-icon"><img src={icon12} alt="" /></span>
                      <input
                        id="login-email"
                        type="email"
                        name="email"
                        autoComplete="username"
                        inputMode="email"
                        autoCapitalize="none"
                        spellCheck="false"
                        placeholder="name@company.com"
                        value={email}
                        onChange={(event) => setEmail(event.target.value)}
                        required
                      />
                    </div>
                  </div>

                  <div className="login-field" data-node-id="66:163">
                    <div className="login-field-label-row" data-node-id="66:164">
                      <div className="login-label" data-node-id="66:165">
                        <label htmlFor="login-password" data-node-id="66:166">Password</label>
                        <span className="login-required" data-node-id="66:168">*</span>
                      </div>
                    </div>
                    <div className="login-input-wrap login-password-wrap" data-node-id="66:171">
                      <span className="login-input-icon"><img src={icon13} alt="" /></span>
                      <input
                        id="login-password"
                        type={showPassword ? "text" : "password"}
                        name="password"
                        autoComplete="current-password"
                        placeholder="Enter your password"
                        value={password}
                        onChange={(event) => setPassword(event.target.value)}
                        required
                      />
                      <button
                        className="login-password-toggle"
                        type="button"
                        aria-label={showPassword ? "Hide password" : "Show password"}
                        onClick={() => setShowPassword((value) => !value)}
                        data-node-id="66:178"
                      >
                        <img src={icon14} alt="" />
                      </button>
                    </div>
                  </div>

                  <button className="login-submit" type="submit" disabled={loading} data-node-id="66:189">
                    <span data-node-id="66:193">
                      {loading ? "Signing in…" : "Sign in"}
                    </span>
                    <img src={icon15} alt="" />
                  </button>
                </form>
              </div>

              <div className="login-help" data-node-id="66:198">
                <div className="login-help-identity">
                  <span className="login-help-icon"><img src={icon16} alt="" /></span>
                  <div>
                    <strong data-node-id="66:206">Need help signing in?</strong>
                    <span data-node-id="66:208">Contact your branch administrator.</span>
                  </div>
                </div>
              </div>
            </section>
          </div>

          <div className="login-notice" data-node-id="66:217">
            <div className="login-notice-identity">
              <span className="login-notice-icon"><img src={icon17} alt="" /></span>
              <span data-node-id="66:223">
                Access is limited to the branch assigned to your account.
              </span>
            </div>
          </div>
        </div>
      </section>

      <footer className="login-footer" data-node-id="66:226">
        <span data-node-id="66:229">© 2026 OPTICO</span>
        <span>Authorized users only</span>
      </footer>
    </main>
  );
}
