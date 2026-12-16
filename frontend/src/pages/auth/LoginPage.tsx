import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  ClipboardCheck,
  Eye,
  EyeOff,
  Lock,
  Mail,
  Shield,
  ShieldCheck,
  UserCog,
  X,
} from "lucide-react";
import { PORTAL_HOME, useAuth } from "../../lib/auth";
import { isFirebaseConfigured } from "../../lib/firebase";
import { Spinner } from "../../components/ui";
import { ThemeToggle } from "../../components/ui/ThemeToggle";

type PrivilegedPortal = "assessment" | "admin";

function GoogleLogo() {
  return (
    <svg className="h-5 w-5 shrink-0" viewBox="0 0 24 24" aria-hidden="true">
      <path
        fill="#4285F4"
        d="M23.745 12.27c0-.79-.07-1.54-.19-2.27H12v4.51h6.6c-.29 1.52-1.14 2.82-2.4 3.68v3.05h3.88c2.27-2.09 3.665-5.17 3.665-8.97z"
      />
      <path
        fill="#34A853"
        d="M12 24c3.24 0 5.95-1.08 7.93-2.91l-3.88-3.05c-1.08.72-2.45 1.16-4.05 1.16-3.12 0-5.77-2.11-6.72-4.96H1.29v3.14C3.26 21.3 7.31 24 12 24z"
      />
      <path
        fill="#FBBC05"
        d="M5.28 14.24c-.24-.72-.38-1.49-.38-2.24s.14-1.52.38-2.24V6.62H1.29C.47 8.24 0 10.06 0 12s.47 3.76 1.29 5.38l3.99-3.14z"
      />
      <path
        fill="#EA4335"
        d="M12 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C17.95 1.19 15.24 0 12 0 7.31 0 3.26 2.7 1.29 6.62l3.99 3.14c.95-2.85 3.6-4.96 6.72-4.96z"
      />
    </svg>
  );
}

export default function LoginPage() {
  const { user, login, loginWithGoogle } = useAuth();
  const navigate = useNavigate();

  // Primary card state
  const [googleBusy, setGoogleBusy] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [emailBusy, setEmailBusy] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  // Discreet privileged access dropdown & modal state (Assessment Login / Admin Login)
  const [menuOpen, setMenuOpen] = useState(false);
  const [activePortal, setActivePortal] = useState<PrivilegedPortal | null>(null);
  const [modalVisible, setModalVisible] = useState(false);
  const [modalEmail, setModalEmail] = useState("");
  const [modalPassword, setModalPassword] = useState("");
  const [modalShowPassword, setModalShowPassword] = useState(false);
  const [modalRemember, setModalRemember] = useState(true);
  const [modalBusy, setModalBusy] = useState(false);
  const [modalError, setModalError] = useState<string | null>(null);

  const menuContainerRef = useRef<HTMLDivElement | null>(null);
  const modalEmailInputRef = useRef<HTMLInputElement | null>(null);
  const firebaseReady = isFirebaseConfigured();

  useEffect(() => {
    if (user) {
      if (user.role === "student" && !user.profile_completed) {
        navigate("/complete-profile", { replace: true });
      } else {
        navigate(PORTAL_HOME[user.role], { replace: true });
      }
    }
  }, [user, navigate]);

  // Close privileged menu on outside click or Escape
  useEffect(() => {
    if (!menuOpen) return;
    function onPointerDown(e: MouseEvent) {
      if (menuContainerRef.current && !menuContainerRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    }
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") setMenuOpen(false);
    }
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [menuOpen]);

  // Manage privileged login modal transitions & Escape key
  useEffect(() => {
    if (!activePortal) return;
    const frame = requestAnimationFrame(() => setModalVisible(true));
    const timer = window.setTimeout(() => modalEmailInputRef.current?.focus(), 100);
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape" && !modalBusy) closeModal();
    }
    document.addEventListener("keydown", onKeyDown);
    document.body.style.overflow = "hidden";
    return () => {
      cancelAnimationFrame(frame);
      window.clearTimeout(timer);
      document.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = "";
    };
  }, [activePortal, modalBusy]);

  function openPrivilegedModal(portal: PrivilegedPortal) {
    setMenuOpen(false);
    setAuthError(null);
    setModalError(null);
    setModalEmail("");
    setModalPassword("");
    setModalShowPassword(false);
    setActivePortal(portal);
  }

  function closeModal() {
    if (modalBusy) return;
    setModalVisible(false);
    window.setTimeout(() => {
      setActivePortal(null);
      setModalError(null);
    }, 160);
  }

  async function handleGoogleSignIn() {
    setAuthError(null);
    setSuccessMessage(null);
    setGoogleBusy(true);
    try {
      const outcome = await loginWithGoogle(true);
      if (outcome.status === "profile_required") {
        navigate("/complete-profile", { replace: true });
        return;
      }
      setSuccessMessage(`Signed in as ${outcome.user.name}. Redirecting…`);
      navigate(outcome.redirect, { replace: true });
    } catch (err: any) {
      setAuthError(err?.message || "Unable to sign in with Google. Please try again.");
    } finally {
      setGoogleBusy(false);
    }
  }

  async function handleEmailPasswordSubmit(e: React.FormEvent) {
    e.preventDefault();
    setAuthError(null);
    setSuccessMessage(null);

    const cleanEmail = email.trim();
    if (!cleanEmail || !cleanEmail.includes("@")) {
      setAuthError("Please enter a valid email address.");
      return;
    }
    if (!password) {
      setAuthError("Please enter your password.");
      return;
    }

    setEmailBusy(true);
    try {
      const signedIn = await login(cleanEmail, password, "staff", true);
      setSuccessMessage(`Signed in as ${signedIn.name}. Redirecting…`);
      navigate(PORTAL_HOME[signedIn.role], { replace: true });
    } catch (err: any) {
      setAuthError(err?.message || "Incorrect email or password. Please try again.");
    } finally {
      setEmailBusy(false);
    }
  }

  async function handlePrivilegedModalSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!activePortal) return;

    const cleanEmail = modalEmail.trim();
    if (!cleanEmail || !cleanEmail.includes("@")) {
      setModalError("Please enter a valid email address.");
      return;
    }
    if (!modalPassword) {
      setModalError("Please enter your password.");
      return;
    }

    setModalBusy(true);
    setModalError(null);
    try {
      const signedIn = await login(cleanEmail, modalPassword, activePortal, modalRemember);
      setActivePortal(null);
      navigate(PORTAL_HOME[signedIn.role], { replace: true });
    } catch (err: any) {
      setModalError(err?.message || "Incorrect email or password. Please try again.");
    } finally {
      setModalBusy(false);
    }
  }

  const portalCopy =
    activePortal === "admin"
      ? {
          title: "Admin Login",
          subtitle: "System administration, users, domains, and audit controls.",
          badge: "Administrator Access",
          icon: UserCog,
          placeholder: "admin@elite.edu",
        }
      : {
          title: "Assessment Login",
          subtitle: "Unified workspace for Domain and Faculty Coordinators.",
          badge: "Coordinator Access",
          icon: ClipboardCheck,
          placeholder: "assessment@elite.edu",
        };

  const anyBusy = googleBusy || emailBusy;

  return (
    <div className="relative flex min-h-screen flex-col items-center justify-center overflow-x-hidden bg-[#F7F6F2] px-4 py-8 transition-colors duration-200 sm:px-6 dark:bg-[#0B1120]">
      {/* Very subtle warm neutral ambient depth */}
      <div
        aria-hidden="true"
        className="pointer-events-none fixed inset-0 opacity-70 dark:opacity-35"
        style={{
          background:
            "radial-gradient(640px 420px at 18% 58%, rgba(203, 213, 225, 0.35), transparent 70%), radial-gradient(580px 420px at 85% 42%, rgba(226, 232, 240, 0.45), transparent 70%)",
        }}
      />

      <main className="relative z-10 w-full max-w-[430px]">
        <div className="relative rounded-[24px] border border-slate-200/80 bg-white px-6 py-8 shadow-[0_14px_40px_-14px_rgba(15,23,42,0.09)] transition-colors duration-200 sm:px-9 sm:py-10 dark:border-slate-800 dark:bg-slate-900 dark:shadow-[0_20px_50px_-16px_rgba(0,0,0,0.6)]">
          {/* Top-right controls: discreet privileged menu + light/dark mode toggle */}
          <div className="absolute right-5 top-5 flex items-center gap-2 sm:right-6 sm:top-6">
            <div ref={menuContainerRef} className="relative">
              <button
                type="button"
                onClick={() => setMenuOpen((prev) => !prev)}
                aria-label="Privileged access options"
                aria-haspopup="menu"
                aria-expanded={menuOpen}
                title="Assessment & Admin Login"
                className="flex h-8 w-8 items-center justify-center rounded-full border border-slate-200/90 bg-slate-50 text-slate-400 transition hover:border-slate-300 hover:bg-slate-100 hover:text-[#16284C] focus:outline-none focus:ring-2 focus:ring-[#16284C]/25 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-400 dark:hover:text-slate-200"
              >
                <Shield className="h-3.5 w-3.5" />
              </button>

              <div
                role="menu"
                aria-label="Privileged login options"
                className={`absolute right-0 z-20 mt-2 w-60 origin-top-right rounded-2xl border border-slate-200 bg-white p-1.5 shadow-xl shadow-slate-900/10 transition-all duration-150 dark:border-slate-700 dark:bg-slate-800 ${
                  menuOpen
                    ? "pointer-events-auto translate-y-0 scale-100 opacity-100"
                    : "pointer-events-none -translate-y-1 scale-95 opacity-0"
                }`}
              >
                <p className="px-3 py-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  Authorized Access
                </p>
                <button
                  type="button"
                  role="menuitem"
                  tabIndex={menuOpen ? 0 : -1}
                  onClick={() => openPrivilegedModal("assessment")}
                  className="flex w-full items-center gap-3 rounded-xl px-3 py-2 text-left transition hover:bg-slate-50 focus:bg-slate-50 focus:outline-none dark:hover:bg-slate-700/60"
                >
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#16284C]/10 text-[#16284C] dark:bg-sky-500/20 dark:text-sky-300">
                    <ClipboardCheck className="h-4 w-4" />
                  </span>
                  <span className="min-w-0">
                    <span className="block text-sm font-medium text-slate-800 dark:text-slate-100">
                      Assessment Login
                    </span>
                    <span className="block text-[11px] text-slate-400">
                      Domain &amp; Faculty Coordinators
                    </span>
                  </span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  tabIndex={menuOpen ? 0 : -1}
                  onClick={() => openPrivilegedModal("admin")}
                  className="mt-0.5 flex w-full items-center gap-3 rounded-xl px-3 py-2 text-left transition hover:bg-slate-50 focus:bg-slate-50 focus:outline-none dark:hover:bg-slate-700/60"
                >
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#16284C]/10 text-[#16284C] dark:bg-sky-500/20 dark:text-sky-300">
                    <UserCog className="h-4 w-4" />
                  </span>
                  <span className="min-w-0">
                    <span className="block text-sm font-medium text-slate-800 dark:text-slate-100">
                      Admin Login
                    </span>
                    <span className="block text-[11px] text-slate-400">
                      Platform Administration
                    </span>
                  </span>
                </button>
              </div>
            </div>

            <ThemeToggle />
          </div>

          {/* FXEC Logo & Centered Title */}
          <div className="mt-3 flex flex-col items-center text-center">
            <img
              src="/fxec-logo.png"
              alt="Francis Xavier Engineering College"
              className="h-16 w-auto object-contain select-none"
            />
            <h1 className="mt-4 text-2xl font-bold tracking-tight text-[#111827] sm:text-[26px] dark:text-white">
              Sign in to Elite Portal
            </h1>
            <p className="mt-1.5 text-sm font-normal text-slate-500 dark:text-slate-400">
              Learn · Practice · Assess · Conquer
            </p>
          </div>

          {/* Status & Error Alerts */}
          {successMessage && (
            <div
              role="status"
              className="mt-6 flex items-start gap-2.5 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs font-medium text-emerald-800 dark:border-emerald-900/60 dark:bg-emerald-950/50 dark:text-emerald-300"
            >
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
              <span>{successMessage}</span>
            </div>
          )}

          {authError && (
            <div
              role="alert"
              className="mt-6 flex items-start gap-2.5 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700 dark:border-red-900/60 dark:bg-red-950/50 dark:text-red-300"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-600" />
              <span>{authError}</span>
            </div>
          )}

          {!firebaseReady && !authError && (
            <div
              role="note"
              className="mt-6 flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/50 dark:text-amber-300"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
              <span>Firebase Web App configuration is missing in environment variables.</span>
            </div>
          )}

          {/* Primary Google Authentication */}
          <div className="mt-7">
            <button
              type="button"
              onClick={handleGoogleSignIn}
              disabled={anyBusy}
              className="flex w-full items-center justify-center gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm font-semibold text-slate-800 shadow-[0_1px_2px_rgba(15,23,42,0.04)] transition duration-150 hover:border-slate-300 hover:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-[#16284C]/20 disabled:pointer-events-none disabled:opacity-60 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100 dark:hover:bg-slate-700/80"
            >
              {googleBusy ? (
                <>
                  <Spinner className="h-5 w-5 text-[#16284C] dark:text-sky-400" />
                  <span>Signing in with Google…</span>
                </>
              ) : (
                <>
                  <GoogleLogo />
                  <span>Continue with Google</span>
                </>
              )}
            </button>
          </div>

          {/* Horizontal OR Divider */}
          <div className="relative my-6 flex items-center">
            <div className="flex-grow border-t border-slate-200/80 dark:border-slate-700/80" />
            <span className="mx-3.5 shrink-0 text-[11px] font-medium uppercase tracking-wider text-slate-400">
              OR
            </span>
            <div className="flex-grow border-t border-slate-200/80 dark:border-slate-700/80" />
          </div>

          {/* Secondary Staff Email & Password Form */}
          <form onSubmit={handleEmailPasswordSubmit} className="space-y-4" noValidate>
            <div>
              <label
                htmlFor="login-email"
                className="mb-1.5 block text-xs font-semibold text-slate-700 dark:text-slate-200"
              >
                Email
              </label>
              <div className="relative">
                <Mail className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                <input
                  id="login-email"
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@francisxavier.ac.in"
                  disabled={anyBusy}
                  required
                  autoComplete="email"
                  className="w-full rounded-xl border border-slate-200 bg-slate-50/70 py-2.5 pl-10 pr-3.5 text-sm text-slate-800 placeholder:text-slate-400 transition focus:border-[#16284C] focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#16284C]/15 dark:border-slate-700 dark:bg-slate-800 dark:text-white dark:placeholder:text-slate-500 dark:focus:border-sky-500"
                />
              </div>
            </div>

            <div>
              <div className="mb-1.5 flex items-center justify-between">
                <label
                  htmlFor="login-password"
                  className="block text-xs font-semibold text-slate-700 dark:text-slate-200"
                >
                  Password
                </label>
                <Link
                  to="/forgot-password"
                  className="text-xs font-medium text-[#0284C7] hover:underline dark:text-sky-400"
                >
                  Forgot password?
                </Link>
              </div>
              <div className="relative">
                <Lock className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                <input
                  id="login-password"
                  type={showPassword ? "text" : "password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter your password"
                  disabled={anyBusy}
                  required
                  autoComplete="current-password"
                  className="w-full rounded-xl border border-slate-200 bg-slate-50/70 py-2.5 pl-10 pr-10 text-sm text-slate-800 placeholder:text-slate-400 transition focus:border-[#16284C] focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#16284C]/15 dark:border-slate-700 dark:bg-slate-800 dark:text-white dark:placeholder:text-slate-500 dark:focus:border-sky-500"
                />
                <button
                  type="button"
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  onClick={() => setShowPassword((v) => !v)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 rounded-lg p-1 text-slate-400 transition hover:text-slate-600 focus:outline-none dark:hover:text-slate-200"
                >
                  {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </div>

            <button
              type="submit"
              disabled={anyBusy}
              className="mt-1 flex w-full items-center justify-center gap-2 rounded-xl bg-[#16284C] py-3 text-sm font-semibold text-white shadow-md shadow-[#16284C]/20 transition hover:bg-[#1E3563] focus:outline-none focus:ring-2 focus:ring-[#16284C]/30 disabled:pointer-events-none disabled:opacity-60 dark:bg-[#1E3A8A] dark:hover:bg-[#2549A8]"
            >
              {emailBusy ? (
                <>
                  <Spinner className="h-4 w-4 text-white" />
                  <span>Signing in…</span>
                </>
              ) : (
                <>
                  <span>Sign in</span>
                  <ArrowRight className="h-4 w-4" />
                </>
              )}
            </button>
          </form>
        </div>

        {/* Institutional Footer */}
        <footer className="mt-6 text-center text-xs text-slate-500 dark:text-slate-400">
          © 2027 Francis Xavier Engineering College
        </footer>
      </main>

      {/* Privileged Login Modal (Assessment Login / Admin Login) */}
      {activePortal && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="privileged-login-title"
          onClick={closeModal}
          className={`fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-sm transition-opacity duration-150 ${
            modalVisible ? "opacity-100" : "opacity-0"
          }`}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className={`w-full max-w-md rounded-3xl border border-slate-200 bg-white p-7 shadow-2xl transition-all duration-150 sm:p-8 dark:border-slate-700 dark:bg-slate-900 ${
              modalVisible ? "translate-y-0 scale-100 opacity-100" : "translate-y-2 scale-95 opacity-0"
            }`}
          >
            <div className="flex items-start justify-between gap-4">
              <div className="flex items-center gap-3">
                <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-[#16284C] text-white shadow-sm">
                  <portalCopy.icon className="h-5 w-5" />
                </div>
                <div>
                  <span className="inline-flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wider text-[#16284C] dark:text-sky-400">
                    <ShieldCheck className="h-3 w-3" />
                    {portalCopy.badge}
                  </span>
                  <h2 id="privileged-login-title" className="text-lg font-bold text-slate-900 dark:text-white">
                    {portalCopy.title}
                  </h2>
                </div>
              </div>
              <button
                type="button"
                onClick={closeModal}
                disabled={modalBusy}
                aria-label="Close login modal"
                className="rounded-xl p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600 dark:hover:bg-slate-800 dark:hover:text-slate-200"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <p className="mt-2.5 text-xs text-slate-500 dark:text-slate-400">{portalCopy.subtitle}</p>

            <form onSubmit={handlePrivilegedModalSubmit} className="mt-5 space-y-4" noValidate>
              {modalError && (
                <div
                  role="alert"
                  className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700 dark:border-red-900/60 dark:bg-red-950/50 dark:text-red-300"
                >
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-600" />
                  <span>{modalError}</span>
                </div>
              )}

              <div>
                <label htmlFor="privileged-email" className="label text-xs font-semibold text-slate-700 dark:text-slate-200">
                  Email address
                </label>
                <input
                  ref={modalEmailInputRef}
                  id="privileged-email"
                  type="email"
                  className="input dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                  placeholder={portalCopy.placeholder}
                  value={modalEmail}
                  onChange={(e) => setModalEmail(e.target.value)}
                  disabled={modalBusy}
                  required
                  autoComplete="email"
                />
              </div>

              <div>
                <label htmlFor="privileged-password" className="label text-xs font-semibold text-slate-700 dark:text-slate-200">
                  Password
                </label>
                <div className="relative">
                  <input
                    id="privileged-password"
                    type={modalShowPassword ? "text" : "password"}
                    className="input pr-11 dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                    placeholder="Enter your password"
                    value={modalPassword}
                    onChange={(e) => setModalPassword(e.target.value)}
                    disabled={modalBusy}
                    required
                    autoComplete="current-password"
                  />
                  <button
                    type="button"
                    aria-label={modalShowPassword ? "Hide password" : "Show password"}
                    className="absolute right-3 top-1/2 -translate-y-1/2 rounded-lg p-1 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
                    onClick={() => setModalShowPassword((v) => !v)}
                  >
                    {modalShowPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
              </div>

              <div className="flex items-center justify-between text-xs">
                <label className="flex cursor-pointer items-center gap-2 text-slate-600 dark:text-slate-300">
                  <input
                    type="checkbox"
                    checked={modalRemember}
                    onChange={(e) => setModalRemember(e.target.checked)}
                    disabled={modalBusy}
                    className="rounded border-slate-300 text-[#16284C] focus:ring-[#16284C]"
                  />
                  <span>Remember me</span>
                </label>
                <Link to="/forgot-password" className="font-semibold text-[#16284C] hover:underline dark:text-sky-400">
                  Forgot password?
                </Link>
              </div>

              <div className="flex items-center gap-2.5 pt-1">
                <button
                  type="button"
                  onClick={closeModal}
                  disabled={modalBusy}
                  className="btn-secondary flex-1 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={modalBusy}
                  className="btn flex-[2] bg-[#16284C] py-2.5 text-sm font-semibold text-white shadow-md hover:bg-[#1E3563] dark:bg-sky-600 dark:hover:bg-sky-500"
                >
                  {modalBusy ? (
                    <>
                      <Spinner className="h-4 w-4 text-white" />
                      <span>Signing in…</span>
                    </>
                  ) : (
                    <>
                      <span>Sign in</span>
                      <ArrowRight className="h-4 w-4" />
                    </>
                  )}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
