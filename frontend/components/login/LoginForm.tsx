// Login form: email/phone + password with show/hide toggle.
// Validates role match via the backend (403 -> clear message).
"use client";

import { useState } from "react";
import { cn } from "@/lib/utils";
import { useRouter, useSearchParams } from "next/navigation";
import { useSession } from "@/components/SessionProvider";
import { Button } from "@/components/ui/Button";
import { Alert } from "@/components/ui/Alert";
import { Eye, EyeOff, Lock, Mail, Phone, User } from "lucide-react";
import { toDigits, isValidMobile10, formatDisplay, DEFAULT_COUNTRY_CODE } from "@/lib/phone";

interface LoginFormProps {
  role: "driver" | "passenger";
  next?: string;
  className?: string;
}

function parseAuthError(error: any): string {
  const status = error?.response?.status;
  const detail = error?.response?.data?.detail;

  if (status === 422) {
    const errors = error.response?.data?.detail;
    if (errors && Array.isArray(errors)) {
      const fieldError = errors.find((e: any) => e?.loc?.[1] === 'phone');
      if (fieldError) return fieldError.msg || fieldError.detail || 'Invalid phone number';
      return errors[0]?.msg || errors[0]?.detail || 'Login failed — check your phone and password';
    }
  }
  if (status === 401) {
    return 'Wrong password — please try again';
  }
  if (status === 404) {
    return 'Account not found — please register first';
  }
  if (status === 403) {
    if (typeof detail === 'string') {
      const d = detail.toLowerCase();
      if (d.includes('suspended')) {
        return 'Your account has been suspended. Please contact support.';
      }
      if (d.includes('pending admin approval')) {
        return 'Your driver application is pending admin approval — please wait for approval before logging in as a driver.';
      }
      if (d.includes('rejected')) {
        return 'Your driver application was rejected. Please contact support.';
      }
      if (d.includes('registered as a')) {
        return detail; // e.g. "This account is registered as a passenger."
      }
      return detail;
    }
    return 'Access forbidden — please check your account status and try again.';
  }
  return error?.message || 'An unexpected error occurred';
}

export function LoginForm({ role, next: nextParam = "/", className }: LoginFormProps) {
  const { login, error, ready } = useSession();
  const router = useRouter();
  const searchParams = useSearchParams();
  const next = searchParams.get("next") ?? nextParam ?? "/";
  const [form, setForm] = useState({ phone: "", password: "" });
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const [phoneError, setPhoneError] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setLocalError(null);
    try {
      const digits = toDigits(form.phone);
      if (!isValidMobile10(digits)) {
        setPhoneError("Enter a valid 10-digit mobile number");
        return;
      }
      setPhoneError(null);
      await login(digits, form.password, role);
      router.push(next);
    } catch (error: any) {
      setLocalError(parseAuthError(error));
    } finally {
      setBusy(false);
    }
  };

  if (!ready) {
    return (
      <div className={cn("flex items-center justify-center min-h-[300px]", className)}>
        <p className="text-sm text-muted">Loading session…</p>
      </div>
    );
  }

  return (
    <form onSubmit={submit} className={cn("grid gap-4", className)}>
      <div className="flex items-center gap-2 text-xs font-semibold text-ink/90 uppercase tracking-wider mb-2">
        <Phone className="h-4 w-4" />
        <span>Sign in as {role === "driver" ? "Driver" : "Passenger"}</span>
      </div>
      <div className="relative">
        <Phone className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted/50" />
        <input
          className="input pl-10"
          type="tel"
          inputMode="numeric"
          autoComplete="tel-national"
          value={form.phone}
          onChange={(e) => {
            const digits = toDigits(e.target.value);
            setForm({ ...form, phone: digits });
            setPhoneError(
              digits && !isValidMobile10(digits)
                ? "Enter a valid 10-digit mobile number"
                : null
            );
          }}
          placeholder="9876543210"
          maxLength={10}
          required
        />
        {phoneError && <p className="mt-1 text-[10px] text-danger">{phoneError}</p>}
      </div>
      <div className="relative">
        <Lock className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted/50" />
        <input
          className="input pl-10 pr-10"
          type={showPassword ? "text" : "password"}
          autoComplete="current-password"
          value={form.password}
          onChange={(e) => setForm({ ...form, password: e.target.value })}
          placeholder="••••••••"
          required
        />
        <button
          type="button"
          onClick={() => setShowPassword((p) => !p)}
          className="absolute right-3 top-1/2 -translate-y-1/2 p-1 text-muted hover:text-brand transition-colors"
          aria-label={showPassword ? "Hide password" : "Show password"}
        >
          {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
        </button>
      </div>
      {(error || localError) && <Alert variant="danger">{localError || error}</Alert>}
      <Button variant="primary" size="md" disabled={busy || !!phoneError || !isValidMobile10(toDigits(form.phone))} className="w-full">
        {busy ? "Signing in…" : "Sign in →"}
      </Button>
      <p className="text-center text-sm text-muted">
        New here?{" "}
        <a href={`/register?role=${role}`} className="link-volt">
          Create {role === "driver" ? "driver" : "passenger"} account
        </a>
      </p>
    </form>
  );
}