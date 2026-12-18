import React from "react";
import { AlertCircle, CheckCircle2, LogIn, ShieldCheck, Ticket } from "lucide-react";

export default function LoginView({
  eventName,
  allowedDomains,
  firebaseConfigured,
  onSignIn,
  signingIn,
  error,
}) {
  return (
    <div className="auth-shell">
      <div className="auth-card">
        <div className="brand-pill">
          <Ticket size={16} />
          <span>Campus Event Portal</span>
        </div>

        <h1 className="auth-title">{eventName || "Campus Event Registration"}</h1>
        <p className="auth-subtitle">
          Sign in with your Google account to register, receive a tamper-proof QR Digital Pass,
          or manage live event check-ins.
        </p>

        {allowedDomains?.length > 0 && (
          <div className="info-banner">
            <ShieldCheck size={16} />
            <span>
              College-only sign-in:{" "}
              <strong>{allowedDomains.map((d) => `@${d}`).join(", ")}</strong>
            </span>
          </div>
        )}

        {!firebaseConfigured && (
          <div className="alert alert-warning">
            <AlertCircle size={18} />
            <div>
              <strong>Firebase Web Config Missing</strong>
              <p>
                Set <code>FIREBASE_API_KEY</code>, <code>FIREBASE_AUTH_DOMAIN</code>,{" "}
                <code>FIREBASE_PROJECT_ID</code>, and <code>FIREBASE_APP_ID</code> in{" "}
                <code>backend/.env</code> to enable Google Sign-In.
              </p>
            </div>
          </div>
        )}

        {error && (
          <div className="alert alert-error">
            <AlertCircle size={18} />
            <span>{error}</span>
          </div>
        )}

        <button
          type="button"
          className="btn btn-primary btn-lg btn-full"
          onClick={onSignIn}
          disabled={signingIn || !firebaseConfigured}
        >
          <LogIn size={18} />
          <span>{signingIn ? "Signing in with Google..." : "Continue with Google"}</span>
        </button>

        <div className="feature-list">
          <div className="feature-item">
            <CheckCircle2 size={16} />
            <span>HMAC-signed one-time QR passes & duplicate-scan protection</span>
          </div>
          <div className="feature-item">
            <CheckCircle2 size={16} />
            <span>Live capacity limits with automatic waitlist promotion</span>
          </div>
          <div className="feature-item">
            <CheckCircle2 size={16} />
            <span>Real-time & offline-tolerant organizer check-in desk</span>
          </div>
        </div>
      </div>
    </div>
  );
}
