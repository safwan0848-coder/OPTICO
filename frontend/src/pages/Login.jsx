import { useState } from "react";
import { useNavigate } from "react-router-dom";
import api from "../api";
import { saveSession } from "../auth";

const DEMO_ACCOUNTS = [
  ["Branch A staff", "staff.a@optico.local", "StaffA@12345"],
  ["Branch B staff", "staff.b@optico.local", "StaffB@12345"],
  ["Super Admin", "admin@optico.local", "Admin@12345"],
];

export default function LoginPage() {
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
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
      setError(err.response?.data?.detail || "Unable to sign in. Check your credentials.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="auth-shell">
      <section className="auth-card">
        <p className="eyebrow">OPTICO · MULTI-BRANCH MVP</p>
        <h1>Sign in</h1>
        <p className="muted">JWT login with branch-aware stock visibility.</p>

        {error && <div className="alert" role="alert">{error}</div>}

        <form onSubmit={handleSubmit}>
          <label htmlFor="email">Email</label>
          <input
            id="email"
            type="email"
            autoComplete="username"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            required
          />

          <label htmlFor="password">Password</label>
          <input
            id="password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            required
          />

          <button type="submit" disabled={loading}>
            {loading ? "Signing in…" : "Sign in"}
          </button>
        </form>

        <details className="demo-accounts">
          <summary>Demo accounts</summary>
          <ul>
            {DEMO_ACCOUNTS.map(([label, demoEmail, demoPassword]) => (
              <li key={demoEmail}>
                <strong>{label}</strong>
                <br />
                {demoEmail} / {demoPassword}
              </li>
            ))}
          </ul>
        </details>
      </section>
    </main>
  );
}
