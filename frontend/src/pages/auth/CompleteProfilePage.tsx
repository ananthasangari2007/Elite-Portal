import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertCircle, ArrowRight, CheckCircle2, Github, Globe, Linkedin, LogOut, Mail, Phone, User as UserIcon } from "lucide-react";
import { PORTAL_HOME, useAuth } from "../../lib/auth";
import { getFirebaseCurrentUserIdToken } from "../../lib/firebase";
import { Spinner } from "../../components/ui";
import { ThemeToggle } from "../../components/ui/ThemeToggle";

const DEPARTMENTS = [
  "CSE",
  "IT",
  "AI&DS",
  "ECE",
  "EEE",
  "MECH",
  "CIVIL",
  "CSBS",
  "Other",
];

export default function CompleteProfilePage() {
  const { user, loading, pendingOnboarding, completeProfile, clearPendingOnboarding, logout } = useAuth();
  const navigate = useNavigate();

  const [checkingFirebase, setCheckingFirebase] = useState(true);
  const [googleEmail, setGoogleEmail] = useState("");
  const [googlePicture, setGooglePicture] = useState<string | null>(null);

  const [name, setName] = useState("");
  const [registerNumber, setRegisterNumber] = useState("");
  const [department, setDepartment] = useState("");
  const [customDepartment, setCustomDepartment] = useState("");
  const [year, setYear] = useState<string>("1");
  const [section, setSection] = useState("");
  const [phoneNumber, setPhoneNumber] = useState("");
  const [linkedinUrl, setLinkedinUrl] = useState("");
  const [githubUrl, setGithubUrl] = useState("");
  const [leetcodeUrl, setLeetcodeUrl] = useState("");

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (loading) return;
    if (user && (user.role !== "student" || user.profile_completed)) {
      navigate(PORTAL_HOME[user.role], { replace: true });
      return;
    }

    let active = true;
    (async () => {
      const existing = pendingOnboarding?.existingProfile;
      const gp = pendingOnboarding?.googleProfile;
      if (gp?.email) {
        setGoogleEmail(gp.email);
        setGooglePicture(gp.picture || null);
        setName(existing?.name || gp.name || "");
      } else if (user) {
        setGoogleEmail(user.email);
        setGooglePicture(user.avatar_url || null);
        setName(user.name || "");
      }

      if (existing) {
        if (existing.register_number) setRegisterNumber(existing.register_number);
        if (existing.department) {
          if (DEPARTMENTS.includes(existing.department)) {
            setDepartment(existing.department);
          } else {
            setDepartment("Other");
            setCustomDepartment(existing.department);
          }
        }
        if (existing.year) setYear(String(existing.year));
        if (existing.section) setSection(existing.section);
        if (existing.phone_number) setPhoneNumber(existing.phone_number);
        if (existing.linkedin_url) setLinkedinUrl(existing.linkedin_url);
        if (existing.github_url) setGithubUrl(existing.github_url);
        if (existing.leetcode_url) setLeetcodeUrl(existing.leetcode_url);
      }

      if (!gp?.email && !user) {
        const fb = await getFirebaseCurrentUserIdToken();
        if (!active) return;
        if (fb?.googleProfile?.email) {
          setGoogleEmail(fb.googleProfile.email);
          setGooglePicture(fb.googleProfile.picture);
          setName((prev) => prev || fb.googleProfile.name || "");
        } else {
          navigate("/login", { replace: true });
          return;
        }
      }

      if (active) setCheckingFirebase(false);
    })();

    return () => {
      active = false;
    };
  }, [loading, user, pendingOnboarding, navigate]);

  async function handleSwitchAccount() {
    if (user) {
      await logout();
    } else {
      await clearPendingOnboarding();
    }
    navigate("/login", { replace: true });
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);

    const cleanName = name.trim();
    const cleanReg = registerNumber.replace(/\s+/g, "").toUpperCase();
    const resolvedDept = department === "Other" ? customDepartment.trim() : department.trim();
    const parsedYear = Number(year);

    if (cleanName.length < 2) {
      setError("Please enter your full name (at least 2 characters).");
      return;
    }
    if (cleanReg.length < 3) {
      setError("Please enter a valid register number.");
      return;
    }
    if (!resolvedDept) {
      setError("Please select or enter your department.");
      return;
    }
    if (!Number.isInteger(parsedYear) || parsedYear < 1 || parsedYear > 6) {
      setError("Please select a valid year of study.");
      return;
    }

    setBusy(true);
    try {
      const completedUser = await completeProfile({
        name: cleanName,
        register_number: cleanReg,
        department: resolvedDept,
        year: parsedYear,
        section: section.trim() || undefined,
        phone_number: phoneNumber.trim() || undefined,
        linkedin_url: linkedinUrl.trim() || undefined,
        github_url: githubUrl.trim() || undefined,
        leetcode_url: leetcodeUrl.trim() || undefined,
        remember: true,
      });
      // New students pick their domains (up to 2 optional) right after the profile step.
      const needsDomains = completedUser.role === "student" && !completedUser.domain_selection_completed;
      navigate(needsDomains ? "/student/domains" : PORTAL_HOME[completedUser.role], { replace: true });
    } catch (err: any) {
      setError(err?.message || "Could not save your profile. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  if (loading || checkingFirebase) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#F7F6F2] dark:bg-[#0B1120]">
        <Spinner className="h-8 w-8 text-[#16284C] dark:text-sky-400" />
      </div>
    );
  }

  return (
    <div className="relative flex min-h-screen flex-col items-center justify-center bg-[#F7F6F2] px-4 py-10 transition-colors duration-200 dark:bg-[#0B1120]">
      <div className="w-full max-w-xl">
        <div className="relative rounded-[24px] border border-slate-200/80 bg-white p-7 shadow-[0_12px_36px_-10px_rgba(15,23,42,0.08)] sm:p-9 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <img
                src="/fxec-logo.png"
                alt="Francis Xavier Engineering College"
                className="h-11 w-auto object-contain"
              />
              <div>
                <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Elite Portal · Student Onboarding
                </p>
                <h1 className="text-xl font-bold text-slate-900 dark:text-white">
                  Complete your profile
                </h1>
              </div>
            </div>
            <ThemeToggle />
          </div>

          {/* Verified Google Identity Card */}
          <div className="mt-6 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200/80 bg-slate-50/80 p-4 dark:border-slate-800 dark:bg-slate-800/60">
            <div className="flex items-center gap-3 min-w-0">
              {googlePicture ? (
                <img
                  src={googlePicture}
                  alt={name || "Google profile"}
                  className="h-12 w-12 shrink-0 rounded-full border border-slate-200 object-cover dark:border-slate-700"
                />
              ) : (
                <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-[#16284C]/10 text-[#16284C] dark:bg-sky-500/20 dark:text-sky-300">
                  <UserIcon className="h-6 w-6" />
                </div>
              )}
              <div className="min-w-0">
                <p className="inline-flex items-center gap-1.5 text-xs font-semibold text-emerald-700 dark:text-emerald-400">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  Google account verified
                </p>
                <p className="mt-0.5 flex items-center gap-1.5 truncate text-sm font-medium text-slate-800 dark:text-slate-100">
                  <Mail className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                  <span className="truncate">{googleEmail}</span>
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={handleSwitchAccount}
              disabled={busy}
              className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium text-slate-500 transition hover:bg-slate-200/60 hover:text-slate-800 dark:text-slate-400 dark:hover:bg-slate-700 dark:hover:text-slate-100"
            >
              <LogOut className="h-3.5 w-3.5" />
              Switch account
            </button>
          </div>

          <form onSubmit={handleSubmit} className="mt-6 space-y-5" noValidate>
            {error && (
              <div
                role="alert"
                className="flex items-start gap-2.5 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700 dark:border-red-900/60 dark:bg-red-950/50 dark:text-red-300"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{error}</span>
              </div>
            )}

            <div>
              <p className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
                Academic Details (Required)
              </p>
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="sm:col-span-2">
                  <label htmlFor="profile-name" className="label dark:text-slate-200">
                    Full Name <span className="text-red-500">*</span>
                  </label>
                  <input
                    id="profile-name"
                    type="text"
                    className="input dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                    placeholder="Enter your full name"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    disabled={busy}
                    required
                  />
                </div>

                <div>
                  <label htmlFor="profile-reg" className="label dark:text-slate-200">
                    Register Number <span className="text-red-500">*</span>
                  </label>
                  <input
                    id="profile-reg"
                    type="text"
                    className="input uppercase dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                    placeholder="e.g. FXEC2025CS001"
                    value={registerNumber}
                    onChange={(e) => setRegisterNumber(e.target.value)}
                    disabled={busy}
                    required
                  />
                </div>

                <div>
                  <label htmlFor="profile-dept" className="label dark:text-slate-200">
                    Department <span className="text-red-500">*</span>
                  </label>
                  <select
                    id="profile-dept"
                    className="input dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                    value={department}
                    onChange={(e) => setDepartment(e.target.value)}
                    disabled={busy}
                    required
                  >
                    <option value="">Select department</option>
                    {DEPARTMENTS.map((dept) => (
                      <option key={dept} value={dept}>
                        {dept}
                      </option>
                    ))}
                  </select>
                </div>

                {department === "Other" && (
                  <div className="sm:col-span-2">
                    <label htmlFor="profile-dept-other" className="label dark:text-slate-200">
                      Specify Department <span className="text-red-500">*</span>
                    </label>
                    <input
                      id="profile-dept-other"
                      type="text"
                      className="input dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                      placeholder="Enter your department"
                      value={customDepartment}
                      onChange={(e) => setCustomDepartment(e.target.value)}
                      disabled={busy}
                      required
                    />
                  </div>
                )}

                <div>
                  <label htmlFor="profile-year" className="label dark:text-slate-200">
                    Year of Study <span className="text-red-500">*</span>
                  </label>
                  <select
                    id="profile-year"
                    className="input dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                    value={year}
                    onChange={(e) => setYear(e.target.value)}
                    disabled={busy}
                    required
                  >
                    <option value="1">1st Year</option>
                    <option value="2">2nd Year</option>
                    <option value="3">3rd Year</option>
                    <option value="4">4th Year</option>
                  </select>
                </div>

                <div>
                  <label htmlFor="profile-section" className="label dark:text-slate-200">
                    Section <span className="text-xs font-normal text-slate-400">(Optional)</span>
                  </label>
                  <input
                    id="profile-section"
                    type="text"
                    className="input uppercase dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                    placeholder="e.g. A"
                    maxLength={10}
                    value={section}
                    onChange={(e) => setSection(e.target.value)}
                    disabled={busy}
                  />
                </div>
              </div>
            </div>

            <div className="border-t border-slate-100 pt-4 dark:border-slate-800">
              <p className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
                Contact &amp; Coding Profiles (Optional)
              </p>
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label htmlFor="profile-phone" className="label flex items-center gap-1.5 dark:text-slate-200">
                    <Phone className="h-3.5 w-3.5 text-slate-400" />
                    Phone Number
                  </label>
                  <input
                    id="profile-phone"
                    type="tel"
                    className="input dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                    placeholder="+91 9876543210"
                    value={phoneNumber}
                    onChange={(e) => setPhoneNumber(e.target.value)}
                    disabled={busy}
                  />
                </div>

                <div>
                  <label htmlFor="profile-linkedin" className="label flex items-center gap-1.5 dark:text-slate-200">
                    <Linkedin className="h-3.5 w-3.5 text-[#0A66C2]" />
                    LinkedIn URL
                  </label>
                  <input
                    id="profile-linkedin"
                    type="url"
                    className="input dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                    placeholder="https://linkedin.com/in/username"
                    value={linkedinUrl}
                    onChange={(e) => setLinkedinUrl(e.target.value)}
                    disabled={busy}
                  />
                </div>

                <div>
                  <label htmlFor="profile-github" className="label flex items-center gap-1.5 dark:text-slate-200">
                    <Github className="h-3.5 w-3.5 text-slate-600 dark:text-slate-300" />
                    GitHub URL
                  </label>
                  <input
                    id="profile-github"
                    type="url"
                    className="input dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                    placeholder="https://github.com/username"
                    value={githubUrl}
                    onChange={(e) => setGithubUrl(e.target.value)}
                    disabled={busy}
                  />
                </div>

                <div>
                  <label htmlFor="profile-leetcode" className="label flex items-center gap-1.5 dark:text-slate-200">
                    <Globe className="h-3.5 w-3.5 text-amber-600" />
                    LeetCode URL
                  </label>
                  <input
                    id="profile-leetcode"
                    type="url"
                    className="input dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                    placeholder="https://leetcode.com/u/username"
                    value={leetcodeUrl}
                    onChange={(e) => setLeetcodeUrl(e.target.value)}
                    disabled={busy}
                  />
                </div>
              </div>
            </div>

            <button
              type="submit"
              disabled={busy}
              className="btn w-full rounded-xl bg-[#16284C] py-3 text-sm font-semibold text-white shadow-md shadow-[#16284C]/20 transition hover:bg-[#1E3563] focus:ring-[#16284C]/30 dark:bg-sky-600 dark:hover:bg-sky-500"
            >
              {busy ? (
                <>
                  <Spinner className="h-4 w-4 text-white" />
                  <span>Saving profile…</span>
                </>
              ) : (
                <>
                  <span>Complete Profile &amp; Continue</span>
                  <ArrowRight className="h-4 w-4" />
                </>
              )}
            </button>
          </form>
        </div>

        <p className="mt-6 text-center text-xs text-slate-500 dark:text-slate-400">
          © 2027 Francis Xavier Engineering College
        </p>
      </div>
    </div>
  );
}
