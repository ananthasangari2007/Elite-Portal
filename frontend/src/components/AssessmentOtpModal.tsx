import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { Modal } from "./ui";
import { useToast } from "./ui/Toast";

interface OtpState {
  start_otp: string | null;
  finish_otp: string | null;
  expires_in: number;
  step_seconds: number;
}

function OtpCard({ label, hint, code, left, total }: { label: string; hint: string; code: string | null; left: number; total: number }) {
  return (
    <div className="rounded-xl bg-slate-50 p-4 text-center">
      <p className="text-xs font-semibold uppercase text-slate-500">{label}</p>
      <p className="mt-1 font-mono text-3xl tracking-widest">{code ? `${code.slice(0, 3)} ${code.slice(3)}` : "none"}</p>
      {code && (
        <>
          <div className="mx-auto mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
            <div
              className={`h-full transition-all duration-1000 ease-linear ${left <= 3 ? "bg-red-500" : "bg-brand-600"}`}
              style={{ width: `${(left / total) * 100}%` }}
            />
          </div>
          <p className="mt-1 text-xs text-slate-500">New code in {left}s</p>
        </>
      )}
      <p className="mt-1 text-xs text-slate-400">{hint}</p>
    </div>
  );
}

export function AssessmentOtpModal({
  assessmentId,
  kind,
  onClose,
}: {
  assessmentId: number | null;
  kind: "start" | "finish";
  onClose: () => void;
}) {
  const { push } = useToast();
  const [otps, setOtps] = useState<OtpState | null>(null);
  const [left, setLeft] = useState(0);
  const [busy, setBusy] = useState(false);
  const timer = useRef<number | undefined>(undefined);

  function apply(res: OtpState) {
    setOtps(res);
    setLeft(res.expires_in);
  }

  // Fetch on open, then again each time the 10 second step runs out.
  useEffect(() => {
    if (assessmentId == null) {
      setOtps(null);
      return;
    }
    let cancelled = false;
    const load = () =>
      api
        .get<OtpState>(`/coordinator/assessments/${assessmentId}/otp`)
        .then((res) => {
          if (!cancelled) apply(res);
        })
        .catch((e: any) => {
          if (!cancelled) {
            push(e.message || "Failed to load OTPs.", "error");
            onClose();
          }
        });
    load();
    timer.current = window.setInterval(() => {
      setLeft((l) => {
        if (l <= 1) {
          load();
          return 0;
        }
        return l - 1;
      });
    }, 1000);
    return () => {
      cancelled = true;
      window.clearInterval(timer.current);
    };
  }, [assessmentId]);

  async function enable() {
    if (assessmentId == null) return;
    setBusy(true);
    try {
      apply(await api.post<OtpState>(`/coordinator/assessments/${assessmentId}/otp`));
      push("OTP gate enabled.", "success");
    } catch (e: any) {
      push(e.message || "Failed to enable OTPs.", "error");
    } finally {
      setBusy(false);
    }
  }

  const total = otps?.step_seconds ?? 10;
  const enabled = !!(kind === "start" ? otps?.start_otp : otps?.finish_otp);

  return (
    <Modal
      open={assessmentId != null}
      onClose={onClose}
      title={kind === "start" ? "Login OTP" : "Exit OTP"}
      subtitle={`Codes change every ${total} seconds, like an authenticator app. Read out the current one only when asked.`}
      size="sm"
      footer={
        <>
          {otps && !enabled && (
            <button className="btn-secondary" disabled={busy} onClick={enable}>
              Turn on OTPs
            </button>
          )}
          <button className="btn-primary" onClick={onClose}>
            Done
          </button>
        </>
      }
    >
      {otps ? (
        <div className="space-y-3">
          {kind === "start" ? (
            <OtpCard label="Login OTP" hint="Student enters this to start" code={otps.start_otp} left={left} total={total} />
          ) : (
            <OtpCard label="Exit OTP" hint="Student enters this to finish early (last 10 minutes)" code={otps.finish_otp} left={left} total={total} />
          )}
        </div>
      ) : (
        <p className="py-4 text-center text-sm text-slate-500">Loading OTP codes...</p>
      )}
    </Modal>
  );
}
