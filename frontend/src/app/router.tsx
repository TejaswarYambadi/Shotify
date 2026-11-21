import { Component, type ErrorInfo, type ReactNode } from "react";
import { createBrowserRouter, isRouteErrorResponse, useRouteError } from "react-router";
import { LoginPage } from "../features/auth/LoginPage";
import { RegisterPage } from "../features/auth/RegisterPage";
import { SettingsPage } from "../features/auth/SettingsPage";
import { CreateLinkPage } from "../features/links/CreateLinkPage";
import { LinksPage } from "../features/links/LinksPage";
import { ButtonLink } from "../shared/ui/Button";
import { EmptyState } from "../shared/ui/Feedback";
import { AppLayout } from "./AppLayout";
import { RedirectIfAuthed, RequireAuth } from "./guards";
import s from "./layout.module.css";

function RouteError() {
  const err = useRouteError();
  const notFound = isRouteErrorResponse(err) && err.status === 404;
  return (
    <div className={s.fullPage}>
      <div className={s.bootError}>
        <EmptyState
          title={notFound ? "Page not found" : "Something went wrong"}
          action={<ButtonLink to="/">Go to dashboard</ButtonLink>}
        >
          {notFound ? "That page doesn't exist in LinkForge." : "Reload the page. If it keeps happening, try again later."}
        </EmptyState>
      </div>
    </div>
  );
}

function NotFound() {
  return (
    <EmptyState title="Page not found" action={<ButtonLink to="/">Go to dashboard</ButtonLink>}>
      That page doesn't exist in LinkForge.
    </EmptyState>
  );
}

/** Last-resort boundary so a render bug shows a recoverable screen, not a blank page. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Unhandled UI error", error, info.componentStack);
  }
  render() {
    if (this.state.failed) {
      return (
        <div className={s.fullPage}>
          <div className={s.bootError}>
            <EmptyState title="Something went wrong" action={<a href="/app/">Reload LinkForge</a>}>
              The page hit an unexpected problem.
            </EmptyState>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

export const router = createBrowserRouter(
  [
    {
      errorElement: <RouteError />,
      children: [
        {
          path: "/login",
          element: (
            <RedirectIfAuthed>
              <LoginPage />
            </RedirectIfAuthed>
          ),
        },
        {
          path: "/register",
          element: (
            <RedirectIfAuthed>
              <RegisterPage />
            </RedirectIfAuthed>
          ),
        },
        {
          element: (
            <RequireAuth>
              <AppLayout />
            </RequireAuth>
          ),
          children: [
            // Chart pages are code-split: Recharts stays out of the login/register bundle.
            {
              index: true,
              lazy: () => import("../features/dashboard/DashboardPage").then((m) => ({ Component: m.DashboardPage })),
            },
            { path: "links", element: <LinksPage /> },
            { path: "links/new", element: <CreateLinkPage /> },
            {
              path: "links/:id",
              lazy: () => import("../features/links/LinkDetailPage").then((m) => ({ Component: m.LinkDetailPage })),
            },
            { path: "settings", element: <SettingsPage /> },
            { path: "*", element: <NotFound /> },
          ],
        },
      ],
    },
  ],
  { basename: "/app" },
);
