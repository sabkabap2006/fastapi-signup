import React, { useCallback, useEffect, useState } from "react";
import { BarChart3, PlusCircle, RefreshCw, Star } from "lucide-react";
import { createAdminEvent, getAnalyticsOverview } from "../api";

export default function AnalyticsPanel({ isAdmin, getFreshToken, onEventCreated }) {
  const [analytics, setAnalytics] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  // Admin create-event form
  const [title, setTitle] = useState("");
  const [venue, setVenue] = useState("Main Campus Auditorium");
  const [capacity, setCapacity] = useState(100);
  const [organizerEmails, setOrganizerEmails] = useState("");
  const [startsAt, setStartsAt] = useState("");
  const [endsAt, setEndsAt] = useState("");
  const [creating, setCreating] = useState(false);

  const loadAnalytics = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const token = await getFreshToken();
      const data = await getAnalyticsOverview(token);
      setAnalytics(data.events || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [getFreshToken]);

  useEffect(() => {
    loadAnalytics();
  }, [loadAnalytics]);

  async function handleCreateEvent(e) {
    e.preventDefault();
    setCreating(true);
    setError("");
    try {
      const token = await getFreshToken();
      const now = new Date();
      const start = startsAt ? new Date(startsAt) : new Date(now.getTime() + 86400000);
      const end = endsAt ? new Date(endsAt) : new Date(start.getTime() + 3 * 3600000);

      await createAdminEvent(
        {
          title: title.trim(),
          venue: venue.trim(),
          capacity: Number(capacity) || 100,
          starts_at: start.toISOString(),
          ends_at: end.toISOString(),
          organizer_emails: organizerEmails
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean),
        },
        token
      );
      setTitle("");
      setOrganizerEmails("");
      await loadAnalytics();
      if (onEventCreated) await onEventCreated();
    } catch (err) {
      setError(err.message);
    } finally {
      setCreating(false);
    }
  }

  return (
    <section className="organizer-shell">
      <div className="panel">
        <div className="panel-header row-between">
          <div>
            <span className="eyebrow">Event Analytics</span>
            <h2>Registrations vs. Attendance</h2>
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={loadAnalytics}
            disabled={loading}
          >
            <RefreshCw size={14} className={loading ? "spin" : ""} />
            <span>Refresh</span>
          </button>
        </div>

        {error && (
          <div className="alert alert-error">
            <span>{error}</span>
          </div>
        )}

        {analytics.length === 0 && !loading ? (
          <p className="muted" style={{ marginTop: 14 }}>
            No manageable events found.
          </p>
        ) : (
          <div className="analytics-list">
            {analytics.map((item) => {
              const confirmed = item.registered + item.checked_in;
              const regPct = item.capacity > 0 ? Math.min(100, (confirmed / item.capacity) * 100) : 0;
              const inPct =
                item.capacity > 0 ? Math.min(100, (item.checked_in / item.capacity) * 100) : 0;

              return (
                <div key={item.event_id} className="analytics-card">
                  <div className="analytics-head">
                    <div>
                      <div className="analytics-title">
                        <BarChart3 size={16} />
                        <span>{item.title}</span>
                      </div>
                      <div className="cell-sub">
                        Capacity: {item.capacity} • Confirmed: {confirmed} • Checked In:{" "}
                        {item.checked_in} ({item.attendance_rate}%) • No-Shows: {item.no_shows} •
                        Waitlisted: {item.waitlisted}
                      </div>
                    </div>

                    {item.average_rating !== null && (
                      <div className="rating-badge">
                        <Star size={14} fill="currentColor" />
                        <span>
                          {item.average_rating} ({item.feedback_count})
                        </span>
                      </div>
                    )}
                  </div>

                  <div className="chart-track" title="Confirmed vs Checked In">
                    <div className="chart-bar-reg" style={{ width: `${regPct}%` }} />
                    <div className="chart-bar-in" style={{ width: `${inPct}%` }} />
                  </div>
                  <div className="chart-legend">
                    <span>
                      <i className="dot-reg" /> Confirmed ({confirmed})
                    </span>
                    <span>
                      <i className="dot-in" /> Checked In ({item.checked_in})
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {isAdmin && (
        <div className="panel">
          <div className="panel-header">
            <div>
              <span className="eyebrow">Admin Controls</span>
              <h2>Create New Campus Event</h2>
            </div>
          </div>

          <form className="form-grid" onSubmit={handleCreateEvent}>
            <div className="field">
              <label htmlFor="ev-title">
                Event Title <span className="req">*</span>
              </label>
              <input
                id="ev-title"
                type="text"
                required
                placeholder="e.g. AI Hackathon 2026"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </div>

            <div className="field">
              <label htmlFor="ev-venue">Venue</label>
              <input
                id="ev-venue"
                type="text"
                required
                value={venue}
                onChange={(e) => setVenue(e.target.value)}
              />
            </div>

            <div className="field">
              <label htmlFor="ev-cap">Seat Capacity</label>
              <input
                id="ev-cap"
                type="number"
                min={1}
                max={50000}
                required
                value={capacity}
                onChange={(e) => setCapacity(e.target.value)}
              />
            </div>

            <div className="field">
              <label htmlFor="ev-orgs">Assigned Organizer Emails (comma-separated)</label>
              <input
                id="ev-orgs"
                type="text"
                placeholder="lead@campus.edu, colead@campus.edu"
                value={organizerEmails}
                onChange={(e) => setOrganizerEmails(e.target.value)}
              />
            </div>

            <div className="field">
              <label htmlFor="ev-start">Starts At</label>
              <input
                id="ev-start"
                type="datetime-local"
                value={startsAt}
                onChange={(e) => setStartsAt(e.target.value)}
              />
            </div>

            <div className="field">
              <label htmlFor="ev-end">Ends At</label>
              <input
                id="ev-end"
                type="datetime-local"
                value={endsAt}
                onChange={(e) => setEndsAt(e.target.value)}
              />
            </div>

            <div className="form-actions">
              <button type="submit" className="btn btn-primary" disabled={creating}>
                <PlusCircle size={16} />
                <span>{creating ? "Creating Event..." : "Create Event"}</span>
              </button>
            </div>
          </form>
        </div>
      )}
    </section>
  );
}
