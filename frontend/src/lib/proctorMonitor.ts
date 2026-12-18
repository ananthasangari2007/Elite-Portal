/**
 * Intelligent focus-loss and visibility proctoring state machine.
 *
 * Uses a startup grace window and a confirmation delay on `window.blur` so normal browser
 * transitions (fullscreen initialization, screen-share dialogs, brief transient focus flickers)
 * never cause false-positive termination while genuine application switching is still caught.
 */

export type ProctorViolationEvent = "fullscreen_exit" | "tab_hidden" | "application_switch";

export type ProctorDiagnosticType =
  | "monitoring_initialized"
  | "fullscreen_state"
  | "window_blur"
  | "visibility_state"
  | "focus_confirmation_started"
  | "focus_confirmation_cancelled"
  | "focus_loss_confirmed"
  | "violation_recorded";

export interface ProctorDiagnosticEvent {
  type: ProctorDiagnosticType;
  at: number;
  details: Record<string, unknown>;
}

export interface ProctorMonitorConfig {
  /** Delay after gate passes before fullscreen/focus monitoring arms (ms). */
  armSettleMs: number;
  /** Startup grace period after arming during which focus/visibility transitions settle (ms). */
  startupGraceMs: number;
  /** Duration `window.blur` must remain unfocused before confirming `application_switch` (ms). */
  blurConfirmationMs: number;
  /** Cooldown between distinct confirmed focus-loss incidents (ms). */
  incidentCooldownMs: number;
  /** Emit structured diagnostic logs to console.debug when enabled. */
  debug: boolean;
}

export interface ProctorSnapshot {
  armed: boolean;
  isPrompting: boolean;
  hasFocus: boolean;
  visibilityState: DocumentVisibilityState | string;
  activeElementIsIframe: boolean;
}

export interface TimerAdapter {
  setTimeout: (fn: () => void, ms: number) => ReturnType<typeof setTimeout>;
  clearTimeout: (id: ReturnType<typeof setTimeout>) => void;
  now: () => number;
}

const parsePositiveMs = (raw: unknown, fallback: number): number => {
  if (raw === undefined || raw === null || raw === "") return fallback;
  const n = Number(raw);
  return Number.isFinite(n) && n >= 0 ? n : fallback;
};

const readViteEnv = (): Record<string, unknown> => {
  try {
    return ((import.meta as unknown as { env?: Record<string, unknown> })?.env) || {};
  } catch {
    return {};
  }
};

const viteEnv = readViteEnv();

export const DEFAULT_PROCTOR_CONFIG: ProctorMonitorConfig = {
  armSettleMs: parsePositiveMs(viteEnv.VITE_PROCTOR_ARM_SETTLE_MS, 250),
  startupGraceMs: parsePositiveMs(viteEnv.VITE_PROCTOR_STARTUP_GRACE_MS, 2000),
  blurConfirmationMs: parsePositiveMs(viteEnv.VITE_PROCTOR_BLUR_CONFIRMATION_MS, 1500),
  incidentCooldownMs: parsePositiveMs(viteEnv.VITE_PROCTOR_COOLDOWN_MS, 500),
  debug: viteEnv.VITE_PROCTOR_DEBUG === "true",
};

const defaultTimers: TimerAdapter = {
  setTimeout: (fn, ms) => globalThis.setTimeout(fn, ms),
  clearTimeout: (id) => globalThis.clearTimeout(id),
  now: () => Date.now(),
};

export interface ProctorMonitorOptions {
  config?: Partial<ProctorMonitorConfig>;
  timers?: TimerAdapter;
  getSnapshot: () => ProctorSnapshot;
  onViolation: (event: ProctorViolationEvent) => void;
  onDiagnostic?: (entry: ProctorDiagnosticEvent) => void;
}

export class ProctorFocusMonitor {
  readonly config: ProctorMonitorConfig;
  private readonly timers: TimerAdapter;
  private readonly getSnapshot: () => ProctorSnapshot;
  private readonly onViolation: (event: ProctorViolationEvent) => void;
  private readonly onDiagnostic?: (entry: ProctorDiagnosticEvent) => void;

  private armed = false;
  private graceUntil = 0;
  private hasObservedFocus = false;
  private incidentActive = false;
  private lastViolationAt = 0;

  private pendingBlurTimer: ReturnType<typeof setTimeout> | null = null;
  private pendingBlurAt = 0;
  private startupGraceTimer: ReturnType<typeof setTimeout> | null = null;

  constructor(options: ProctorMonitorOptions) {
    this.config = { ...DEFAULT_PROCTOR_CONFIG, ...(options.config || {}) };
    this.timers = options.timers || defaultTimers;
    this.getSnapshot = options.getSnapshot;
    this.onViolation = options.onViolation;
    this.onDiagnostic = options.onDiagnostic;
  }

  get isArmed(): boolean {
    return this.armed;
  }

  get isPendingConfirmation(): boolean {
    return this.pendingBlurTimer !== null;
  }

  get isIncidentActive(): boolean {
    return this.incidentActive;
  }

  private emitDiagnostic(type: ProctorDiagnosticType, details: Record<string, unknown> = {}) {
    const entry: ProctorDiagnosticEvent = { type, at: this.timers.now(), details };
    if (this.config.debug) {
      console.debug(`[ProctorMonitor] ${type}`, details);
    }
    this.onDiagnostic?.(entry);
  }

  private clearPendingBlur(reason?: string) {
    if (this.pendingBlurTimer !== null) {
      const elapsedMs = this.timers.now() - this.pendingBlurAt;
      this.timers.clearTimeout(this.pendingBlurTimer);
      this.pendingBlurTimer = null;
      this.pendingBlurAt = 0;
      if (reason) {
        this.emitDiagnostic("focus_confirmation_cancelled", { reason, elapsedMs });
      }
    }
  }

  private clearStartupGraceTimer() {
    if (this.startupGraceTimer !== null) {
      this.timers.clearTimeout(this.startupGraceTimer);
      this.startupGraceTimer = null;
    }
  }

  private inStartupGrace(): boolean {
    return this.timers.now() < this.graceUntil;
  }

  /** Enable monitoring once fullscreen + screen share have settled. */
  arm(initial: { isFullscreen: boolean; hasFocus: boolean; visibilityState: string }) {
    this.clearPendingBlur();
    this.clearStartupGraceTimer();

    const now = this.timers.now();
    this.armed = true;
    this.incidentActive = false;
    this.hasObservedFocus = initial.hasFocus;
    this.graceUntil = now + this.config.startupGraceMs;

    this.emitDiagnostic("monitoring_initialized", {
      startupGraceMs: this.config.startupGraceMs,
      blurConfirmationMs: this.config.blurConfirmationMs,
      hasFocus: initial.hasFocus,
      isFullscreen: initial.isFullscreen,
      visibilityState: initial.visibilityState,
    });
    this.emitDiagnostic("fullscreen_state", {
      isFullscreen: initial.isFullscreen,
      armed: true,
    });

    if (this.config.startupGraceMs > 0) {
      this.startupGraceTimer = this.timers.setTimeout(() => {
        this.startupGraceTimer = null;
        if (!this.armed) return;
        const snap = this.getSnapshot();
        if (snap.hasFocus && snap.visibilityState === "visible") {
          this.hasObservedFocus = true;
        }
      }, this.config.startupGraceMs);
    }
  }

  /** Disable monitoring cleanly (exam submitted, terminated, exited, or unmounted). */
  disarm(reason = "disarmed") {
    this.clearStartupGraceTimer();
    this.clearPendingBlur(reason);
    this.armed = false;
    this.incidentActive = false;
    this.hasObservedFocus = false;
  }

  handleFullscreenChange(isFullscreen: boolean) {
    this.emitDiagnostic("fullscreen_state", { isFullscreen, armed: this.armed });
    if (!isFullscreen && this.armed) {
      this.clearPendingBlur("superseded_by_fullscreen_exit");
      this.triggerViolation("fullscreen_exit", {
        elapsedMs: 0,
        visibilityState: this.getSnapshot().visibilityState,
        hasFocus: this.getSnapshot().hasFocus,
      });
    }
  }

  handleVisibilityChange(state: {
    visibilityState: DocumentVisibilityState | string;
    hasFocus: boolean;
    isPrompting: boolean;
  }) {
    const now = this.timers.now();
    this.emitDiagnostic("visibility_state", {
      visibilityState: state.visibilityState,
      hasFocus: state.hasFocus,
      armed: this.armed,
      inStartupGrace: this.inStartupGrace(),
    });

    if (!this.armed || state.isPrompting) return;

    if (state.visibilityState === "hidden") {
      if (this.inStartupGrace()) {
        this.clearPendingBlur("ignored_startup_grace");
        return;
      }
      if (this.incidentActive) {
        return;
      }
      if (now - this.lastViolationAt < this.config.incidentCooldownMs) {
        return;
      }
      this.clearPendingBlur("superseded_by_tab_hidden");
      this.incidentActive = true;
      this.triggerViolation("tab_hidden", {
        elapsedMs: 0,
        visibilityState: state.visibilityState,
        hasFocus: state.hasFocus,
      });
      return;
    }

    if (state.visibilityState === "visible" && state.hasFocus) {
      this.hasObservedFocus = true;
      this.clearPendingBlur("visibility_restored_with_focus");
      this.incidentActive = false;
    }
  }

  handleWindowBlur(state: {
    hasFocus: boolean;
    visibilityState: DocumentVisibilityState | string;
    isPrompting: boolean;
    activeElementIsIframe: boolean;
  }) {
    const now = this.timers.now();
    this.emitDiagnostic("window_blur", {
      blurAt: now,
      visibilityState: state.visibilityState,
      hasFocus: state.hasFocus,
      armed: this.armed,
      inStartupGrace: this.inStartupGrace(),
      activeElementIsIframe: state.activeElementIsIframe,
    });

    if (!this.armed || state.isPrompting) return;
    if (state.activeElementIsIframe) return;
    if (this.inStartupGrace()) return;
    if (!this.hasObservedFocus) return;
    if (this.incidentActive || this.pendingBlurTimer !== null) return;
    if (now - this.lastViolationAt < this.config.incidentCooldownMs) return;

    if (state.visibilityState === "hidden") {
      this.incidentActive = true;
      this.triggerViolation("tab_hidden", {
        elapsedMs: 0,
        visibilityState: state.visibilityState,
        hasFocus: state.hasFocus,
      });
      return;
    }

    // Immediate confirmation if configured to 0ms; otherwise wait for sustained focus loss.
    if (this.config.blurConfirmationMs === 0) {
      this.incidentActive = true;
      this.triggerViolation("application_switch", {
        elapsedMs: 0,
        visibilityState: state.visibilityState,
        hasFocus: state.hasFocus,
      });
      return;
    }

    this.pendingBlurAt = now;
    this.emitDiagnostic("focus_confirmation_started", {
      confirmationMs: this.config.blurConfirmationMs,
      event: "application_switch",
    });

    this.pendingBlurTimer = this.timers.setTimeout(() => {
      const startedAt = this.pendingBlurAt;
      this.pendingBlurTimer = null;
      this.pendingBlurAt = 0;

      const snap = this.getSnapshot();
      if (!snap.armed || snap.isPrompting || this.incidentActive || snap.activeElementIsIframe) {
        this.emitDiagnostic("focus_confirmation_cancelled", {
          reason: "guard_changed",
          elapsedMs: this.timers.now() - startedAt,
        });
        return;
      }

      if (snap.hasFocus && snap.visibilityState === "visible") {
        this.emitDiagnostic("focus_confirmation_cancelled", {
          reason: "focus_recovered_before_confirmation",
          elapsedMs: this.timers.now() - startedAt,
        });
        return;
      }

      const violation: ProctorViolationEvent =
        snap.visibilityState === "hidden" ? "tab_hidden" : "application_switch";
      this.incidentActive = true;
      this.triggerViolation(violation, {
        elapsedMs: this.timers.now() - startedAt,
        visibilityState: snap.visibilityState,
        hasFocus: snap.hasFocus,
      });
    }, this.config.blurConfirmationMs);
  }

  handleWindowFocus(state: { visibilityState: DocumentVisibilityState | string; hasFocus: boolean }) {
    if (!this.armed) return;
    this.hasObservedFocus = true;
    this.clearPendingBlur("window_focus_returned");
    if (state.visibilityState === "visible" || state.hasFocus) {
      this.incidentActive = false;
    }
  }

  /** Allow future incidents to retry if persisting a violation fails cleanly over the network. */
  releaseIncidentLock() {
    this.incidentActive = false;
  }

  dispose() {
    this.clearStartupGraceTimer();
    this.clearPendingBlur();
    this.armed = false;
  }

  private triggerViolation(
    event: ProctorViolationEvent,
    context: { elapsedMs: number; visibilityState: string; hasFocus: boolean }
  ) {
    const now = this.timers.now();
    this.lastViolationAt = now;
    this.emitDiagnostic("focus_loss_confirmed", {
      event,
      elapsedMs: context.elapsedMs,
      visibilityState: context.visibilityState,
      hasFocus: context.hasFocus,
    });
    this.onViolation(event);
    this.emitDiagnostic("violation_recorded", { event });
  }
}
