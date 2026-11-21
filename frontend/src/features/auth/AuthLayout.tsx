import type { ReactNode } from "react";
import { IconCheck, Logo } from "../../shared/ui/Icons";
import s from "./auth.module.css";

export function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div className={s.page}>
      <section className={s.brandPanel} aria-label="About LinkForge">
        <span className={s.brand}>
          <Logo />
          LinkForge
        </span>

        <div className={s.pitch}>
          <h1 className={s.headline}>Short links you can trust, with clicks you can read.</h1>
          <p className={s.lead}>
            Make a link in seconds, change where it points without breaking it, and see where clicks come from.
          </p>
          <figure className={s.specimen} aria-hidden="true">
            <span className={s.specimenToken}>
              <span className={s.specimenHost}>lnk.example/</span>
              <span className={s.specimenCode}>spring-sale</span>
            </span>
            <span className={s.specimenDest}>→ shop.example.com/collections/spring</span>
          </figure>
        </div>

        <ul className={s.facts}>
          <li>
            <IconCheck /> No IP addresses stored
          </li>
          <li>
            <IconCheck /> Edit destinations, keep the link
          </li>
          <li>
            <IconCheck /> Full change history
          </li>
        </ul>
      </section>

      <div className={s.formSide}>{children}</div>
    </div>
  );
}
