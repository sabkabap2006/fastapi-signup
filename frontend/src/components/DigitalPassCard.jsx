import React, { useState } from "react";
import { QRCodeSVG } from "qrcode.react";
import {
  CalendarPlus,
  Check,
  CheckCircle2,
  Clock,
  Copy,
  MessageSquare,
  RefreshCw,
  ShieldCheck,
  Star,
  Ticket,
  XCircle,
} from "lucide-react";

function formatTimestamp(isoString) {
  if (!isoString) return "—";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return isoString;
  return date.toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

function toGoogleCalendarDate(isoString) {
  const d = new Date(isoString);
  if (Number.isNaN(d.getTime())) return "";
  return d.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}Z$/, "Z");
}

function buildGoogleCalendarUrl(event, registration) {
  if (!event) return null;
  const start = toGoogleCalendarDate(event.starts_at);
  const end = toGoogleCalendarDate(event.ends_at);
  if (!start || !end) return null;

  const params = new URLSearchParams({
    action: "TEMPLATE",
    text: event.title,
    dates: `${start}/${end}`,
    location: event.venue || "Campus",
    details: `Pass Code: ${registration.pass_code}\nRoll No: ${registration.roll_number}`,
  });
  return `https://calendar.google.com/calendar/render?${params.toString()}`;
}

export default function DigitalPassCard({
  event,
  registration,
  notifications = [],
  onRefresh,
  refreshing,
  onCancel,
  cancelling,
  onSubmitFeedback,
  submittingFeedback,
}) {
  const [copied, setCopied] = useState(false);
  const [confirmCancel, setConfirmCancel] = useState(false);
  const [rating, setRating] = useState(5);
  const [comment, setComment] = useState("");
  const [feedbackError, setFeedbackError] = useState("");

  const isCheckedIn = registration.status === "CHECKED_IN";
  const isWaitlisted = registration.status === "WAITLISTED";
  const isRegistered = registration.status === "REGISTERED";
  const qrValue = registration.qr_token || registration.pass_code;
  const calendarUrl = buildGoogleCalendarUrl(event, registration);

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(registration.qr_token || registration.pass_code);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API unavailable
    }
  }

  async function handleFeedbackSubmit(e) {
    e.preventDefault();
    setFeedbackError("");
    try {
      await onSubmitFeedback({ rating, comment });
      setComment("");
    } catch (err) {
      setFeedbackError(err.message);
    }
  }

  return (
    <section className="pass-wrapper">
      {notifications.length > 0 && (
        <div className="alert alert-success">
          <CheckCircle2 size={18} />
          <span>{notifications[0]}</span>
        </div>
      )}

      {registration.promoted_at && isRegistered && (
        <div className="alert alert-info">
          <ShieldCheck size={18} />
          <span>
            Promoted from the waitlist at {formatTimestamp(registration.promoted_at)}! Your signed
            QR pass is now active.
          </span>
        </div>
      )}

      <div
        className={`pass-card ${
          isCheckedIn ? "pass-checked-in" : isWaitlisted ? "pass-waitlisted" : "pass-registered"
        }`}
      >
        <div className="pass-top">
          <div>
            <div className="pass-brand">
              <Ticket size={16} />
              <span>{isWaitlisted ? "WAITLIST ENTRY" : "SIGNED DIGITAL EVENT PASS"}</span>
            </div>
            <h2 className="pass-event-title">{event?.title || "Campus Event"}</h2>
            {event?.venue && (
              <div className="muted" style={{ marginTop: 4 }}>
                {event.venue} • {formatTimestamp(event.starts_at)}
              </div>
            )}
          </div>

          <div
            className={`status-badge ${
              isCheckedIn ? "status-in" : isWaitlisted ? "status-waitlist" : "status-wait"
            }`}
          >
            {isCheckedIn ? <CheckCircle2 size={16} /> : <Clock size={16} />}
            <span>
              {isCheckedIn
                ? "CHECKED IN"
                : isWaitlisted
                ? `WAITLIST #${registration.waitlist_position || "?"}`
                : "REGISTERED"}
            </span>
          </div>
        </div>

        <div className="pass-body">
          <div className="pass-qr-box">
            {isWaitlisted ? (
              <div className="waitlist-box">
                <div className="waitlist-num">#{registration.waitlist_position || "?"}</div>
                <div className="muted">Waitlist Position</div>
                <p className="waitlist-hint">
                  QR pass unlocks automatically when a seat opens.
                </p>
              </div>
            ) : (
              <>
                <QRCodeSVG
                  value={qrValue}
                  size={156}
                  level="M"
                  includeMargin
                  bgColor="#ffffff"
                  fgColor="#0f172a"
                />
                <button type="button" className="code-copy-btn" onClick={handleCopy}>
                  <span>{registration.pass_code}</span>
                  {copied ? <Check size={14} /> : <Copy size={14} />}
                </button>
                <span className="signed-pill">
                  <ShieldCheck size={12} /> HMAC Signed QR
                </span>
              </>
            )}
          </div>

          <div className="pass-details-grid">
            <div className="detail-item">
              <span className="detail-label">Student Name</span>
              <span className="detail-value">{registration.name}</span>
            </div>
            <div className="detail-item">
              <span className="detail-label">Roll Number</span>
              <span className="detail-value mono">{registration.roll_number}</span>
            </div>
            <div className="detail-item">
              <span className="detail-label">Branch</span>
              <span className="detail-value">{registration.branch}</span>
            </div>
            <div className="detail-item">
              <span className="detail-label">Email</span>
              <span className="detail-value">{registration.email}</span>
            </div>
            {registration.year && (
              <div className="detail-item">
                <span className="detail-label">Year</span>
                <span className="detail-value">{registration.year}</span>
              </div>
            )}
            {registration.phone && (
              <div className="detail-item">
                <span className="detail-label">Phone</span>
                <span className="detail-value">{registration.phone}</span>
              </div>
            )}
            <div className="detail-item">
              <span className="detail-label">Registered At</span>
              <span className="detail-value">{formatTimestamp(registration.registered_at)}</span>
            </div>
            <div className="detail-item">
              <span className="detail-label">Check-In Time</span>
              <span className="detail-value">
                {registration.checked_in_at
                  ? formatTimestamp(registration.checked_in_at)
                  : isWaitlisted
                  ? "Awaiting seat promotion"
                  : "Pending gate scan"}
              </span>
            </div>
          </div>
        </div>

        <div className="pass-footer">
          <div className="footer-actions">
            {calendarUrl && !isWaitlisted && (
              <a
                href={calendarUrl}
                target="_blank"
                rel="noreferrer"
                className="btn btn-secondary btn-sm"
              >
                <CalendarPlus size={14} />
                <span>Add to Google Calendar</span>
              </a>
            )}

            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={onRefresh}
              disabled={refreshing}
            >
              <RefreshCw size={14} className={refreshing ? "spin" : ""} />
              <span>{refreshing ? "Refreshing..." : "Refresh Status"}</span>
            </button>
          </div>

          {!isCheckedIn && (
            <div className="footer-actions">
              {confirmCancel ? (
                <>
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    disabled={cancelling}
                    onClick={onCancel}
                  >
                    {cancelling ? "Cancelling..." : "Confirm Cancel"}
                  </button>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    disabled={cancelling}
                    onClick={() => setConfirmCancel(false)}
                  >
                    Keep Seat
                  </button>
                </>
              ) : (
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => setConfirmCancel(true)}
                >
                  <XCircle size={14} />
                  <span>Cancel Registration</span>
                </button>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Post-event feedback unlocked ONLY after check-in */}
      {isCheckedIn && (
        <div className="panel" style={{ marginTop: 18 }}>
          <div className="panel-header">
            <div>
              <span className="eyebrow">Unlocked After Check-In</span>
              <h2>Post-Event Feedback</h2>
            </div>
          </div>

          {registration.feedback_submitted ? (
            <div className="alert alert-success" style={{ marginBottom: 0 }}>
              <CheckCircle2 size={18} />
              <span>Thank you! Your feedback has been recorded for this event.</span>
            </div>
          ) : (
            <form onSubmit={handleFeedbackSubmit} className="feedback-form">
              {feedbackError && (
                <div className="alert alert-error">
                  <span>{feedbackError}</span>
                </div>
              )}

              <div className="rating-row">
                <span>Rating:</span>
                {[1, 2, 3, 4, 5].map((star) => (
                  <button
                    key={star}
                    type="button"
                    className={`star-btn ${star <= rating ? "star-active" : ""}`}
                    onClick={() => setRating(star)}
                    aria-label={`Rate ${star} out of 5`}
                  >
                    <Star size={18} fill={star <= rating ? "currentColor" : "none"} />
                  </button>
                ))}
              </div>

              <textarea
                rows={3}
                maxLength={1000}
                placeholder="Share your thoughts on speakers, organization, or venue (optional)..."
                value={comment}
                onChange={(e) => setComment(e.target.value)}
              />

              <button
                type="submit"
                className="btn btn-primary btn-sm"
                disabled={submittingFeedback}
              >
                <MessageSquare size={14} />
                <span>{submittingFeedback ? "Submitting..." : "Submit Feedback"}</span>
              </button>
            </form>
          )}
        </div>
      )}
    </section>
  );
}
