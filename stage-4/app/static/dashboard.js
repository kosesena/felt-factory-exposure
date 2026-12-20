(function(){
"use strict";

const byId = id => document.getElementById(id);
const all = query => document.querySelectorAll(query);
const token = byId("token");
const filter = byId("filter");
const failure = byId("failure");
const thread = byId("thread");
const starField = byId("stars");
const crew = [
  ["Lead", "Next steps", 42, 54],
  ["Core", "System facts", 58, 54],
  ["Product", "Navigation", 36, 85],
  ["Audit", "Uncertainty", 50, 85],
  ["Verify", "Evidence", 64, 85],
];
const names = {fleet:"Fleet overview", control:"Control Room", factory:"Star Factory", galaxy:"Galaxy"};
let view = "fleet";
let tab = "group";
let speaker = "Lead";
let snapshot = null;
let selected = null;
let origin = null;
let pending = null;
let replayTimer;
const reduced = matchMedia("(prefers-reduced-motion: reduce)");
let paused = reduced.matches;

function node(tag, text, className) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (className) el.className = className;
  return el;
}

function portrait(name) {
  const icon = node("span", undefined, `portrait ${name}`);
  icon.setAttribute("aria-hidden", "true");
  return icon;
}

for (const [name, role, x, y] of crew) {
  const badge = node("span", name, "desk");
  badge.style.left = x + "%";
  badge.style.top = y + "%";
  byId("desks").append(badge);
  const person = node("button");
  const label = node("span", name);
  label.append(node("small", role));
  person.append(portrait(name), label);
  person.onclick = () => {
    speaker = name;
    displayChat("profile");
    thread.focus();
  };
  byId("crew").append(person);
}

function stateOf(item) {
  return item.exploited ? "exploited" : item.overdue ? "overdue" : "open";
}

function itemId(item) {
  return `${item.deployment_id}/${item.advisory_id}`;
}

function acceptanceNote(item) {
  return item.accepted_until == null ? "" : `Risk accepted through day ${item.accepted_until}`;
}

function discussion(item) {
  if (!item) return [
    "Choose an exposure in Galaxy to review it here.",
    "The fleet summary covers every ecosystem.",
    "Open Fleet with your ops token, then choose an ecosystem.",
    "This conversation is a simulation. It does not change any deployment.",
    "Each star corresponds to a row in the current exposure list."
  ];
  const {deployment_id:d, advisory_id:a, ecosystem:e, package:p, version:v,
         opened_day:opened, fix_by:due, exploited, overdue} = item;
  const acceptance = acceptanceNote(item);
  return [
    acceptance
      ? `Review ${a} on ${d} by the end of day ${item.accepted_until}. The fix-by day is ${due}.`
      : `${exploited || overdue ? "Prioritize" : "Schedule"} a review of ${a} on ${d}. The fix-by day is ${due}.`,
    `${d} runs ${e} ${p} at ${v}. This exposure opened on day ${opened}.`,
    `In Fleet, choose ${e} and look for ${d} / ${a}. Press Escape here to return to its star.`,
    acceptance
      ? `${acceptance}. On day ${snapshot.summary.day}, ${a} on ${d} adds 0 to the fleet risk score. The record alone cannot confirm an available fix.`
      : `${a} is ${overdue ? "past" : "within"} its deadline on day ${snapshot.summary.day}. The exposure record alone cannot confirm an available fix.`,
    `The record for ${a} shows exploited = ${exploited}, overdue = ${overdue}. Its displayed state is ${stateOf(item)}.`
  ];
}

function displayChat(mode = "group", replay = false) {
  clearTimeout(replayTimer);
  tab = mode;
  for (const button of all("[data-tab]")) {
    button.setAttribute("aria-pressed", String(button.dataset.tab === mode));
  }
  thread.replaceChildren();
  thread.scrollTop = 0;
  const messages = discussion(selected);
  if (mode === "activity") {
    if (!selected) {
      thread.append(node("p", "Choose a star to see its exposure dates."));
      return;
    }
    thread.append(node("h3", itemId(selected)));
    for (const [label, value] of [["Opened", selected.opened_day], ["Fix by", selected.fix_by], ["Fleet day", snapshot.summary.day]]) {
      thread.append(node("p", `${label} · Day ${value}`));
    }
    const acceptance = acceptanceNote(selected);
    if (acceptance) thread.append(node("p", acceptance));
    return;
  }
  const cards = crew.map(([name, role], i) => {
    const card = node("article", undefined, "message");
    const body = node("div");
    const heading = node("strong", name, name);
    heading.append(node("small", role));
    body.append(heading, node("p", messages[i]));
    card.append(portrait(name), body);
    return card;
  });
  if (mode === "profile") {
    const picker = node("select");
    picker.setAttribute("aria-label", "Crew member");
    for (const [name] of crew) picker.add(new Option(name, name));
    picker.value = speaker;
    function showProfile() {
      speaker = picker.value;
      thread.replaceChildren(picker, cards[crew.findIndex(([name]) => name === speaker)]);
    }
    picker.onchange = showProfile;
    showProfile();
  } else if (replay && !paused) {
    function show(i) {
      thread.append(cards[i]);
      thread.scrollTop = thread.scrollHeight;
      if (i + 1 < cards.length) replayTimer = setTimeout(() => show(i + 1), 1300);
    }
    show(0);
  } else {
    thread.append(...cards);
  }
}

function syncMotion() {
  document.body.classList.toggle("paused", paused);
  for (const button of all(".motion")) button.textContent = paused ? "Play" : "Pause";
  window.dispatchEvent(new Event("motionchange"));
}
for (const button of all(".motion")) {
  button.onclick = () => {
    paused = !paused;
    if (paused && tab === "group") displayChat();
    syncMotion();
  };
}
reduced.addEventListener("change", () => {
  paused = reduced.matches;
  if (paused && tab === "group") displayChat();
  syncMotion();
});
byId("replay").onclick = () => displayChat("group", true);
for (const button of all("[data-tab]")) button.onclick = () => displayChat(button.dataset.tab);

function navigate(destination, focus = true) {
  view = Object.hasOwn(names, destination) ? destination : "fleet";
  for (const page of all(".page")) page.hidden = page.id !== view;
  for (const link of all("[data-view]")) {
    if (link.dataset.view === view) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  document.title = `${names[view]} · The Felt Factory`;
  if (view === "control") displayChat();
  else clearTimeout(replayTimer);
  if (focus && location.hash !== "#" + view) history.replaceState(null, "", "#" + view);
  syncMotion();
  if (!focus) return;
  window.scrollTo(0, 0);
  if (view === "galaxy" && origin?.isConnected) {
    origin.focus();
    origin.scrollIntoView({block:"nearest"});
  } else if (view === "control" && selected) {
    thread.focus({preventScroll:true});
    if (matchMedia("(max-width: 960px)").matches) byId("control").querySelector(".chat").scrollIntoView({block:"nearest"});
  } else {
    byId(view).querySelector("h1").focus({preventScroll:true});
  }
}
for (const link of all("[data-view]")) {
  link.onclick = event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    navigate(link.dataset.view);
  };
}
window.addEventListener("hashchange", () => navigate(location.hash.slice(1)));
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && view === "control" && origin) {
    event.preventDefault();
    navigate("galaxy");
  }
});

function drawGalaxy() {
  starField.replaceChildren();
  const data = snapshot?.list.exposures || [];
  const scope = filter.value || "All ecosystems";
  byId("legend").textContent = !snapshot ? "Open Fleet with your ops token to map exposures."
    : !data.length ? `${scope} · No matching open exposures.`
    : `${scope} · ${data.length} shown. Choose a star for a simulated discussion. Coral marks exploited or overdue exposures.`;
  origin = null;
  for (const item of data) {
    const state = stateOf(item);
    const button = node("button", undefined, "star " + state);
    button.dataset.exposure = itemId(item);
    button.setAttribute("aria-label", `Discuss ${itemId(item)}, ${item.ecosystem} ${item.package}, ${state}`);
    const star = node("img");
    star.alt = "";
    star.src = "/dashboard/assets/art/felt-star-hd.png";
    button.append(star, node("strong", item.advisory_id), node("span", item.deployment_id), node("small", state));
    button.onclick = () => {
      origin?.removeAttribute("aria-current");
      selected = item;
      origin = button;
      button.setAttribute("aria-current", "true");
      navigate("control");
    };
    if (selected === item) {
      origin = button;
      button.setAttribute("aria-current", "true");
    }
    starField.append(button);
  }
}

function render() {
  const visible = Boolean(snapshot);
  byId("fleet").classList.toggle("loaded", visible);
  byId("records").hidden = byId("refresh").hidden = !visible;
  for (const dd of all("#metrics dd")) {
    const field = dd.dataset.testid.slice(8).replaceAll("-", "_");
    dd.textContent = visible ? snapshot.summary[field] : "";
  }
  const rows = byId("rows");
  rows.replaceChildren();
  const items = snapshot?.list.exposures || [];
  byId("scope").textContent = !visible ? "" : snapshot.list.has_more ? "Showing the first 50" : `${items.length} shown`;
  byId("noRows").hidden = !visible || items.length > 0;
  for (const item of items) {
    const row = node("tr");
    const key = "exposure-" + itemId(item);
    row.dataset.testid = key;
    const state = stateOf(item);
    for (const [label, suffix, value] of [
      ["Deployment", "", item.deployment_id], ["Advisory", "", item.advisory_id],
      ["Package", "package", `${item.ecosystem} ${item.package}`], ["Version", "version", item.version],
      ["Fix by day", "due", item.fix_by], ["State", "state", state]
    ]) {
      const cell = node("td");
      cell.dataset.label = label;
      if (suffix === "state") {
        const badge = node("span", state, "status " + state);
        badge.dataset.testid = `${key}-state`;
        const acceptance = acceptanceNote(item);
        if (acceptance) {
          const details = node("div");
          details.append(badge, node("div", acceptance, "acceptance"));
          cell.append(details);
        } else {
          cell.append(badge);
        }
      } else {
        if (suffix) cell.dataset.testid = `${key}-${suffix}`;
        cell.textContent = value;
      }
      row.append(cell);
    }
    rows.append(row);
  }
  drawGalaxy();
  displayChat();
}

function clearFleet() {
  pending?.abort();
  pending = snapshot = selected = null;
  byId("progress").textContent = "";
  failure.hidden = true;
  failure.textContent = "";
  render();
}

async function readFleet(event) {
  event.preventDefault();
  pending?.abort();
  const request = pending = new AbortController();
  const auth = token.value;
  const ecosystem = filter.value;
  failure.hidden = true;
  byId("progress").textContent = "Reading fleet…";
  async function read(path) {
    const response = await fetch(path, {
      headers:{Authorization:"Bearer " + auth}, signal:request.signal,
      cache:"no-store", mode:"same-origin", redirect:"error"
    });
    if (!response.ok) throw new Error(String(response.status));
    // Preserve long day values as decimal text before JSON.parse can round them.
    const json = await response.text();
    return JSON.parse(json.replace(/("(?:day|fix_by|opened_day|accepted_until)"\s*:\s*)(\d{16,})/g, '$1"$2"'));
  }
  try {
    if (!auth || /[\r\n]/.test(auth)) throw new Error("401");
    const summary = await read("/summary");
    if (pending !== request) return;
    const list = await read("/exposures?limit=50" + (ecosystem ? "&ecosystem=" + encodeURIComponent(ecosystem) : ""));
    if (pending !== request || auth !== token.value) return;
    pending = null;
    snapshot = {summary, list};
    selected = list.exposures.find(item => selected && itemId(item) === itemId(selected)) || null;
    byId("progress").textContent = "";
    render();
  } catch (error) {
    if (pending !== request) return;
    clearFleet();
    failure.textContent = ["401", "403"].includes(error.message)
      ? "Access denied. Enter a valid ops token."
      : "Could not read the fleet. Check your token and try again.";
    failure.hidden = false;
  }
}

token.addEventListener("input", clearFleet);
byId("access").onsubmit = readFleet;
byId("refresh").onclick = readFleet;
filter.onchange = readFleet;
window.addEventListener("pagehide", () => { token.value = ""; clearFleet(); });
render();
navigate(location.hash.slice(1), false);
})();
