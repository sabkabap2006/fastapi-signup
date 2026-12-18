import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  Camera,
  CameraOff,
  CheckCircle2,
  Clock,
  Download,
  RefreshCw,
  RotateCcw,
  ScanLine,
  Search,
  UserX,
  Users,
  Wifi,
  WifiOff,
} from "lucide-react";
import {
  batchOfflineCheckIn,
  checkInById,
  checkInByIdentifier,
  downloadAttendanceCsv,
  listOrganizerRegistrations,
  undoCheckInById,
} from "../api";

function formatTime(isoString) {
  if (!isoString) return "—";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return isoString;
  return date.toLocaleString(undefined, {
    dateStyle: "short",
    timeStyle: "short",
  });
}

function cacheKeyRoster(eventId) {
  return `campus_roster_${eventId}`;
}

function cacheKeyQueue(eventId) {
  return `campus_offline_queue_${eventId}`;
}

function loadJsonStorage(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}

export default function OrganizerDashboard({ event, getFreshToken }) {
  const eventId = event?.id || "default-event";

  const [items, setItems] = useState(() => loadJsonStorage(cacheKeyRoster(eventId), []));
  const [stats, setStats] = useState({
    total: 0,
    registered: 0,
    checked_in: 0,
    waitlisted: 0,
    cancelled: 0,
    no_shows: 0,
    capacity: event?.capacity || 0,
  });
  const [totalMatching, setTotalMatching] = useState(0);

  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState(null);

  const [scanInput, setScanInput] = useState("");
  const [scanning, setScanning] = useState(false);
  const [banner, setBanner] = useState(null);

  const [isOnline, setIsOnline] = useState(
    typeof navigator !== "undefined" ? navigator.onLine : true
  );
  const [streamLive, setStreamLive] = useState(false);
  const [offlineQueue, setOfflineQueue] = useState(() =>
    loadJsonStorage(cacheKeyQueue(eventId), [])
  );
  const [syncingQueue, setSyncingQueue] = useState(false);

  // Camera QR Scanner state
  const [cameraOpen, setCameraOpen] = useState(false);
  const videoRef = useRef(null);
  const streamRef = useRef(null);
  const detectorSupported =
    typeof window !== "undefined" && "BarcodeDetector" in window;

  useEffect(() => {
    setItems(loadJsonStorage(cacheKeyRoster(eventId), []));
    setOfflineQueue(loadJsonStorage(cacheKeyQueue(eventId), []));
  }, [eventId]);

  useEffect(() => {
    try {
      localStorage.setItem(cacheKeyQueue(eventId), JSON.stringify(offlineQueue));
    } catch {
      // Ignore storage quota issues
    }
  }, [eventId, offlineQueue]);

  useEffect(() => {
    const handleOnline = () => setIsOnline(true);
    const handleOffline = () => setIsOnline(false);
    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    return () => {
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
    };
  }, []);

  const fetchList = useCallback(
    async ({ silent = false } = {}) => {
      if (!silent) setLoading(true);
      try {
        const token = await getFreshToken();
        const data = await listOrganizerRegistrations(
          eventId,
          { q: query, status: statusFilter, limit: 200, offset: 0 },
          token
        );
        const fetched = data.items || [];
        setItems(fetched);
        setTotalMatching(data.total_matching ?? fetched.length);
        setStats(data.stats || stats);
        if (!query.trim() && !statusFilter) {
          try {
            localStorage.setItem(cacheKeyRoster(eventId), JSON.stringify(fetched));
          } catch {
            // Ignore quota
          }
        }
      } catch (err) {
        if (!navigator.onLine) {
          setIsOnline(false);
        } else {
          setBanner({ type: "error", message: err.message });
        }
      } finally {
        setLoading(false);
      }
    },
    [eventId, getFreshToken, query, statusFilter]
  );

  useEffect(() => {
    const timer = setTimeout(() => {
      fetchList();
    }, 150);
    return () => clearTimeout(timer);
  }, [fetchList]);

  // Real-time SSE listener backed by Firestore on_snapshot
  useEffect(() => {
    if (!isOnline) {
      setStreamLive(false);
      return undefined;
    }

    const abortController = new AbortController();
    let active = true;

    async function connectStream() {
      try {
        const token = await getFreshToken();
        const headers = {};
        if (token) headers["Authorization"] = `Bearer ${token}`;

        const resp = await fetch(
          `/api/organizer/events/${encodeURIComponent(eventId)}/stream`,
          {
            headers,
            credentials: "include",
            signal: abortController.signal,
          }
        );
        if (!resp.ok || !resp.body) return;

        setStreamLive(true);
        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        while (active) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const frames = buffer.split("\n\n");
          buffer = frames.pop() || "";

          for (const frame of frames) {
            const dataLine = frame
              .split("\n")
              .find((line) => line.startsWith("data:"));
            if (!dataLine) continue;
            try {
              const parsed = JSON.parse(dataLine.slice(5).trim());
              if (parsed.stats) setStats(parsed.stats);
              if (!query.trim() && !statusFilter && Array.isArray(parsed.items)) {
                setItems(parsed.items);
                setTotalMatching(parsed.total_matching ?? parsed.items.length);
              }
            } catch {
              // Ignore malformed SSE frame
            }
          }
        }
      } catch {
        // Reconnect handled naturally when dependencies or online status change
      } finally {
        if (active) setStreamLive(false);
      }
    }

    connectStream();
    return () => {
      active = false;
      abortController.abort();
      setStreamLive(false);
    };
  }, [eventId, getFreshToken, isOnline, query, statusFilter]);

  const flushOfflineQueue = useCallback(async () => {
    if (!isOnline || offlineQueue.length === 0 || syncingQueue) return;
    setSyncingQueue(true);
    try {
      const token = await getFreshToken();
      const resp = await batchOfflineCheckIn(eventId, offlineQueue, token);
      setOfflineQueue([]);
      setBanner({
        type: resp.error_count > 0 ? "warning" : "success",
        message: `Synced ${resp.synced_count} offline scan(s)${
          resp.conflict_count ? ` • ${resp.conflict_count} already checked in` : ""
        }${resp.error_count ? ` • ${resp.error_count} invalid` : ""}.`,
      });
      await fetchList({ silent: true });
    } catch (err) {
      setBanner({ type: "error", message: `Offline sync failed: ${err.message}` });
    } finally {
      setSyncingQueue(false);
    }
  }, [eventId, fetchList, getFreshToken, isOnline, offlineQueue, syncingQueue]);

  useEffect(() => {
    if (isOnline && offlineQueue.length > 0) {
      flushOfflineQueue();
    }
  }, [isOnline, offlineQueue.length, flushOfflineQueue]);

  const queueOfflineCheckIn = useCallback(
    (identifier) => {
      const normalized = identifier.trim();
      const matched = items.find(
        (r) =>
          r.qr_token === normalized ||
          r.pass_code.toUpperCase() === normalized.toUpperCase() ||
          r.roll_number.toUpperCase() === normalized.toUpperCase() ||
          r.email.toLowerCase() === normalized.toLowerCase()
      );

      if (matched && matched.status === "CHECKED_IN") {
        setBanner({
          type: "error",
          message: `Already checked in at ${formatTime(matched.checked_in_at)} (cached).`,
        });
        return;
      }
      const alreadyQueued = offlineQueue.some(
        (qItem) => qItem.identifier.toLowerCase() === normalized.toLowerCase()
      );
      if (alreadyQueued) {
        setBanner({
          type: "error",
          message: "Already queued for check-in while offline.",
        });
        return;
      }

      const scanEntry = {
        client_scan_id: `scan-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        identifier: normalized,
        scanned_at: new Date().toISOString(),
      };
      setOfflineQueue((prev) => [...prev, scanEntry]);

      if (matched) {
        setItems((prev) =>
          prev.map((r) =>
            r.id === matched.id
              ? { ...r, status: "CHECKED_IN", checked_in_at: scanEntry.scanned_at }
              : r
          )
        );
      }

      setBanner({
        type: "info",
        message: `Offline mode: queued check-in for ${
          matched ? `${matched.name} (${matched.roll_number})` : normalized
        }. Will sync automatically when Wi-Fi returns.`,
      });
      setScanInput("");
    },
    [items, offlineQueue]
  );

  const performIdentifierCheckIn = useCallback(
    async (rawIdentifier) => {
      const ident = rawIdentifier.trim();
      if (!ident) return;

      if (!navigator.onLine) {
        queueOfflineCheckIn(ident);
        return;
      }

      setScanning(true);
      setBanner(null);
      try {
        const token = await getFreshToken();
        const updated = await checkInByIdentifier(eventId, ident, token);
        setBanner({
          type: "success",
          message: `Checked in ${updated.name} (${updated.roll_number} • ${updated.pass_code})`,
        });
        setScanInput("");
        await fetchList({ silent: true });
      } catch (err) {
        if (!navigator.onLine || err.name === "TypeError") {
          setIsOnline(false);
          queueOfflineCheckIn(ident);
        } else {
          setBanner({ type: "error", message: err.message });
        }
      } finally {
        setScanning(false);
      }
    },
    [eventId, fetchList, getFreshToken, queueOfflineCheckIn]
  );

  // Camera barcode scanner loop
  useEffect(() => {
    if (!cameraOpen || !detectorSupported) return undefined;

    let cancelled = false;
    let rafId = null;
    const detector = new window.BarcodeDetector({ formats: ["qr_code"] });

    async function startCamera() {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: "environment" },
        });
        if (cancelled) {
          stream.getTracks().forEach((t) => t.stop());
          return;
        }
        streamRef.current = stream;
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          await videoRef.current.play();
        }

        let lastScanned = "";
        let lastScanAt = 0;

        const tick = async () => {
          if (cancelled) return;
          if (videoRef.current && videoRef.current.readyState >= 2) {
            try {
              const codes = await detector.detect(videoRef.current);
              if (codes.length > 0 && codes[0].rawValue) {
                const value = codes[0].rawValue.trim();
                const now = Date.now();
                if (value !== lastScanned || now - lastScanAt > 3000) {
                  lastScanned = value;
                  lastScanAt = now;
                  await performIdentifierCheckIn(value);
                }
              }
            } catch {
              // Ignore frame decode glitches
            }
          }
          rafId = requestAnimationFrame(tick);
        };
        rafId = requestAnimationFrame(tick);
      } catch (err) {
        setBanner({
          type: "error",
          message: `Camera unavailable: ${err.message}. Use manual input below.`,
        });
        setCameraOpen(false);
      }
    }

    startCamera();
    return () => {
      cancelled = true;
      if (rafId) cancelAnimationFrame(rafId);
      if (streamRef.current) {
        streamRef.current.getTracks().forEach((t) => t.stop());
        streamRef.current = null;
      }
    };
  }, [cameraOpen, detectorSupported, performIdentifierCheckIn]);

  async function handleQuickCheckIn(e) {
    e.preventDefault();
    await performIdentifierCheckIn(scanInput);
  }

  async function handleRowCheckIn(reg) {
    if (!navigator.onLine) {
      queueOfflineCheckIn(reg.pass_code);
      return;
    }
    setBusyId(reg.id);
    setBanner(null);
    try {
      const token = await getFreshToken();
      const updated = await checkInById(eventId, reg.id, token);
      setBanner({
        type: "success",
        message: `Checked in ${updated.name} (${updated.pass_code})`,
      });
      await fetchList({ silent: true });
    } catch (err) {
      setBanner({ type: "error", message: err.message });
    } finally {
      setBusyId(null);
    }
  }

  async function handleRowUndo(reg) {
    setBusyId(reg.id);
    setBanner(null);
    try {
      const token = await getFreshToken();
      const updated = await undoCheckInById(eventId, reg.id, token);
      setBanner({
        type: "info",
        message: `Reverted ${updated.name} back to REGISTERED`,
      });
      await fetchList({ silent: true });
    } catch (err) {
      setBanner({ type: "error", message: err.message });
    } finally {
      setBusyId(null);
    }
  }

  async function handleCsvExport() {
    try {
      const token = await getFreshToken();
      await downloadAttendanceCsv(eventId, token);
    } catch (err) {
      setBanner({ type: "error", message: err.message });
    }
  }

  const displayedItems = useMemo(() => {
    if (isOnline) return items;
    const needle = query.trim().toLowerCase();
    return items.filter((r) => {
      if (statusFilter && r.status !== statusFilter) return false;
      if (!needle) return true;
      return ["name", "roll_number", "email", "pass_code", "branch"].some((f) =>
        String(r[f] || "").toLowerCase().includes(needle)
      );
    });
  }, [isOnline, items, query, statusFilter]);

  const confirmedTotal = stats.registered + stats.checked_in;
  const attendancePct =
    confirmedTotal > 0 ? Math.round((stats.checked_in / confirmedTotal) * 100) : 0;

  return (
    <section className="organizer-shell">
      <div className="live-strip">
        <div className="live-badges">
          <span className={`conn-pill ${isOnline ? "conn-on" : "conn-off"}`}>
            {isOnline ? <Wifi size={14} /> : <WifiOff size={14} />}
            <span>{isOnline ? (streamLive ? "Live Sync Active" : "Online") : "Offline Mode"}</span>
          </span>
          {offlineQueue.length > 0 && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={!isOnline || syncingQueue}
              onClick={flushOfflineQueue}
            >
              {syncingQueue ? "Syncing..." : `Sync ${offlineQueue.length} Queued Scan(s)`}
            </button>
          )}
        </div>

        <button type="button" className="btn btn-secondary btn-sm" onClick={handleCsvExport}>
          <Download size={14} />
          <span>Export Attendance CSV</span>
        </button>
      </div>

      <div className="stats-grid four-cols">
        <div className="stat-card">
          <div className="stat-label">
            <Users size={15} />
            <span>Confirmed Seats</span>
          </div>
          <div className="stat-value">
            {confirmedTotal}
            <span className="stat-pct"> / {stats.capacity || "—"}</span>
          </div>
        </div>
        <div className="stat-card stat-green">
          <div className="stat-label">
            <CheckCircle2 size={15} />
            <span>Checked In</span>
          </div>
          <div className="stat-value">
            {stats.checked_in} <span className="stat-pct">({attendancePct}%)</span>
          </div>
        </div>
        <div className="stat-card stat-amber">
          <div className="stat-label">
            <UserX size={15} />
            <span>No-Shows / Pending</span>
          </div>
          <div className="stat-value">{stats.no_shows}</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">
            <Clock size={15} />
            <span>Waitlisted</span>
          </div>
          <div className="stat-value">{stats.waitlisted}</div>
        </div>
      </div>

      <div className="panel">
        <div className="panel-header row-between">
          <div>
            <span className="eyebrow">Organizer Gate Desk — {event?.title}</span>
            <h2>QR & Manual Check-In</h2>
          </div>

          {detectorSupported && (
            <button
              type="button"
              className={`btn btn-sm ${cameraOpen ? "btn-danger" : "btn-secondary"}`}
              onClick={() => setCameraOpen((v) => !v)}
            >
              {cameraOpen ? <CameraOff size={15} /> : <Camera size={15} />}
              <span>{cameraOpen ? "Close Scanner" : "Scan QR Camera"}</span>
            </button>
          )}
        </div>

        {cameraOpen && (
          <div className="camera-box">
            <video ref={videoRef} className="camera-video" muted playsInline />
            <p className="muted">Point camera at a student&apos;s signed QR pass.</p>
          </div>
        )}

        <form className="checkin-bar" onSubmit={handleQuickCheckIn}>
          <div className="input-icon-wrap">
            <ScanLine size={18} />
            <input
              type="text"
              placeholder="Paste signed QR token (QPASS1...), Pass Code, Roll Number, or Email"
              value={scanInput}
              onChange={(e) => setScanInput(e.target.value)}
            />
          </div>
          <button
            type="submit"
            className="btn btn-primary"
            disabled={scanning || !scanInput.trim()}
          >
            {scanning ? "Verifying..." : "Check In"}
          </button>
        </form>

        {banner && (
          <div className={`alert alert-${banner.type}`}>
            {banner.type === "error" ? <AlertCircle size={18} /> : <CheckCircle2 size={18} />}
            <span>{banner.message}</span>
          </div>
        )}
      </div>

      <div className="panel">
        <div className="toolbar">
          <div className="input-icon-wrap toolbar-search">
            <Search size={16} />
            <input
              type="search"
              placeholder="Manual fallback: search name, roll no., email, branch, pass code..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>

          <div className="filter-pills">
            {[
              { label: "All", value: "" },
              { label: "Registered", value: "REGISTERED" },
              { label: "Checked In", value: "CHECKED_IN" },
              { label: "Waitlisted", value: "WAITLISTED" },
              { label: "Cancelled", value: "CANCELLED" },
            ].map((opt) => (
              <button
                key={opt.label}
                type="button"
                className={`pill-btn ${statusFilter === opt.value ? "pill-active" : ""}`}
                onClick={() => setStatusFilter(opt.value)}
              >
                {opt.label}
              </button>
            ))}

            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => fetchList()}
              disabled={loading}
            >
              <RefreshCw size={14} className={loading ? "spin" : ""} />
              <span>Refresh</span>
            </button>
          </div>
        </div>

        <div className="table-meta">
          <span>
            Showing <strong>{displayedItems.length}</strong> of{" "}
            <strong>{isOnline ? totalMatching : displayedItems.length}</strong> attendees
          </span>
        </div>

        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Student</th>
                <th>Roll No.</th>
                <th>Branch</th>
                <th>Pass Code</th>
                <th>Status</th>
                <th>Checked In</th>
                <th className="align-right">Action</th>
              </tr>
            </thead>
            <tbody>
              {loading && displayedItems.length === 0 ? (
                <tr>
                  <td colSpan={7} className="empty-cell">
                    Loading attendees...
                  </td>
                </tr>
              ) : displayedItems.length === 0 ? (
                <tr>
                  <td colSpan={7} className="empty-cell">
                    No matching registrations found.
                  </td>
                </tr>
              ) : (
                displayedItems.map((reg) => {
                  const isIn = reg.status === "CHECKED_IN";
                  const isWait = reg.status === "WAITLISTED";
                  const isCancelled = reg.status === "CANCELLED";
                  const isBusy = busyId === reg.id;
                  return (
                    <tr key={reg.id}>
                      <td>
                        <div className="cell-primary">{reg.name}</div>
                        <div className="cell-sub">{reg.email}</div>
                      </td>
                      <td className="mono">{reg.roll_number}</td>
                      <td>
                        <div>{reg.branch}</div>
                        {reg.year && <div className="cell-sub">{reg.year}</div>}
                      </td>
                      <td className="mono">{reg.pass_code}</td>
                      <td>
                        <span
                          className={`status-badge sm ${
                            isIn
                              ? "status-in"
                              : isWait
                              ? "status-waitlist"
                              : isCancelled
                              ? "status-cancelled"
                              : "status-wait"
                          }`}
                        >
                          {isWait ? `WAITLIST #${reg.waitlist_position || "?"}` : reg.status}
                        </span>
                      </td>
                      <td>
                        <div className="cell-sub">{formatTime(reg.checked_in_at)}</div>
                        {reg.checked_in_by && (
                          <div className="cell-sub">by {reg.checked_in_by}</div>
                        )}
                      </td>
                      <td className="align-right">
                        {isIn ? (
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm"
                            disabled={isBusy || !isOnline}
                            onClick={() => handleRowUndo(reg)}
                          >
                            <RotateCcw size={14} />
                            <span>{isBusy ? "..." : "Undo"}</span>
                          </button>
                        ) : isWait || isCancelled ? (
                          <span className="cell-sub">—</span>
                        ) : (
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            disabled={isBusy}
                            onClick={() => handleRowCheckIn(reg)}
                          >
                            <CheckCircle2 size={14} />
                            <span>{isBusy ? "..." : "Check In"}</span>
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
