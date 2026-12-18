import { getApp, getApps, initializeApp, type FirebaseApp } from "firebase/app";
import {
  GoogleAuthProvider,
  getAuth,
  onAuthStateChanged,
  signInWithPopup,
  signOut,
  type User as FirebaseUser,
} from "firebase/auth";

export type GoogleProfileInfo = {
  email: string;
  name: string;
  picture: string | null;
};

// Default Firebase Web App config (public client identifiers) with Vite env overrides.
// Neon PostgreSQL remains the sole application database and source of truth.
const firebaseConfig = {
  apiKey: import.meta.env.VITE_FIREBASE_API_KEY?.trim() || "AIzaSyA4Cbm7C9FtaLRvl67SOerB2VJOkbGlDTA",
  authDomain: import.meta.env.VITE_FIREBASE_AUTH_DOMAIN?.trim() || "elite-portal-bacd9.firebaseapp.com",
  projectId: import.meta.env.VITE_FIREBASE_PROJECT_ID?.trim() || "elite-portal-bacd9",
  storageBucket: import.meta.env.VITE_FIREBASE_STORAGE_BUCKET?.trim() || "elite-portal-bacd9.firebasestorage.app",
  messagingSenderId: import.meta.env.VITE_FIREBASE_MESSAGING_SENDER_ID?.trim() || "820565948818",
  appId: import.meta.env.VITE_FIREBASE_APP_ID?.trim() || "1:820565948818:web:9905b5afac7ec2624b294b",
  measurementId: import.meta.env.VITE_FIREBASE_MEASUREMENT_ID?.trim() || "G-1P3PNR5Y2G",
};

export function isFirebaseConfigured(): boolean {
  return Boolean(
    firebaseConfig.apiKey &&
      firebaseConfig.authDomain &&
      firebaseConfig.projectId &&
      firebaseConfig.appId
  );
}

function getFirebaseApp(): FirebaseApp {
  if (!isFirebaseConfigured()) {
    throw new Error(
      "Google Sign-In is not configured yet. Please contact your administrator."
    );
  }
  return getApps().length > 0 ? getApp() : initializeApp(firebaseConfig);
}

export function mapFirebaseAuthError(error: unknown): string {
  const code = (error as { code?: string } | null)?.code || "";
  switch (code) {
    case "auth/popup-closed-by-user":
    case "auth/cancelled-popup-request":
      return "Google sign-in was cancelled. Please select your account to continue.";
    case "auth/popup-blocked":
      return "Your browser blocked the Google sign-in popup. Please allow popups and try again.";
    case "auth/network-request-failed":
      return "Network error while contacting Google Sign-In. Please check your connection.";
    case "auth/unauthorized-domain":
      return "This domain is not authorized for Google Sign-In. Please contact your administrator.";
    case "auth/user-disabled":
      return "This Google account has been disabled.";
    default:
      if (error instanceof Error && error.message && !error.message.includes("Firebase:")) {
        return error.message;
      }
      return "Unable to complete Google Sign-In. Please try again.";
  }
}

export async function signInWithGoogleAndGetIdToken(): Promise<string> {
  const app = getFirebaseApp();
  const auth = getAuth(app);
  const provider = new GoogleAuthProvider();
  provider.setCustomParameters({ prompt: "select_account" });

  const credential = await signInWithPopup(auth, provider);
  return credential.user.getIdToken(true);
}

function waitForFirebaseUser(): Promise<FirebaseUser | null> {
  if (!isFirebaseConfigured()) return Promise.resolve(null);
  const auth = getAuth(getFirebaseApp());
  if (auth.currentUser) return Promise.resolve(auth.currentUser);
  return new Promise((resolve) => {
    const timer = window.setTimeout(() => {
      unsub();
      resolve(auth.currentUser);
    }, 2500);
    const unsub = onAuthStateChanged(auth, (fbUser) => {
      window.clearTimeout(timer);
      unsub();
      resolve(fbUser);
    });
  });
}

export async function getFirebaseCurrentUserIdToken(): Promise<{
  idToken: string;
  googleProfile: GoogleProfileInfo;
} | null> {
  const fbUser = await waitForFirebaseUser();
  if (!fbUser || !fbUser.email) return null;
  const idToken = await fbUser.getIdToken(true);
  return {
    idToken,
    googleProfile: {
      email: fbUser.email,
      name: fbUser.displayName || "",
      picture: fbUser.photoURL || null,
    },
  };
}

export async function signOutFirebase(): Promise<void> {
  if (!isFirebaseConfigured() || getApps().length === 0) return;
  try {
    const auth = getAuth(getApp());
    await signOut(auth);
  } catch {
    // Ignore client Firebase sign-out errors during cleanup.
  }
}
