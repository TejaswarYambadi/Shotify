import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate, useNavigation } from "react-router";
import { Button, cx } from "../shared/ui/Button";
import { IconClose, IconDashboard, IconLinks, IconLogout, IconMenu, IconPlus, IconSettings, Logo } from "../shared/ui/Icons";
import { useAuth } from "./auth";
import s from "./layout.module.css";

const NAV = [
  { to: "/", label: "Dashboard", icon: IconDashboard, end: true },
  { to: "/links/new", label: "Create link", icon: IconPlus, end: true },
  { to: "/links", label: "My links", icon: IconLinks, end: false },
  { to: "/settings", label: "Settings", icon: IconSettings, end: true },
];

export function AppLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [menuOpen, setMenuOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const restricted = user?.status === "pending_deletion";
  const navigating = useNavigation().state !== "idle"; // e.g. loading a code-split page

  useEffect(() => setMenuOpen(false), [location.pathname]);

  // "My links" must not light up on /links/new.
  const isActive = (to: string, end: boolean) =>
    end ? location.pathname === to : location.pathname.startsWith(to) && location.pathname !== "/links/new";

  return (
    <div className={s.shell}>
      {navigating && <div className={s.progress} role="progressbar" aria-label="Loading page" />}
      <a className={s.skip} href="#main">
        Skip to content
      </a>
      <aside className={cx(s.rail, menuOpen && s.railOpen)}>
        <div className={s.railTop}>
          <NavLink to="/" className={s.brand} aria-label="LinkForge dashboard">
            <Logo />
            <span className={s.brandName}>LinkForge</span>
          </NavLink>
          <Button
            variant="ghost"
            iconOnly
            className={s.menuToggle}
            aria-expanded={menuOpen}
            aria-controls="primary-nav"
            aria-label={menuOpen ? "Close menu" : "Open menu"}
            onClick={() => setMenuOpen((o) => !o)}
          >
            {menuOpen ? <IconClose size={18} /> : <IconMenu size={18} />}
          </Button>
        </div>

        <nav id="primary-nav" className={s.nav} aria-label="Primary">
          {NAV.filter((n) => !restricted || n.to === "/settings").map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={() => cx(s.navItem, isActive(to, end) && s.navActive)}
              aria-current={isActive(to, end) ? "page" : undefined}
            >
              <Icon size={18} />
              {label}
            </NavLink>
          ))}
        </nav>

        <div className={s.account}>
          <div className={s.accountText}>
            <span className={s.accountName}>{user?.name}</span>
            <span className={s.accountEmail}>{user?.email}</span>
          </div>
          <Button
            variant="ghost"
            iconOnly
            aria-label="Log out"
            title="Log out"
            loading={loggingOut}
            onClick={async () => {
              setLoggingOut(true);
              await logout().catch(() => undefined);
              navigate("/login", { replace: true, state: { reason: "logged_out" } });
            }}
          >
            {!loggingOut && <IconLogout size={18} />}
          </Button>
        </div>
      </aside>

      <main id="main" className={s.main} tabIndex={-1}>
        <div className={s.content}>
          <Outlet />
        </div>
      </main>
    </div>
  );
}
