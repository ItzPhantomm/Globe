// @description Globe Selfbot inside Sunbird — connects directly to your active Discord session (no token or login needed). Just install and click Run.
// @version 1.0.2
// @author Globe
// @permissions discord gateway http messages

let running = false;
let myUserId = "";
let afkActive = false;
let afkReason = "AFK right now.";
let questRunning = false;
let questCancel = false;
const deletedCache = new Map();
const afkCooldowns = new Map();

const settings = phoenix.settings.define({
  info: {
    type: "notice",
    title: "Runs directly on your active Sunbird Discord session — zero token or login needed.",
  },
  autoStart: {
    type: "switch",
    title: "Auto-Run on Startup",
    description: "Automatically start Globe Selfbot when Discord opens",
    default: true,
  },
  prefix: {
    type: "text",
    title: "Command Prefix",
    default: "g.",
  },
  orbsOnly: {
    type: "switch",
    title: "Orb Quests Only",
    description: "Skip non-Orb quests when running g.quests",
    default: true,
  },
  runBtn: {
    type: "button",
    title: "Run Globe Selfbot",
    description: "Connects immediately to your signed-in account",
    onPress() {
      startSelfbot();
    },
  },
  stopBtn: {
    type: "button",
    title: "Stop Globe Selfbot",
    onPress() {
      stopSelfbot();
    },
  },
  questsBtn: {
    type: "button",
    title: "Run Orb Quests Now",
    description: "Auto-enroll and complete pending Discord Orb quests",
    onPress() {
      runQuests();
    },
  },
});

async function startSelfbot() {
  if (running) {
    phoenix.ui.toast("Globe Selfbot is already running.");
    return;
  }
  try {
    const me = await phoenix.discord.me();
    if (me && me.id) {
      myUserId = me.id;
    } else {
      const r = await phoenix.discord.get("/users/@me");
      if (r.ok) myUserId = r.json().id;
    }
    if (!myUserId) {
      phoenix.ui.toast("Sign into Discord first, then tap Run.");
      return;
    }
    running = true;
    phoenix.ui.notify({
      title: "Globe Selfbot Active",
      body: `Connected directly to account ${myUserId} (prefix: ${settings.prefix || "g."})`,
      durationMs: 5000,
    });
  } catch (err) {
    phoenix.ui.toast(`Start error: ${err}`);
  }
}

function stopSelfbot() {
  running = false;
  questCancel = true;
  phoenix.ui.toast("Globe Selfbot stopped.");
}

async function sendMsg(channelId, content, replyToId) {
  const body = { content: String(content).slice(0, 2000) };
  if (replyToId) body.message_reference = { message_id: replyToId };
  return phoenix.discord.post(`/channels/${channelId}/messages`, body);
}

async function delMsg(channelId, messageId) {
  try {
    await phoenix.discord.delete(`/channels/${channelId}/messages/${messageId}`);
  } catch (_) {}
}

// Track deleted messages for g.snipe
if (phoenix.gateway && phoenix.gateway.messageDelete) {
  phoenix.on(phoenix.gateway.messageDelete, (ev) => {
    if (!running || !ev || !ev.channel_id) return;
    const cached = deletedCache.get(ev.channel_id);
    if (cached && cached.id === ev.id) {
      deletedCache.set(`last:${ev.channel_id}`, cached);
    }
  });
}

// Listen to live messages
if (phoenix.gateway && phoenix.gateway.messageCreate) {
  phoenix.on(phoenix.gateway.messageCreate, async (msg) => {
  if (!msg || !msg.channel_id || !msg.id) return;

  // Keep lightweight ring cache for g.snipe
  if (msg.content && msg.author && !msg.author.bot) {
    deletedCache.set(msg.channel_id, {
      id: msg.id,
      author: msg.author.global_name || msg.author.username || "User",
      content: msg.content,
      ts: Date.now(),
    });
  }

  if (!running) return;
  if (!myUserId && msg.author) {
    const me = await phoenix.discord.me();
    if (me) myUserId = me.id;
  }

  // AFK auto-reply to others
  if (afkActive && msg.author && msg.author.id !== myUserId && !msg.author.bot) {
    const isDm = !msg.guild_id;
    const isMention = Array.isArray(msg.mentions) && msg.mentions.some((u) => u.id === myUserId);
    if (isDm || isMention) {
      const key = `${msg.channel_id}:${msg.author.id}`;
      const last = afkCooldowns.get(key) || 0;
      if (Date.now() - last > 300000) {
        afkCooldowns.set(key, Date.now());
        await sendMsg(msg.channel_id, `💤 **AFK:** ${afkReason}`, msg.id);
      }
    }
    return;
  }

  // Only execute commands from our own account
  if (!msg.author || msg.author.id !== myUserId) return;
  const prefix = (settings.prefix || "g.").trim();
  const content = (msg.content || "").trim();
  if (!content.startsWith(prefix)) return;

  const rest = content.slice(prefix.length).trim();
  const spaceIdx = rest.indexOf(" ");
  const cmd = (spaceIdx === -1 ? rest : rest.slice(0, spaceIdx)).toLowerCase();
  const args = spaceIdx === -1 ? "" : rest.slice(spaceIdx + 1).trim();

  if (cmd === "ping") {
    await delMsg(msg.channel_id, msg.id);
    const t0 = Date.now();
    await phoenix.discord.get("/users/@me");
    await sendMsg(msg.channel_id, `🌐 **Globe Pong:** \`${Date.now() - t0}ms\``);
  } else if (cmd === "say" && args) {
    await delMsg(msg.channel_id, msg.id);
    await sendMsg(msg.channel_id, args);
  } else if (cmd === "mock" && args) {
    await delMsg(msg.channel_id, msg.id);
    const mocked = args.split("").map((c, i) => (i % 2 ? c.toUpperCase() : c.toLowerCase())).join("");
    await sendMsg(msg.channel_id, mocked);
  } else if (cmd === "reverse" && args) {
    await delMsg(msg.channel_id, msg.id);
    await sendMsg(msg.channel_id, args.split("").reverse().join(""));
  } else if (cmd === "clap" && args) {
    await delMsg(msg.channel_id, msg.id);
    await sendMsg(msg.channel_id, args.split(/\s+/).join(" 👏 "));
  } else if (cmd === "afk") {
    await delMsg(msg.channel_id, msg.id);
    afkActive = true;
    afkReason = args || "AFK right now.";
    await sendMsg(msg.channel_id, `💤 AFK enabled: **${afkReason}**`);
  } else if (cmd === "unafk") {
    await delMsg(msg.channel_id, msg.id);
    afkActive = false;
    await sendMsg(msg.channel_id, "☀️ AFK disabled.");
  } else if (cmd === "snipe") {
    await delMsg(msg.channel_id, msg.id);
    const s = deletedCache.get(`last:${msg.channel_id}`);
    await sendMsg(msg.channel_id, s ? `🎯 **${s.author}:** ${s.content}` : "No deleted message cached here yet.");
  } else if (cmd === "quests") {
    await delMsg(msg.channel_id, msg.id);
    await sendMsg(msg.channel_id, "🪙 Starting Orb Quest Completer on this account...");
    runQuests();
  } else if (cmd === "help") {
    await delMsg(msg.channel_id, msg.id);
    await sendMsg(
      msg.channel_id,
      `**Globe Sunbird Selfbot** (\`${prefix}\`)\n` +
      `\`${prefix}ping\` · \`${prefix}say\` · \`${prefix}mock\` · \`${prefix}reverse\` · \`${prefix}clap\` · \`${prefix}snipe\` · \`${prefix}afk\` · \`${prefix}unafk\` · \`${prefix}quests\``
    );
  }
  });
}

// Direct Orb Quest Completer using Sunbird's own authenticated session
async function runQuests() {
  if (questRunning) {
    phoenix.ui.toast("Quest runner already running.");
    return;
  }
  questRunning = true;
  questCancel = false;
  try {
    const qr = await phoenix.discord.get("/quests/@me");
    if (!qr.ok) {
      phoenix.ui.toast(`Quests fetch failed (${qr.status})`);
      return;
    }
    const quests = (qr.json().quests || []).filter((q) => {
      const st = q.user_status || {};
      if (st.completed_at) return false;
      const rewards = (q.config && q.config.rewards_config && q.config.rewards_config.rewards) || [];
      const isOrbs = rewards.some((r) => r.type === 4 || (r.orb_quantity || 0) > 0);
      return settings.orbsOnly ? isOrbs : true;
    });

    if (!quests.length) {
      phoenix.ui.toast("No pending quests found.");
      return;
    }

    phoenix.ui.notify({ title: "Quests Started", body: `Processing ${quests.length} quest(s)...`, durationMs: 4000 });

    for (const q of quests) {
      if (questCancel) break;
      const qid = q.id;
      const name = (q.config && q.config.messages && q.config.messages.quest_name) || qid;
      const st = q.user_status || {};
      if (!st.enrolled_at) {
        await phoenix.discord.post(`/quests/${qid}/enroll`, { location: 11, is_targeted: false });
        await phoenix.sleep(2500);
      }
      const tasks = ((q.config && (q.config.task_config_v2 || q.config.task_config)) || {}).tasks || {};
      const taskKey = Object.keys(tasks)[0];
      if (!taskKey) continue;
      const target = Number((tasks[taskKey] && tasks[taskKey].target) || 60);
      let done = Number((st.progress && st.progress[taskKey] && st.progress[taskKey].value) || 0);

      if (taskKey.includes("WATCH_VIDEO")) {
        while (done < target && !questCancel) {
          const next = Math.min(target, done + 5);
          const vr = await phoenix.discord.post(`/quests/${qid}/video-progress`, { timestamp: next });
          if (vr.ok) {
            done = next;
            if (vr.json().completed_at) break;
          } else {
            await phoenix.sleep(4000);
          }
          await phoenix.sleep(3500);
        }
      } else {
        const appId = (q.config && q.config.application && q.config.application.id) || "";
        while (done < target && !questCancel) {
          const body = { terminal: false };
          if (taskKey === "PLAY_ACTIVITY" || taskKey === "STREAM_ON_DESKTOP") {
            body.stream_key = `call:${qid}:1`;
          } else if (appId) {
            body.application_id = appId;
          }
          const hr = await phoenix.discord.post(`/quests/${qid}/heartbeat`, body);
          if (hr.ok) {
            const hd = hr.json();
            const val = hd.progress && hd.progress[taskKey] && hd.progress[taskKey].value;
            done = val != null ? Number(val) : Math.min(target, done + 25);
            if (hd.completed_at || done >= target) {
              await phoenix.discord.post(`/quests/${qid}/heartbeat`, { ...body, terminal: true });
              break;
            }
          }
          await phoenix.sleep(24000);
        }
      }
      phoenix.ui.toast(`Completed quest: ${name}`);
    }
    phoenix.ui.notify({ title: "Quests Done", body: "All eligible quests finished.", durationMs: 5000 });
  } catch (err) {
    phoenix.ui.toast(`Quest error: ${err}`);
  } finally {
    questRunning = false;
  }
}

phoenix.commands.register({
  name: "globe-run",
  description: "Start/stop Globe Selfbot on this account",
  execute() {
    if (running) stopSelfbot();
    else startSelfbot();
  },
});

phoenix.commands.register({
  name: "globe-quests",
  description: "Run Orb Quest Completer directly from Sunbird",
  execute() {
    runQuests();
  },
});

phoenix.onUnload(() => {
  stopSelfbot();
});

if (settings.autoStart) {
  startSelfbot();
}
