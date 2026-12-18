import React, { useState } from "react";
import { AlertCircle, Clock, Send, UserCheck } from "lucide-react";

const BRANCH_OPTIONS = [
  "CSE",
  "IT",
  "ECE",
  "EEE",
  "ME",
  "CE",
  "AI & DS",
  "Other",
];

const YEAR_OPTIONS = [
  "1st Year",
  "2nd Year",
  "3rd Year",
  "4th Year",
  "Postgraduate",
];

export default function RegistrationForm({ user, event, onSubmit, submitting, error }) {
  const [name, setName] = useState(user?.name || "");
  const [rollNumber, setRollNumber] = useState("");
  const [branch, setBranch] = useState("CSE");
  const [customBranch, setCustomBranch] = useState("");
  const [year, setYear] = useState("");
  const [phone, setPhone] = useState("");
  const [localError, setLocalError] = useState("");

  const effectiveBranch = branch === "Other" ? customBranch.trim() : branch;
  const isFull = event && event.seats_remaining <= 0;

  async function handleSubmit(e) {
    e.preventDefault();
    setLocalError("");

    if (!name.trim()) {
      setLocalError("Full name is required.");
      return;
    }
    if (!rollNumber.trim()) {
      setLocalError("Roll number is required.");
      return;
    }
    if (!effectiveBranch) {
      setLocalError("Please enter your branch.");
      return;
    }

    await onSubmit({
      name: name.trim(),
      roll_number: rollNumber.trim().toUpperCase(),
      branch: effectiveBranch,
      email: user.email,
      year: year.trim() || null,
      phone: phone.trim() || null,
    });
  }

  const displayError = localError || error;

  return (
    <section className="panel">
      <div className="panel-header">
        <div>
          <span className="eyebrow">
            {isFull ? "Event Full — Waitlist Open" : "One-Time Registration"}
          </span>
          <h2>
            {isFull
              ? `Join Waitlist for ${event?.title || "Event"}`
              : `Register for ${event?.title || "Campus Event"}`}
          </h2>
          <p className="muted">
            {isFull
              ? `All ${event.capacity} seats are currently filled (${event.waitlist_count} waiting). If a student cancels, you will be promoted automatically.`
              : `${event?.seats_remaining ?? "—"} of ${event?.capacity ?? "—"} seats remaining • ${event?.venue || "Campus Venue"}`}
          </p>
        </div>
      </div>

      {isFull && (
        <div className="alert alert-warning">
          <Clock size={18} />
          <span>
            Submitting now places you on the auto-promoted waitlist. Your QR pass activates as soon
            as a seat opens.
          </span>
        </div>
      )}

      {displayError && (
        <div className="alert alert-error">
          <AlertCircle size={18} />
          <span>{displayError}</span>
        </div>
      )}

      <form className="form-grid" onSubmit={handleSubmit}>
        <div className="field">
          <label htmlFor="reg-name">
            Full Name <span className="req">*</span>
          </label>
          <input
            id="reg-name"
            type="text"
            maxLength={120}
            required
            placeholder="e.g. Sayantan Pal"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </div>

        <div className="field">
          <label htmlFor="reg-roll">
            Roll Number <span className="req">*</span>
          </label>
          <input
            id="reg-roll"
            type="text"
            maxLength={40}
            required
            placeholder="e.g. 22CS101"
            value={rollNumber}
            onChange={(e) => setRollNumber(e.target.value.toUpperCase())}
          />
        </div>

        <div className="field">
          <label htmlFor="reg-branch">
            Branch / Department <span className="req">*</span>
          </label>
          <select id="reg-branch" value={branch} onChange={(e) => setBranch(e.target.value)}>
            {BRANCH_OPTIONS.map((opt) => (
              <option key={opt} value={opt}>
                {opt}
              </option>
            ))}
          </select>
        </div>

        {branch === "Other" && (
          <div className="field">
            <label htmlFor="reg-branch-custom">
              Specify Branch <span className="req">*</span>
            </label>
            <input
              id="reg-branch-custom"
              type="text"
              maxLength={80}
              required
              placeholder="e.g. Biotechnology"
              value={customBranch}
              onChange={(e) => setCustomBranch(e.target.value)}
            />
          </div>
        )}

        <div className="field">
          <label htmlFor="reg-email">
            Google Account Email <span className="req">*</span>
          </label>
          <div className="readonly-input">
            <UserCheck size={16} />
            <input id="reg-email" type="email" value={user.email} readOnly />
          </div>
        </div>

        <div className="field">
          <label htmlFor="reg-year">Year of Study</label>
          <select id="reg-year" value={year} onChange={(e) => setYear(e.target.value)}>
            <option value="">Select year (optional)</option>
            {YEAR_OPTIONS.map((opt) => (
              <option key={opt} value={opt}>
                {opt}
              </option>
            ))}
          </select>
        </div>

        <div className="field">
          <label htmlFor="reg-phone">Phone Number</label>
          <input
            id="reg-phone"
            type="tel"
            maxLength={20}
            placeholder="Optional mobile number"
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
          />
        </div>

        <div className="form-actions">
          <button type="submit" className="btn btn-primary btn-lg" disabled={submitting}>
            <Send size={16} />
            <span>
              {submitting
                ? "Submitting..."
                : isFull
                ? "Join Waitlist"
                : "Submit & Get Signed QR Pass"}
            </span>
          </button>
        </div>
      </form>
    </section>
  );
}
