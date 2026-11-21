// Auth endpoints (spec 8.1). Types mirror backend/app/modules/auth/schemas.py exactly.
import { request } from "../../shared/api/client";

export type UserStatus = "active" | "pending_deletion" | string;

export interface Me {
  id: string;
  name: string;
  email: string;
  status: UserStatus;
  deletion_scheduled_for: string | null;
}

export interface MessageOut {
  message: string;
}

export const authApi = {
  /** 401 when not logged in; silent so the first probe doesn't trigger a redirect loop. */
  me: (signal?: AbortSignal) => request<Me>("/api/v1/me", { signal, silent401: true }),

  login: (email: string, password: string) =>
    request<Me>("/api/v1/auth/login", { method: "POST", body: { email, password }, silent401: true }),

  /** Always 202 with the same message, whether or not the email exists (A2). */
  register: (name: string, email: string, password: string) =>
    request<MessageOut>("/api/v1/auth/register", { method: "POST", body: { name, email, password } }),

  logout: () => request<void>("/api/v1/auth/logout", { method: "POST", silent401: true }),

  changePassword: (current_password: string, new_password: string) =>
    request<void>("/api/v1/me/password", { method: "POST", body: { current_password, new_password } }),

  requestDeletion: (password: string) =>
    request<MessageOut>("/api/v1/me/deletion-request", { method: "POST", body: { password } }),

  cancelDeletion: () => request<void>("/api/v1/me/deletion-request", { method: "DELETE" }),
};
