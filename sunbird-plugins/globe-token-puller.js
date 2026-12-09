// @description Pulls a fresh Discord token using your own device IP (with 2FA/backup code support) and copies it to clipboard
// @version 1.0.0
// @author Globe
// @permissions discord, http
// @platform android, ios, windows, linux, macos
// @enabled true

const MOBILE_PROPS = {
  os: "Android",
  browser: "Discord Android",
  device: "Pixel 7 Pro",
  system_locale: "en-US",
  client_version: "225.17 - rn",
  release_channel: "googleRelease",
  device_vendor_id: "8fbbce30-bf52-44ec-9429-546beef21870",
  browser_user_agent: "",
  browser_version: "",
  os_version: "34",
  client_build_number: 225017,
  client_event_source: null,
};

function b64Encode(str) {
  const chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=";
  let out = "";
  let i = 0;
  while (i < str.length) {
    const c1 = str.charCodeAt(i++);
    const c2 = str.charCodeAt(i++);
    const c3 = str.charCodeAt(i++);
    const e1 = c1 >> 2;
    const e2 = ((c1 & 3) << 4) | (c2 >> 4);
    let e3 = ((c2 & 15) << 2) | (c3 >> 6);
    let e4 = c3 & 63;
    if (isNaN(c2)) e3 = e4 = 64;
    else if (isNaN(c3)) e4 = 64;
    out += chars.charAt(e1) + chars.charAt(e2) + chars.charAt(e3) + chars.charAt(e4);
  }
  return out;
}

const DISCORD_HEADERS = {
  "Content-Type": "application/json",
  "User-Agent": "Discord-Android/225017; Mozilla/5.0 (Linux; Android 14; Pixel 7 Pro Build/UQ1A.240205.004; wv)",
  "X-Super-Properties": b64Encode(JSON.stringify(MOBILE_PROPS)),
  "X-Discord-Locale": "en-US",
  "Accept-Language": "en-US",
};

let pendingTicket = "";

const settings = phoenix.settings.define({
  note: {
    type: "notice",
    title: "Sunbird hides active session headers from plugins — this pulls a fresh token directly on your phone IP and copies it.",
  },
  login: {
    type: "text",
    title: "Email or Phone",
    description: "Discord account email or phone number",
    default: "",
  },
  password: {
    type: "secret",
    title: "Password",
    description: "Discord account password",
    default: "",
  },
  mfaMode: {
    type: "select",
    title: "2FA Method",
    options: [
      { value: "totp", label: "Authenticator App (6-digit)" },
      { value: "backup", label: "Backup Code (8-char)" },
      { value: "sms", label: "SMS Code" },
    ],
    default: "totp",
  },
  mfaCode: {
    type: "text",
    title: "2FA / Backup Code",
    description: "Enter after clicking Pull Token if prompted",
    default: "",
  },
  pullBtn: {
    type: "button",
    title: "Pull Fresh Token & Copy",
    description: "Signs in and copies token directly to your clipboard",
    onPress() {
      pullToken();
    },
  },
  verifyMfaBtn: {
    type: "button",
    title: "Submit 2FA / Backup Code",
    description: "Completes login using the ticket from Pull Token",
    onPress() {
      submitMfa();
    },
  },
});

async function pullToken() {
  const login = (settings.login || "").trim();
  const password = settings.password || "";
  if (!login || !password) {
    phoenix.ui.toast("Enter Email/Phone and Password in settings first.");
    return;
  }

  try {
    phoenix.ui.toast("Contacting Discord auth...");
    const resp = await phoenix.fetch("https://discord.com/api/v9/auth/login", {
      method: "POST",
      headers: DISCORD_HEADERS,
      body: {
        login,
        password,
        undelete: false,
        login_source: null,
        gift_code_sku_id: null,
      },
    });
    const data = resp.json();

    if (resp.ok && data.token) {
      finishToken(data.token);
      return;
    }

    if (resp.ok && data.mfa && data.ticket) {
      pendingTicket = data.ticket;
      phoenix.storage.set("pendingTicket", pendingTicket);
      phoenix.ui.notify({
        title: "2FA Required",
        body: "Enter your 2FA or Backup Code in settings and tap 'Submit 2FA / Backup Code'.",
        durationMs: 7000,
      });
      return;
    }

    const msg = data.captcha_key
      ? "Discord requested captcha. Open Discord once, then retry."
      : (data.message || `HTTP ${resp.status}`);
    phoenix.ui.toast(`Failed: ${msg}`);
  } catch (err) {
    phoenix.ui.toast(`Error: ${err}`);
  }
}

async function submitMfa() {
  const ticket = pendingTicket || phoenix.storage.get("pendingTicket") || "";
  const rawCode = (settings.mfaCode || "").trim();
  if (!ticket) {
    phoenix.ui.toast("Tap 'Pull Fresh Token & Copy' first to get an MFA ticket.");
    return;
  }
  if (!rawCode) {
    phoenix.ui.toast("Enter your 2FA or backup code first.");
    return;
  }

  const clean = rawCode.replace(/[\s-]/g, "");
  const isBackup = settings.mfaMode === "backup" || (clean.length === 8 && !/^\d+$/.test(clean));
  const ep = isBackup
    ? "https://discord.com/api/v9/auth/mfa/backup"
    : settings.mfaMode === "sms"
      ? "https://discord.com/api/v9/auth/mfa/sms"
      : "https://discord.com/api/v9/auth/mfa/totp";

  try {
    const resp = await phoenix.fetch(ep, {
      method: "POST",
      headers: DISCORD_HEADERS,
      body: {
        code: isBackup ? clean.toLowerCase() : clean,
        ticket,
        login_source: null,
      },
    });
    const data = resp.json();
    if (resp.ok && data.token) {
      pendingTicket = "";
      phoenix.storage.delete("pendingTicket");
      finishToken(data.token);
      return;
    }
    phoenix.ui.toast(`2FA failed: ${data.message || resp.status}`);
  } catch (err) {
    phoenix.ui.toast(`2FA error: ${err}`);
  }
}

function finishToken(token) {
  phoenix.ui.copy(token);
  phoenix.storage.set("lastToken", token);
  phoenix.ui.notify({
    title: "Token Copied",
    body: `${token.slice(0, 10)}...${token.slice(-4)} copied to clipboard.`,
    durationMs: 6000,
  });
}

phoenix.commands.register({
  name: "pulltoken",
  description: "Pull a fresh Discord token using saved credentials and copy to clipboard",
  execute() {
    pullToken();
    return;
  },
});
