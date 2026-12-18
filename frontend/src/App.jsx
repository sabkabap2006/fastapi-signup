import React, { useCallback, useEffect, useRef, useState } from "react";
import { BarChart3, Calendar, LogOut, Shield, Ticket, User } from "lucide-react";
import {
  cancelEventRegistration,
  createBackendSession,
  getMyEventPass,
  getPublicConfig,
  getSessionMe,
  listEvents,
  logoutBackend,
  registerForEvent,
  submitEventFeedback,
} from "./api";
import {
  initFirebaseAuth,
  onAuthStateChanged,
  signInWithGooglePopup,
  signOutFirebase,
} from "./firebase";
import AnalyticsPanel from "./components/AnalyticsPanel";
import DigitalPassCard from "./components/DigitalPassCard";
import LoginView from "./components/LoginView";
import OrganizerDashboard from "./components/OrganizerDashboard";
import RegistrationForm from "./components/RegistrationForm";

export default function App() {
  const [config, setConfig] = useState(null);
  const [booting, setBooting] = useState(true);
  const [bootError, setBootError] = useState("");

  const [authUser, setAuthUser] = useState(null);
  const [events, setEvents] = useState([]);
  const [selectedEventId, setSelectedEventId] = useState("default-event");

  const [registration, setRegistration] = useState(null);
  const [notifications, setNotifications] = useState([]);
  const [activeTab, setActiveTab] = useState("pass");

  const [signingIn, setSigningIn] = useState(false);
  const [authError, setAuthError] = useState("");
  const [submittingReg, setSubmittingReg] = useState(false);
  const [regError, setRegError] = useState("");
  const [refreshingPass, setRefreshingPass] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [submittingFeedback, setSubmittingFeedback] = useState(false);

  const firebaseAuthRef = useRef(null);
  const firebaseUserRef = useRef(null);

  const getFreshToken = useCallback(async () => {
    if (!firebaseUserRef.current) return null;
    return firebaseUserRef.current.getIdToken();
  }, []);

  const loadEventsList = useCallback(async (token) => {
    const evs = await listEvents(token);
    setEvents(evs);
    setSelectedEventId((prev) => {
      if (evs.some((e) => e.id === prev)) return prev;
      return evs[0]?.id || "default-event";
    });
    return evs;
  }, []);

  const syncWithBackend = useCallback(
    async (fbUser, targetEventId = selectedEventId) => {
      firebaseUserRef.current = fbUser;
      if (!fbUser) {
        setAuthUser(null);
        setRegistration(null);
        setNotifications([]);
        return;
      }

      const token = await fbUser.getIdToken();
      const [session] = await Promise.all([
        getSessionMe(token, targetEventId),
        loadEventsList(token),
      ]);
      setAuthUser(session.user);
      setRegistration(session.registration);
      setNotifications(session.notifications || []);
      if (session.user?.is_organizer) {
        setActiveTab((prev) => (prev === "pass" ? "organizer" : prev));
      } else {
        setActiveTab("pass");
      }
    },
    [loadEventsList, selectedEventId]
  );

  useEffect(() => {
    let unsubscribe = () => {};
    let cancelled = false;

    async function bootstrap() {
      try {
        const cfg = await getPublicConfig();
        if (cancelled) return;
        setConfig(cfg);

        if (cfg.firebase_web_configured) {
          const auth = initFirebaseAuth(cfg.firebase);
          firebaseAuthRef.current = auth;

          unsubscribe = onAuthStateChanged(auth, async (fbUser) => {
            if (cancelled) return;
            try {
              await syncWithBackend(fbUser);
              setAuthError("");
            } catch (err) {
              setAuthError(err.message);
              setAuthUser(null);
              setRegistration(null);
            } finally {
              if (!cancelled) setBooting(false);
            }
          });
        } else {
          const session = await getSessionMe(null);
          if (!cancelled && session.authenticated) {
            setAuthUser(session.user);
            setRegistration(session.registration);
            await loadEventsList(null);
          }
          if (!cancelled) setBooting(false);
        }
      } catch (err) {
        if (!cancelled) {
          setBootError(err.message || "Failed to connect to backend API.");
          setBooting(false);
        }
      }
    }

    bootstrap();
    return () => {
      cancelled = true;
      unsubscribe();
    };
  }, [loadEventsList, syncWithBackend]);

  const refreshPass = useCallback(
    async (targetEventId = selectedEventId) => {
      if (!authUser) return;
      setRefreshingPass(true);
      try {
        const token = await getFreshToken();
        try {
          const updated = await getMyEventPass(targetEventId, token);
          setRegistration(updated);
        } catch (err) {
          if (err.status === 404) {
            setRegistration(null);
          }
        }
        await loadEventsList(token);
      } catch {
        // Ignore transient poll errors
      } finally {
        setRefreshingPass(false);
      }
    },
    [authUser, getFreshToken, loadEventsList, selectedEventId]
  );

  async function handleSelectEvent(newEventId) {
    setSelectedEventId(newEventId);
    setRegError("");
    if (authUser) {
      await refreshPass(newEventId);
    }
  }

  // Live poll pass/waitlist status every 15s while waiting at gate or on waitlist
  useEffect(() => {
    if (
      !authUser ||
      !registration ||
      (registration.status !== "REGISTERED" && registration.status !== "WAITLISTED")
    ) {
      return undefined;
    }
    const timer = setInterval(() => {
      refreshPass();
    }, 15000);
    return () => clearInterval(timer);
  }, [authUser, registration, refreshPass]);

  async function handleSignIn() {
    if (!firebaseAuthRef.current) return;
    setSigningIn(true);
    setAuthError("");
    try {
      const { firebaseUser, idToken } = await signInWithGooglePopup(firebaseAuthRef.current);
      firebaseUserRef.current = firebaseUser;
      const [session] = await Promise.all([
        createBackendSession(idToken, selectedEventId),
        loadEventsList(idToken),
      ]);
      setAuthUser(session.user);
      setRegistration(session.registration);
      setNotifications(session.notifications || []);
      setActiveTab(session.user?.is_organizer ? "organizer" : "pass");
    } catch (err) {
      if (err?.code === "auth/popup-closed-by-user") {
        setAuthError("Sign-in popup was closed before completing.");
      } else {
        setAuthError(err.message || "Google Sign-In failed.");
        await signOutFirebase(firebaseAuthRef.current).catch(() => {});
      }
    } finally {
      setSigningIn(false);
    }
  }

  async function handleSignOut() {
    try {
      await logoutBackend().catch(() => {});
      await signOutFirebase(firebaseAuthRef.current).catch(() => {});
    } finally {
      firebaseUserRef.current = null;
      setAuthUser(null);
      setRegistration(null);
      setNotifications([]);
      setActiveTab("pass");
      setRegError("");
      setAuthError("");
    }
  }

  async function handleRegistrationSubmit(payload) {
    setSubmittingReg(true);
    setRegError("");
    try {
      const token = await getFreshToken();
      const created = await registerForEvent(selectedEventId, payload, token);
      setRegistration(created);
      await loadEventsList(token);
    } catch (err) {
      if (err.status === 409) {
        await refreshPass();
      }
      setRegError(err.message);
    } finally {
      setSubmittingReg(false);
    }
  }

  async function handleCancelRegistration() {
    setCancelling(true);
    try {
      const token = await getFreshToken();
      await cancelEventRegistration(selectedEventId, token);
      setRegistration(null);
      await loadEventsList(token);
    } catch (err) {
      setRegError(err.message);
    } finally {
      setCancelling(false);
    }
  }

  async function handleFeedbackSubmit(payload) {
    setSubmittingFeedback(true);
    try {
      const token = await getFreshToken();
      await submitEventFeedback(selectedEventId, payload, token);
      await refreshPass();
    } finally {
      setSubmittingFeedback(false);
    }
  }

  if (booting) {
    return (
      <div className="center-screen">
        <div className="loader-card">
          <div className="spinner" />
          <p>Loading Campus Event Portal...</p>
        </div>
      </div>
    );
  }

  if (bootError) {
    return (
      <div className="center-screen">
        <div className="auth-card">
          <h2>Backend Unavailable</h2>
          <p className="muted">{bootError}</p>
        </div>
      </div>
    );
  }

  if (!authUser) {
    return (
      <LoginView
        eventName={config?.event_name}
        allowedDomains={config?.allowed_email_domains}
        firebaseConfigured={Boolean(config?.firebase_web_configured)}
        onSignIn={handleSignIn}
        signingIn={signingIn}
        error={authError}
      />
    );
  }

  const selectedEvent = events.find((e) => e.id === selectedEventId) || events[0] || null;
  const canManageSelected = Boolean(selectedEvent?.can_manage);
  const canAccessOrganizerTabs = Boolean(authUser.is_organizer || authUser.is_admin);
  const roleLabel = authUser.is_admin ? "Admin" : authUser.is_organizer ? "Organizer" : "Student";
  const safeAvatar =
    authUser.picture && authUser.picture.startsWith("https://") ? authUser.picture : null;

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand-block">
            <span className="brand-dot" />
            <div>
              <div className="brand-title">{selectedEvent?.title || config?.event_name}</div>
              <div className="brand-sub">Event Registration & Live Check-In</div>
            </div>
          </div>

          <div className="user-block">
            <span
              className={`role-pill ${
                authUser.is_admin
                  ? "role-admin"
                  : authUser.is_organizer
                  ? "role-org"
                  : "role-student"
              }`}
            >
              {canAccessOrganizerTabs ? <Shield size={13} /> : <User size={13} />}
              <span>{roleLabel}</span>
            </span>

            <div className="user-identity">
              {safeAvatar && <img className="avatar" src={safeAvatar} alt={authUser.name} />}
              <div>
                <div className="user-name">{authUser.name}</div>
                <div className="user-email">{authUser.email}</div>
              </div>
            </div>

            <button type="button" className="btn btn-ghost btn-sm" onClick={handleSignOut}>
              <LogOut size={15} />
              <span>Sign Out</span>
            </button>
          </div>
        </div>
      </header>

      <main className="main-container">
        {events.length > 0 && (
          <div className="event-selector-bar">
            <div className="event-selector-label">
              <Calendar size={16} />
              <span>Event:</span>
            </div>
            <select
              value={selectedEventId}
              onChange={(e) => handleSelectEvent(e.target.value)}
              aria-label="Select campus event"
            >
              {events.map((ev) => (
                <option key={ev.id} value={ev.id}>
                  {ev.title} ({ev.seats_remaining}/{ev.capacity} seats left)
                </option>
              ))}
            </select>
          </div>
        )}

        {canAccessOrganizerTabs && (
          <div className="view-tabs" role="tablist">
            {canManageSelected && (
              <button
                type="button"
                role="tab"
                aria-selected={activeTab === "organizer"}
                className={`tab-btn ${activeTab === "organizer" ? "tab-active" : ""}`}
                onClick={() => setActiveTab("organizer")}
              >
                <Shield size={16} />
                <span>Organizer Check-In</span>
              </button>
            )}
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "analytics"}
              className={`tab-btn ${activeTab === "analytics" ? "tab-active" : ""}`}
              onClick={() => setActiveTab("analytics")}
            >
              <BarChart3 size={16} />
              <span>{authUser.is_admin ? "Analytics & Admin" : "Analytics"}</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "pass"}
              className={`tab-btn ${activeTab === "pass" ? "tab-active" : ""}`}
              onClick={() => setActiveTab("pass")}
            >
              <Ticket size={16} />
              <span>My Registration & Pass</span>
            </button>
          </div>
        )}

        {canAccessOrganizerTabs && activeTab === "organizer" && canManageSelected ? (
          <OrganizerDashboard event={selectedEvent} getFreshToken={getFreshToken} />
        ) : canAccessOrganizerTabs && activeTab === "analytics" ? (
          <AnalyticsPanel
            isAdmin={authUser.is_admin}
            getFreshToken={getFreshToken}
            onEventCreated={async () => {
              const token = await getFreshToken();
              await loadEventsList(token);
            }}
          />
        ) : registration ? (
          <DigitalPassCard
            event={selectedEvent}
            registration={registration}
            notifications={notifications}
            onRefresh={() => refreshPass()}
            refreshing={refreshingPass}
            onCancel={handleCancelRegistration}
            cancelling={cancelling}
            onSubmitFeedback={handleFeedbackSubmit}
            submittingFeedback={submittingFeedback}
          />
        ) : (
          <RegistrationForm
            user={authUser}
            event={selectedEvent}
            onSubmit={handleRegistrationSubmit}
            submitting={submittingReg}
            error={regError}
          />
        )}
      </main>
    </div>
  );
}
