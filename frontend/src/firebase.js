import { getApps, initializeApp } from "firebase/app";
import {
  GoogleAuthProvider,
  getAuth,
  onAuthStateChanged,
  signInWithPopup,
  signOut,
} from "firebase/auth";

let cachedAuth = null;

export function initFirebaseAuth(firebaseConfig) {
  if (cachedAuth) return cachedAuth;

  const existingApps = getApps();
  const app = existingApps.length > 0 ? existingApps[0] : initializeApp(firebaseConfig);
  cachedAuth = getAuth(app);
  return cachedAuth;
}

export async function signInWithGooglePopup(auth) {
  const provider = new GoogleAuthProvider();
  provider.setCustomParameters({ prompt: "select_account" });
  const credential = await signInWithPopup(auth, provider);
  const idToken = await credential.user.getIdToken(true);
  return { firebaseUser: credential.user, idToken };
}

export async function signOutFirebase(auth) {
  if (auth) {
    await signOut(auth);
  }
}

export { onAuthStateChanged };
