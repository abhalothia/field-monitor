"use client";

import Link from "next/link";
import { FormEvent, Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";

const REMEMBERED_NAME_COOKIE = "agroceo_welcome_name";
const REMEMBERED_PHONE_COOKIE = "agroceo_phone";
const LANG_KEY = "agroceo_lang";
// Short-lived on purpose: these are convenience hints on a possibly-shared
// rural device, not credentials. We keep only a first name (not the full name)
// and the number needed to resend a code, for a week — never 30 days.
const REMEMBERED_MAX_AGE_SECONDS = 7 * 24 * 60 * 60;

type Lang = "hi" | "en";
type Country = { country: string; name: string; dial_code: string; example: string };
type Bootstrap = {
  portal: { slug: string; name: string };
  phone_sign_in: { enabled: boolean; delivery_channel: string | null };
  phone_entry: { default_country: string; countries: Country[] };
  language: { default: string; options: string[] };
};

const STRINGS: Record<Lang, Record<string, string>> = {
  hi: {
    eyebrow: "फ़ॉर्च्यून राइस",
    titleNew: "AgroCEO से बात करें।",
    ledeNew: "बस अपना नंबर डालें। कोड WhatsApp पर आएगा।",
    ledeNewSms: "बस अपना नंबर डालें। कोड SMS पर आएगा।",
    welcomeBack: "वापसी पर स्वागत है,",
    ledeReturn: "हम आपके नंबर पर एक कोड भेजेंगे:",
    mobileLabel: "मोबाइल नंबर",
    getCodeWhatsapp: "WhatsApp पर कोड पाएँ",
    getCodeSms: "SMS पर कोड पाएँ",
    resend: "मुझे कोड भेजें",
    sending: "भेजा जा रहा है…",
    notYou: "यह आप नहीं? दूसरा नंबर डालें",
    codeTitle: "कोड डालिए।",
    codeSentWhatsapp: "आपका कोड WhatsApp पर आएगा।",
    codeSentSms: "आपका कोड SMS पर आएगा।",
    codeLabel: "वन-टाइम कोड",
    continue: "आगे बढ़ें",
    checking: "जाँचा जा रहा है…",
    useOther: "दूसरा नंबर इस्तेमाल करें",
    connecting: "फ़ोन साइन-इन जोड़ा जा रहा है।",
    connectingDetail: "सत्यापित फ़ोन सेवा तैयार होते ही यह खुल जाएगा।",
    expired: "सुरक्षा के लिए आपका सत्र समाप्त हुआ। फिर से कोड लेकर जारी रखें।",
    errPhone: "देश कोड के साथ लिखें, जैसे +91 98765 43210.",
    errCode: "अपने फ़ोन का कोड डालें।",
    errGeneric: "फिर कोशिश करें।",
    langBtn: "EN",
  },
  en: {
    eyebrow: "Fortune Rice",
    titleNew: "Talk to AgroCEO.",
    ledeNew: "Just enter your number — your code comes on WhatsApp.",
    ledeNewSms: "Just enter your number — your code comes by SMS.",
    welcomeBack: "Welcome back,",
    ledeReturn: "We'll send a code to your number:",
    mobileLabel: "Mobile number",
    getCodeWhatsapp: "Get code on WhatsApp",
    getCodeSms: "Get code by SMS",
    resend: "Send my code",
    sending: "Sending…",
    notYou: "Not you? Use another number",
    codeTitle: "Enter your code.",
    codeSentWhatsapp: "Your code will arrive on WhatsApp.",
    codeSentSms: "Your code will arrive by SMS.",
    codeLabel: "One-time code",
    continue: "Continue",
    checking: "Checking…",
    useOther: "Use another number",
    connecting: "Phone sign-in is being connected.",
    connectingDetail: "This opens as soon as its verified phone service is ready.",
    expired: "Your session ended for your security. Get a fresh code to continue.",
    errPhone: "Use a country code, e.g. +91 98765 43210.",
    errCode: "Enter the code from your phone.",
    errGeneric: "Please try again.",
    langBtn: "हिं",
  },
};

function readBrowserCookie(name: string) {
  if (typeof document === "undefined") return "";
  const value = document.cookie.split("; ").find((item) => item.startsWith(`${name}=`))?.slice(name.length + 1);
  try { return value ? decodeURIComponent(value).slice(0, 128) : ""; } catch { return ""; }
}

function setBrowserCookie(name: string, value: string, maxAge = REMEMBERED_MAX_AGE_SECONDS) {
  const secure = typeof window !== "undefined" && window.location.protocol === "https:" ? "; Secure" : "";
  document.cookie = `${name}=${encodeURIComponent(value)}; Path=/; Max-Age=${maxAge}; SameSite=Lax${secure}`;
}

function firstName(name: string) {
  return name.trim().split(/\s+/)[0]?.slice(0, 48) || "";
}

function maskPhone(e164: string) {
  return e164 && e164.length > 7 ? `${e164.slice(0, 3)} ••••• ${e164.slice(-4)}` : e164;
}

function requestedDestination(value: string | null) {
  return value && /^\/(?!\/)/.test(value) ? value : "/home";
}

function routeForRole(role?: string) {
  if (role === "field_worker") return "/field-work";
  if (role === "farmer") return "/farmer";
  return "/home";
}

export default function LoginPage() {
  return <Suspense fallback={<main className="auth-shell" />}><LoginForm /></Suspense>;
}

function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [lang, setLang] = useState<Lang>("hi");
  const [boot, setBoot] = useState<Bootstrap | null>(null);
  const [mode, setMode] = useState<"phone" | "otp">("phone");
  const [country, setCountry] = useState("IN");
  const [dial, setDial] = useState("+91");
  const [number, setNumber] = useState("");
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [rememberedName, setRememberedName] = useState("");
  const [rememberedPhone, setRememberedPhone] = useState("");

  const t = (key: string) => STRINGS[lang][key] ?? STRINGS.en[key] ?? "";
  const returning = Boolean(rememberedName && rememberedPhone);

  useEffect(() => {
    setRememberedName(readBrowserCookie(REMEMBERED_NAME_COOKIE));
    setRememberedPhone(readBrowserCookie(REMEMBERED_PHONE_COOKIE));
    let live = true;
    (async () => {
      try {
        const response = await fetch("/api/v1/portal/bootstrap", { credentials: "same-origin" });
        if (!response.ok || !live) return;
        const data = (await response.json()) as Bootstrap;
        if (!live) return;
        setBoot(data);
        const stored = (() => { try { return localStorage.getItem(LANG_KEY); } catch { return null; } })();
        setLang(stored === "hi" || stored === "en" ? stored : data.language?.default === "en" ? "en" : "hi");
        const preferred = data.phone_entry?.countries?.find((c) => c.country === data.phone_entry.default_country)
          || data.phone_entry?.countries?.[0];
        if (preferred) { setCountry(preferred.country); setDial(preferred.dial_code); }
      } catch { /* leave defaults */ }
    })();
    return () => { live = false; };
  }, []);

  function toggleLang() {
    const next: Lang = lang === "hi" ? "en" : "hi";
    setLang(next);
    try { localStorage.setItem(LANG_KEY, next); } catch { /* private mode */ }
  }

  function onCountry(value: string) {
    setCountry(value);
    const match = boot?.phone_entry?.countries?.find((c) => c.country === value);
    if (match) setDial(match.dial_code);
  }

  function forgetMe() {
    setBrowserCookie(REMEMBERED_NAME_COOKIE, "", 0);
    setBrowserCookie(REMEMBERED_PHONE_COOKIE, "", 0);
    setRememberedName(""); setRememberedPhone(""); setNumber(""); setStatus(null);
  }

  function normalisedPhone() {
    const raw = number.trim();
    if (raw.startsWith("+")) return raw.replace(/[^+\d]/g, "");
    return dial + raw.replace(/\D/g, "");
  }

  async function requestCode(event: FormEvent) {
    event.preventDefault();
    const value = returning ? rememberedPhone : normalisedPhone();
    if (!/^\+[1-9][0-9]{7,14}$/.test(value)) { setStatus(t("errPhone")); return; }
    setBusy(true); setStatus(null);
    try {
      const response = await fetch("/api/v1/portal/auth/request-code", {
        method: "POST", credentials: "same-origin",
        headers: { "content-type": "application/json" }, body: JSON.stringify({ phone: value }),
      });
      if (!response.ok) {
        const payload = (await response.json().catch(() => null)) as { detail?: string } | null;
        throw new Error(payload?.detail || t("errGeneric"));
      }
      setPhone(value); setCode(""); setMode("otp"); setStatus(null);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : t("errGeneric"));
    } finally { setBusy(false); }
  }

  async function verifyCode(event: FormEvent) {
    event.preventDefault();
    const value = code.trim();
    if (!/^[0-9]{4,12}$/.test(value)) { setStatus(t("errCode")); return; }
    setBusy(true); setStatus(null);
    try {
      const response = await fetch("/api/v1/portal/auth/verify-code", {
        method: "POST", credentials: "same-origin",
        headers: { "content-type": "application/json" }, body: JSON.stringify({ phone, code: value }),
      });
      const payload = (await response.json().catch(() => null)) as { detail?: string; portal_role?: string; person_name?: string } | null;
      if (!response.ok) throw new Error(payload?.detail || t("errCode"));
      const name = payload?.person_name?.trim();
      if (name) setBrowserCookie(REMEMBERED_NAME_COOKIE, firstName(name));
      setBrowserCookie(REMEMBERED_PHONE_COOKIE, phone);
      router.replace(routeForRole(payload?.portal_role));
      router.refresh();
    } catch (error) {
      setStatus(error instanceof Error ? error.message : t("errCode"));
    } finally { setBusy(false); }
  }

  const sessionExpired = searchParams.get("reason") === "session-expired";
  const phoneEnabled = Boolean(boot?.phone_sign_in?.enabled);
  const delivery = boot?.phone_sign_in?.delivery_channel;
  const isWhatsapp = delivery !== "sms";
  const example = boot?.phone_entry?.countries?.find((c) => c.country === country)?.example || "98765 43210";
  const codeCta = isWhatsapp ? t("getCodeWhatsapp") : t("getCodeSms");

  const waIcon = (
    <svg viewBox="0 0 24 24" width="21" height="21" aria-hidden="true" fill="currentColor"><path d="M17.5 14.4c-.3-.15-1.77-.87-2.04-.97-.27-.1-.47-.15-.67.15-.2.3-.77.97-.94 1.17-.17.2-.35.22-.65.07-.3-.15-1.26-.46-2.4-1.48-.89-.79-1.49-1.77-1.66-2.07-.17-.3-.02-.46.13-.61.13-.13.3-.35.45-.52.15-.17.2-.3.3-.5.1-.2.05-.37-.02-.52-.07-.15-.67-1.62-.92-2.22-.24-.58-.49-.5-.67-.51h-.57c-.2 0-.52.07-.79.37-.27.3-1.04 1.02-1.04 2.49 0 1.47 1.07 2.89 1.22 3.09.15.2 2.1 3.2 5.08 4.49.71.31 1.26.49 1.69.62.71.23 1.36.2 1.87.12.57-.09 1.77-.72 2.02-1.42.25-.7.25-1.3.17-1.42-.07-.13-.27-.2-.57-.35zM12.05 21.5a9.4 9.4 0 0 1-4.8-1.32l-.34-.2-3.57.94.95-3.48-.22-.36A9.42 9.42 0 1 1 12.05 21.5z" /></svg>
  );

  return (
    <main className="auth-shell" lang={lang}>
      <section className="auth-card phone-auth" aria-labelledby="login-title">
        <div className="auth-top">
          <Link href="/" className="brand-mark"><i aria-hidden="true" /> Fortune Farms</Link>
          <button type="button" className="lang-toggle" onClick={toggleLang} aria-label="Language">{t("langBtn")}</button>
        </div>

        {mode === "otp" ? (
          <>
            <p className="eyebrow">{t("eyebrow")}</p>
            <h1 id="login-title">{t("codeTitle")}</h1>
            <p className="muted">{isWhatsapp ? t("codeSentWhatsapp") : t("codeSentSms")}</p>
            <form onSubmit={verifyCode} className="auth-form">
              <label htmlFor="code">{t("codeLabel")}</label>
              <input id="code" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]*" maxLength={12} value={code} onChange={(e) => setCode(e.target.value)} required autoFocus />
              {status ? <p className="form-error" role="alert">{status}</p> : null}
              <button className="primary-action" disabled={busy}>{busy ? t("checking") : t("continue")} <span aria-hidden="true">→</span></button>
            </form>
            <button type="button" className="text-link auth-switch" onClick={() => { setMode("phone"); setStatus(null); setCode(""); }}>{t("useOther")}</button>
          </>
        ) : (
          <>
            <p className="eyebrow">{t("eyebrow")}</p>
            {returning
              ? <h1 id="login-title">{t("welcomeBack")} {firstName(rememberedName)}.</h1>
              : <h1 id="login-title">{phoneEnabled ? t("titleNew") : t("connecting")}</h1>}
            <p className="muted">
              {sessionExpired ? t("expired")
                : returning ? `${t("ledeReturn")} ${maskPhone(rememberedPhone)}`
                : phoneEnabled ? (isWhatsapp ? t("ledeNew") : t("ledeNewSms"))
                : t("connectingDetail")}
            </p>

            {phoneEnabled ? (
              <form onSubmit={requestCode} className="auth-form">
                {!returning ? (
                  <>
                    <label htmlFor="phone">{t("mobileLabel")}</label>
                    <div className="phone-entry">
                      <select aria-label="Country code" value={country} onChange={(e) => onCountry(e.target.value)}>
                        {(boot?.phone_entry?.countries || [{ country: "IN", name: "India", dial_code: "+91", example: "98765 43210" }]).map((c) => (
                          <option key={c.country} value={c.country}>{c.name} {c.dial_code}</option>
                        ))}
                      </select>
                      <input id="phone" type="tel" inputMode="tel" autoComplete="tel-national" placeholder={example} value={number} onChange={(e) => setNumber(e.target.value)} required autoFocus />
                    </div>
                  </>
                ) : null}
                {status ? <p className="form-error" role="alert">{status}</p> : null}
                <button className="wa-action" type="submit" disabled={busy}>
                  {isWhatsapp ? waIcon : null}
                  {busy ? t("sending") : returning ? t("resend") : codeCta}
                </button>
              </form>
            ) : null}

            {returning ? (
              <button type="button" className="text-link auth-switch" onClick={forgetMe}>{t("notYou")}</button>
            ) : null}
          </>
        )}
      </section>
    </main>
  );
}
