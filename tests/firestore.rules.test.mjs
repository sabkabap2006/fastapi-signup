import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { after, before, beforeEach, describe, it } from "node:test";
import { assertFails, initializeTestEnvironment } from "@firebase/rules-unit-testing";
import { deleteDoc, doc, getDoc, setDoc, updateDoc } from "firebase/firestore";

const PROJECT_ID = "demo-campus-event";
const RULES_PATH = path.resolve(process.cwd(), "firestore.rules");

function parseEmulatorHostPort() {
  const raw = process.env.FIRESTORE_EMULATOR_HOST || "127.0.0.1:8080";
  const [host, portStr] = raw.split(":");
  return { host, port: Number(portStr) || 8080 };
}

let testEnv;

describe("Firestore Security Rules (Locked Server-Only Access)", () => {
  before(async () => {
    const { host, port } = parseEmulatorHostPort();
    testEnv = await initializeTestEnvironment({
      projectId: PROJECT_ID,
      firestore: {
        host,
        port,
        rules: fs.readFileSync(RULES_PATH, "utf8"),
      },
    });
  });

  beforeEach(async () => {
    await testEnv.clearFirestore();
    await testEnv.withSecurityRulesDisabled(async (context) => {
      const adminDb = context.firestore();
      await setDoc(doc(adminDb, "registrations", "student-uid-1"), {
        id: "student-uid-1",
        uid: "student-uid-1",
        email: "student1@example.edu",
        name: "Dummy Student",
        roll_number: "22CS001",
        branch: "CSE",
        pass_code: "PASS-DUMMY001",
        status: "REGISTERED",
      });
    });
  });

  after(async () => {
    if (testEnv) {
      await testEnv.clearFirestore();
      await testEnv.cleanup();
    }
  });

  it("TEST 1: Unauthenticated client cannot read registrations (PERMISSION_DENIED)", async () => {
    const unauthDb = testEnv.unauthenticatedContext().firestore();
    const err = await assertFails(getDoc(doc(unauthDb, "registrations", "student-uid-1")));
    assert.equal(err.code, "permission-denied");
  });

  it("TEST 2: Authenticated student cannot read registrations directly (PERMISSION_DENIED)", async () => {
    const studentDb = testEnv
      .authenticatedContext("student-uid-1", {
        email: "student1@example.edu",
        email_verified: true,
      })
      .firestore();
    const err = await assertFails(getDoc(doc(studentDb, "registrations", "student-uid-1")));
    assert.equal(err.code, "permission-denied");
  });

  it("TEST 3: Authenticated organizer cannot read registrations directly (PERMISSION_DENIED)", async () => {
    const organizerDb = testEnv
      .authenticatedContext("organizer-uid-1", {
        email: "organizer@example.edu",
        email_verified: true,
        organizer: true,
      })
      .firestore();
    const err = await assertFails(getDoc(doc(organizerDb, "registrations", "student-uid-1")));
    assert.equal(err.code, "permission-denied");
  });

  it("TEST 4: Unauthenticated client cannot create registrations directly (PERMISSION_DENIED)", async () => {
    const unauthDb = testEnv.unauthenticatedContext().firestore();
    const err = await assertFails(
      setDoc(doc(unauthDb, "registrations", "forged-uid"), {
        name: "Forged User",
        roll_number: "22CS999",
        status: "CHECKED_IN",
      })
    );
    assert.equal(err.code, "permission-denied");
  });

  it("TEST 5: Authenticated client cannot modify registration status directly (PERMISSION_DENIED)", async () => {
    const studentDb = testEnv
      .authenticatedContext("student-uid-1", {
        email: "student1@example.edu",
        email_verified: true,
      })
      .firestore();
    const err = await assertFails(
      updateDoc(doc(studentDb, "registrations", "student-uid-1"), {
        status: "CHECKED_IN",
      })
    );
    assert.equal(err.code, "permission-denied");
  });

  it("TEST 6: Authenticated client cannot delete registrations directly (PERMISSION_DENIED)", async () => {
    const studentDb = testEnv
      .authenticatedContext("student-uid-1", {
        email: "student1@example.edu",
        email_verified: true,
      })
      .firestore();
    const err = await assertFails(deleteDoc(doc(studentDb, "registrations", "student-uid-1")));
    assert.equal(err.code, "permission-denied");
  });
});
