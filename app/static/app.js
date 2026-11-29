// Shopping Agent client. No inline scripts (CSP), everything wired here.
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);

  // ---------------------------------------------------------- service worker
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch((e) => console.warn("SW failed", e));
  }

  // ---------------------------------------------------------- online status
  function updateNet() {
    const el = $("net-status");
    if (el) el.hidden = navigator.onLine;
  }
  window.addEventListener("online", updateNet);
  window.addEventListener("offline", updateNet);

  // ---------------------------------------------------------- helpers
  function b64urlToBuf(s) {
    s = s.replace(/-/g, "+").replace(/_/g, "/");
    while (s.length % 4) s += "=";
    const bin = atob(s);
    const buf = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
    return buf.buffer;
  }
  function bufToB64url(buf) {
    const bytes = new Uint8Array(buf);
    let bin = "";
    for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
    return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }
  async function postJSON(url, body) {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      credentials: "same-origin",
      body: JSON.stringify(body || {}),
    });
    let data = {};
    try { data = await res.json(); } catch (_) { /* empty */ }
    if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
    return data;
  }
  const isIOS = /iphone|ipad|ipod/i.test(navigator.userAgent) ||
    (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const isStandalone = window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;

  // ---------------------------------------------------------- passkeys
  function creationOptionsFromJSON(o) {
    if (window.PublicKeyCredential && PublicKeyCredential.parseCreationOptionsFromJSON) {
      return PublicKeyCredential.parseCreationOptionsFromJSON(o);
    }
    return {
      ...o,
      challenge: b64urlToBuf(o.challenge),
      user: { ...o.user, id: b64urlToBuf(o.user.id) },
      excludeCredentials: (o.excludeCredentials || []).map((c) => ({ ...c, id: b64urlToBuf(c.id) })),
    };
  }
  function requestOptionsFromJSON(o) {
    if (window.PublicKeyCredential && PublicKeyCredential.parseRequestOptionsFromJSON) {
      return PublicKeyCredential.parseRequestOptionsFromJSON(o);
    }
    return {
      ...o,
      challenge: b64urlToBuf(o.challenge),
      allowCredentials: (o.allowCredentials || []).map((c) => ({ ...c, id: b64urlToBuf(c.id) })),
    };
  }
  function credentialToJSON(cred) {
    if (typeof cred.toJSON === "function") {
      try { return cred.toJSON(); } catch (_) { /* fall through */ }
    }
    const r = cred.response;
    const out = {
      id: cred.id,
      rawId: bufToB64url(cred.rawId),
      type: cred.type,
      clientExtensionResults: cred.getClientExtensionResults ? cred.getClientExtensionResults() : {},
      authenticatorAttachment: cred.authenticatorAttachment || undefined,
      response: { clientDataJSON: bufToB64url(r.clientDataJSON) },
    };
    if (r.attestationObject) {
      out.response.attestationObject = bufToB64url(r.attestationObject);
      if (r.getTransports) out.response.transports = r.getTransports();
    } else {
      out.response.authenticatorData = bufToB64url(r.authenticatorData);
      out.response.signature = bufToB64url(r.signature);
      if (r.userHandle) out.response.userHandle = bufToB64url(r.userHandle);
    }
    return out;
  }

  async function passkeyLogin() {
    const status = $("passkey-status");
    status.textContent = "";
    try {
      const { challenge_id, options } = await postJSON("/auth/passkey/login/options");
      const cred = await navigator.credentials.get({ publicKey: requestOptionsFromJSON(options) });
      const res = await postJSON("/auth/passkey/login/verify", { challenge_id, credential: credentialToJSON(cred) });
      window.location.href = res.redirect || "/";
    } catch (e) {
      status.textContent = e.name === "NotAllowedError" ? "Cancelled." : e.message;
    }
  }

  async function passkeyAdd() {
    const status = $("passkey-add-status");
    status.textContent = "";
    try {
      const { challenge_id, options } = await postJSON("/auth/passkey/register/options");
      const cred = await navigator.credentials.create({ publicKey: creationOptionsFromJSON(options) });
      const name = ($("passkey-name") && $("passkey-name").value) || defaultDeviceName();
      await postJSON("/auth/passkey/register/verify", { challenge_id, credential: credentialToJSON(cred), name });
      window.location.reload();
    } catch (e) {
      status.textContent = e.name === "NotAllowedError" ? "Cancelled." :
        e.name === "InvalidStateError" ? "This device already has a passkey." : e.message;
    }
  }
  function defaultDeviceName() {
    if (isIOS) return "iPhone";
    if (/android/i.test(navigator.userAgent)) return "Android";
    return "Browser";
  }

  // ---------------------------------------------------------- push
  async function pushState() {
    const state = $("push-state");
    if (!state) return;
    const enable = $("push-enable"), disable = $("push-disable");
    if (!("serviceWorker" in navigator) || !("PushManager" in window)) {
      state.textContent = isIOS && !isStandalone
        ? "On iPhone, add the app to your home screen first, then open it from there."
        : "This browser does not support push notifications.";
      return;
    }
    if (Notification.permission === "denied") {
      state.textContent = "Notifications are blocked. Allow them in your browser or system settings.";
      return;
    }
    const reg = await navigator.serviceWorker.ready;
    const sub = await reg.pushManager.getSubscription();
    if (sub) {
      state.textContent = "Notifications are on for this device.";
      enable.hidden = true; disable.hidden = false;
    } else {
      state.textContent = "Notifications are off for this device.";
      enable.hidden = false; disable.hidden = true;
    }
  }

  async function pushEnable() {
    const state = $("push-state");
    try {
      // Permission is requested only here, from an explicit tap (required on iOS).
      const perm = await Notification.requestPermission();
      if (perm !== "granted") { state.textContent = "Permission not granted."; return; }
      const res = await fetch("/push/public-key", { credentials: "same-origin" });
      if (!res.ok) throw new Error("Push is not configured on the server.");
      const { key } = await res.json();
      const reg = await navigator.serviceWorker.ready;
      const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64urlToBuf(key) });
      await postJSON("/push/subscribe", sub.toJSON());
    } catch (e) {
      state.textContent = e.message;
      return;
    }
    pushState();
  }

  async function pushDisable() {
    const reg = await navigator.serviceWorker.ready;
    const sub = await reg.pushManager.getSubscription();
    if (sub) {
      await postJSON("/push/unsubscribe", { endpoint: sub.endpoint }).catch(() => {});
      await sub.unsubscribe();
    }
    pushState();
  }

  // ---------------------------------------------------------- install
  let deferredInstall = null;
  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    deferredInstall = e;
    const btn = $("install-btn");
    if (btn) btn.hidden = false;
  });
  function installState() {
    const el = $("install-state");
    if (!el) return;
    if (isStandalone) { el.textContent = "Installed. You are using the home screen app."; return; }
    el.textContent = "Not installed on this device.";
    if (isIOS) $("ios-install").hidden = false;
  }

  // ---------------------------------------------------------- wire up
  document.addEventListener("DOMContentLoaded", () => {
    updateNet();
    installState();
    pushState();

    const on = (id, fn) => { const el = $(id); if (el) el.addEventListener("click", fn); };
    on("passkey-login", passkeyLogin);
    on("passkey-add", passkeyAdd);
    on("push-enable", pushEnable);
    on("push-disable", pushDisable);
    on("retry", () => window.location.reload());
    on("install-btn", async () => {
      if (!deferredInstall) return;
      deferredInstall.prompt();
      await deferredInstall.userChoice;
      deferredInstall = null;
      $("install-btn").hidden = true;
    });

    // Hide passkey button where WebAuthn is unavailable.
    const pl = $("passkey-login");
    if (pl && !window.PublicKeyCredential) pl.hidden = true;
  });
})();
