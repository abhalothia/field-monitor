(function () {
  "use strict";

  var STRINGS = {
    en: {
      kickerFallback: "Your farm operation",
      title: "Talk to Fortune AgroCEO.",
      detail: "Your number is your access.",
      whatsappCta: "Talk to Fortune AgroCEO",
      whatsappHelp: "Opens WhatsApp. Say hello and we'll help you right away.",
      or: "or sign in to your portal",
      mobileLabel: "Mobile number",
      countryLabel: "Country code",
      phoneHelp: "Enter your approved number after the country code. You can also paste a full + number.",
      sendCode: "Send code",
      codeLabel: "One-time code",
      codeHelp: "Enter the code sent to your phone.",
      continue: "Continue",
      useOther: "Use another number",
      signOut: "Sign out",
      codeArriveWhatsapp: "Your one-time code will arrive on WhatsApp.",
      codeArriveSms: "Your one-time code will arrive by SMS.",
      signInConnecting: "Phone sign-in is being connected.",
      signInConnectingDetail: "This portal will open as soon as its verified phone service is ready.",
      enterCodeTitle: "Enter your code.",
      signedInTitle: "You are signed in.",
      signInTitle: "Talk to Fortune AgroCEO.",
      errCountryCode: "Use country code, for example +91 98765 43210.",
      errEnterCode: "Enter the code from your phone.",
      signedInOk: "Signed in.",
      nothingAssigned: "Nothing is assigned right now.",
      farmerWorkspaceTitle: "Your farm updates",
      farmerWorkspaceCopy: "Only your reviewed farm requests and work appear here.",
      workerWorkspaceTitle: "Your field work",
      workerWorkspaceCopy: "Only work and requests assigned to you appear here.",
      sending: "Sending…",
      checking: "Checking…",
      toggle: "हिं"
    },
    hi: {
      kickerFallback: "आपका खेत संचालन",
      title: "फॉर्च्यून AgroCEO से बात करें।",
      detail: "आपका नंबर ही आपकी पहुँच है।",
      whatsappCta: "फॉर्च्यून AgroCEO से बात करें",
      whatsappHelp: "WhatsApp खुलेगा। बस नमस्ते कहें, हम तुरंत मदद करेंगे।",
      or: "या अपने पोर्टल में साइन इन करें",
      mobileLabel: "मोबाइल नंबर",
      countryLabel: "देश कोड",
      phoneHelp: "देश कोड के बाद अपना स्वीकृत नंबर दर्ज करें। आप पूरा + नंबर भी पेस्ट कर सकते हैं।",
      sendCode: "कोड भेजें",
      codeLabel: "वन-टाइम कोड",
      codeHelp: "अपने फ़ोन पर आया कोड दर्ज करें।",
      continue: "आगे बढ़ें",
      useOther: "दूसरा नंबर इस्तेमाल करें",
      signOut: "साइन आउट",
      codeArriveWhatsapp: "आपका वन-टाइम कोड WhatsApp पर आएगा।",
      codeArriveSms: "आपका वन-टाइम कोड SMS पर आएगा।",
      signInConnecting: "फ़ोन साइन-इन जोड़ा जा रहा है।",
      signInConnectingDetail: "सत्यापित फ़ोन सेवा तैयार होते ही यह पोर्टल खुल जाएगा।",
      enterCodeTitle: "अपना कोड दर्ज करें।",
      signedInTitle: "आप साइन इन हैं।",
      signInTitle: "फॉर्च्यून AgroCEO से बात करें।",
      errCountryCode: "देश कोड के साथ लिखें, जैसे +91 98765 43210.",
      errEnterCode: "अपने फ़ोन का कोड दर्ज करें।",
      signedInOk: "साइन इन हो गए।",
      nothingAssigned: "अभी कुछ भी असाइन नहीं है।",
      farmerWorkspaceTitle: "आपके खेत के अपडेट",
      farmerWorkspaceCopy: "यहाँ केवल आपके समीक्षित खेत अनुरोध और काम दिखते हैं।",
      workerWorkspaceTitle: "आपका फ़ील्ड काम",
      workerWorkspaceCopy: "यहाँ केवल आपको सौंपा गया काम और अनुरोध दिखते हैं।",
      sending: "भेजा जा रहा है…",
      checking: "जाँचा जा रहा है…",
      toggle: "EN"
    }
  };

  var LANG_KEY = "agroceo_portal_lang";

  var phoneForm = document.getElementById("phone-form");
  var codeForm = document.getElementById("code-form");
  var countrySelect = document.getElementById("country-code");
  var phoneInput = document.getElementById("phone");
  var codeInput = document.getElementById("code");
  var message = document.getElementById("portal-message");
  var detail = document.getElementById("portal-detail");
  var title = document.getElementById("portal-title");
  var kicker = document.getElementById("portal-kicker");
  var codeDetail = document.getElementById("code-detail");
  var requestButton = document.getElementById("request-code");
  var verifyButton = document.getElementById("verify-code");
  var signedInState = document.getElementById("signed-in-state");
  var signedInCopy = document.getElementById("signed-in-copy");
  var workspaceTitle = document.getElementById("workspace-title");
  var workspaceItems = document.getElementById("workspace-items");
  var languageToggle = document.getElementById("language-toggle");
  var whatsappStart = document.getElementById("whatsapp-start");
  var whatsappLink = document.getElementById("whatsapp-start-link");

  var phone = "";
  var enabled = false;
  var lang = "en";
  var deliveryChannel = null;
  var whatsappConfig = null;

  function t(key) {
    return (STRINGS[lang] && STRINGS[lang][key]) || STRINGS.en[key] || "";
  }

  function applyLanguage() {
    document.documentElement.lang = lang;
    document.querySelectorAll("[data-i18n]").forEach(function (el) {
      var key = el.getAttribute("data-i18n");
      if (STRINGS[lang][key] || STRINGS.en[key]) el.textContent = t(key);
    });
    languageToggle.textContent = t("toggle");
    languageToggle.setAttribute("aria-label", lang === "hi" ? "Switch to English" : "हिंदी में बदलें");
    if (deliveryChannel) {
      var copy = deliveryChannel === "whatsapp" ? t("codeArriveWhatsapp") : t("codeArriveSms");
      detail.textContent = copy;
      codeDetail.textContent = copy;
    }
    updateWhatsappLink();
  }

  function setLanguage(next) {
    lang = STRINGS[next] ? next : "en";
    try { localStorage.setItem(LANG_KEY, lang); } catch (error) { /* private mode */ }
    applyLanguage();
  }

  function updateWhatsappLink() {
    if (!whatsappConfig || !whatsappConfig.enabled || !whatsappConfig.number) return;
    var prefill = (whatsappConfig.prefill && (whatsappConfig.prefill[lang] || whatsappConfig.prefill.en)) || "";
    whatsappLink.href = "https://wa.me/" + whatsappConfig.number +
      (prefill ? "?text=" + encodeURIComponent(prefill) : "");
  }

  function showMessage(text, ok) {
    message.textContent = text || "";
    message.className = "portal-message" + (ok ? " ok" : "");
  }

  function normalisePhone(value) {
    var raw = value.trim();
    if (raw.charAt(0) === "+") return raw.replace(/[^+\d]/g, "");
    var selected = countrySelect.options[countrySelect.selectedIndex];
    var dialCode = selected ? selected.getAttribute("data-dial-code") : "+91";
    return dialCode + raw.replace(/\D/g, "");
  }

  function configurePhoneEntry(entry) {
    if (!entry || !Array.isArray(entry.countries)) return;
    countrySelect.replaceChildren();
    entry.countries.forEach(function (country) {
      var option = document.createElement("option");
      option.value = country.country;
      option.textContent = country.name + " " + country.dial_code;
      option.setAttribute("data-dial-code", country.dial_code);
      option.setAttribute("data-example", country.example);
      countrySelect.appendChild(option);
    });
    countrySelect.value = entry.default_country || "IN";
    if (!countrySelect.value) countrySelect.value = "IN";
    updatePhoneExample();
  }

  function updatePhoneExample() {
    var selected = countrySelect.options[countrySelect.selectedIndex];
    phoneInput.placeholder = selected ? selected.getAttribute("data-example") || t("mobileLabel") : t("mobileLabel");
  }

  function setBusy(button, busy, text) {
    button.disabled = busy;
    if (text) button.textContent = text;
  }

  async function api(path, options) {
    var response = await fetch(path, Object.assign({
      headers: { "Content-Type": "application/json" }, credentials: "same-origin"
    }, options || {}));
    var payload = null;
    try { payload = await response.json(); } catch (error) { payload = {}; }
    if (!response.ok) throw new Error(payload.detail || "Please try again.");
    return payload;
  }

  function pickInitialLanguage(bootstrap) {
    var stored = null;
    try { stored = localStorage.getItem(LANG_KEY); } catch (error) { stored = null; }
    if (stored && STRINGS[stored]) return stored;
    var fromServer = bootstrap.language && bootstrap.language.default;
    return STRINGS[fromServer] ? fromServer : "en";
  }

  async function load() {
    try {
      var bootstrap = await api("/api/v1/portal/bootstrap");
      lang = pickInitialLanguage(bootstrap);
      whatsappConfig = bootstrap.whatsapp_start || null;
      if (whatsappConfig && whatsappConfig.enabled && whatsappConfig.number) {
        whatsappStart.hidden = false;
      }
      kicker.textContent = bootstrap.portal.name;
      document.title = "AGRO CEO — " + bootstrap.portal.name;
      enabled = Boolean(bootstrap.phone_sign_in.enabled);
      configurePhoneEntry(bootstrap.phone_entry);
      deliveryChannel = bootstrap.phone_sign_in.delivery_channel;
      applyLanguage();
      if (!enabled) {
        deliveryChannel = null;
        title.textContent = t("signInConnecting");
        detail.textContent = t("signInConnectingDetail");
        phoneForm.hidden = true;
        return;
      }
      var session = await api("/api/v1/portal/session");
      if (session.next_path === "/manager") {
        window.location.assign(session.next_path);
      } else {
        await showOwnPortal(session);
      }
    } catch (error) {
      applyLanguage();
      if (error.message !== "phone sign-in is required") {
        showMessage(error.message);
      }
    }
  }

  async function showOwnPortal(session) {
    phoneForm.hidden = true;
    codeForm.hidden = true;
    if (whatsappStart) whatsappStart.hidden = true;
    signedInState.hidden = false;
    title.textContent = t("signedInTitle");
    workspaceItems.replaceChildren();
    if (session.portal_role === "farmer") {
      workspaceTitle.textContent = t("farmerWorkspaceTitle");
      signedInCopy.textContent = t("farmerWorkspaceCopy");
    } else {
      workspaceTitle.textContent = t("workerWorkspaceTitle");
      signedInCopy.textContent = t("workerWorkspaceCopy");
    }
    try {
      var overview = await api("/api/v1/portal/my/overview");
      var items = (overview.requests || []).concat(overview.work || []);
      if (!items.length) {
        var empty = document.createElement("p");
        empty.className = "field-help";
        empty.textContent = t("nothingAssigned");
        workspaceItems.appendChild(empty);
      } else {
        items.forEach(function (item) {
          var card = document.createElement("article");
          card.className = "workspace-item";
          var heading = document.createElement("strong");
          heading.textContent = item.title || String(item.request_kind || "Field request").replace(/_/g, " ");
          var context = document.createElement("span");
          context.textContent = [item.field_name, item.crop_name, item.status].filter(Boolean).join(" · ");
          card.appendChild(heading);
          card.appendChild(context);
          workspaceItems.appendChild(card);
        });
      }
    } catch (error) {
      showMessage(error.message);
    }
  }

  phoneForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    if (!enabled) return;
    phone = normalisePhone(phoneInput.value);
    if (!/^\+[1-9][0-9]{7,14}$/.test(phone)) {
      showMessage(t("errCountryCode"));
      phoneInput.focus();
      return;
    }
    setBusy(requestButton, true, t("sending"));
    showMessage("");
    try {
      await api("/api/v1/portal/auth/request-code", { method: "POST", body: JSON.stringify({ phone: phone }) });
      phoneForm.hidden = true;
      if (whatsappStart) whatsappStart.hidden = true;
      codeForm.hidden = false;
      title.textContent = t("enterCodeTitle");
      codeInput.focus();
    } catch (error) {
      showMessage(error.message);
    } finally {
      setBusy(requestButton, false, t("sendCode"));
    }
  });

  codeForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    var code = codeInput.value.trim();
    if (!/^[0-9]{4,12}$/.test(code)) {
      showMessage(t("errEnterCode"));
      return;
    }
    setBusy(verifyButton, true, t("checking"));
    showMessage("");
    try {
      var result = await api("/api/v1/portal/auth/verify-code", {
        method: "POST", body: JSON.stringify({ phone: phone, code: code })
      });
      showMessage(t("signedInOk"), true);
      if (result.next_path === "/manager") {
        window.location.assign(result.next_path);
      } else {
        await showOwnPortal({ portal_role: result.portal_role });
      }
    } catch (error) {
      showMessage(error.message);
    } finally {
      setBusy(verifyButton, false, t("continue"));
    }
  });

  document.getElementById("use-other-number").addEventListener("click", function () {
    codeForm.hidden = true;
    phoneForm.hidden = false;
    if (whatsappStart && whatsappConfig && whatsappConfig.enabled && whatsappConfig.number) whatsappStart.hidden = false;
    codeInput.value = "";
    title.textContent = t("signInTitle");
    showMessage("");
    phoneInput.focus();
  });

  countrySelect.addEventListener("change", updatePhoneExample);

  languageToggle.addEventListener("click", function () {
    setLanguage(lang === "hi" ? "en" : "hi");
  });

  document.getElementById("sign-out").addEventListener("click", async function () {
    try { await api("/api/v1/portal/auth/logout", { method: "POST" }); } catch (error) { /* best effort */ }
    window.location.reload();
  });

  load();
}());
