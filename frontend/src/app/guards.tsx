import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";
import { Button } from "../shared/ui/Button";
import { Notice } from "../shared/ui/Feedback";
import { Logo } from "../shared/ui/Icons";
import { useAuth } from "./auth";
import s from "./layout.module.css";

function FullPage({ children }: { children: ReactNode }) {
  return <div className={s.fullPage}>{children}</div>;
}

function Booting() {
  return (
    <FullPage>
      <div className={s.booting} role="status">
        <Logo size={36} />
        <span className="visually-hidden">Loading LinkForge</span>
      </div>
    </FullPage>
  );
}

/** Protected area: anonymous -> /login (remembering where they were going).
 *  Pending-deletion accounts may only see /settings (A1 restricted session). */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { state, refresh } = useAuth();
  const location = useLocation();

  if (state.status === "loading") return <Booting />;
  if (state.status === "error") {
    return (
      <FullPage>
        <div className={s.bootError}>
          <Notice tone="error">
            <span>{state.message}</span>
            <span>
              <Button size="sm" onClick={() => void refresh()}>
                Try again
              </Button>
            </span>
          </Notice>
        </div>
      </FullPage>
    );
  }
  if (state.status === "anonymous") {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search, reason: state.reason }} />;
  }
  if (state.user.status === "pending_deletion" && location.pathname !== "/settings") {
    return <Navigate to="/settings" replace />;
  }
  return <>{children}</>;
}

/** Login/register: already logged in -> dashboard. */
export function RedirectIfAuthed({ children }: { children: ReactNode }) {
  const { state } = useAuth();
  if (state.status === "loading") return <Booting />;
  if (state.status === "authenticated") return <Navigate to="/" replace />;
  return <>{children}</>;
}
