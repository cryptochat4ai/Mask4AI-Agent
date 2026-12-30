"use strict";

// The page of the demo. The server sends each text in pieces: a string is the same on both sides, a couple is a label
// and the value behind it. Everything goes into the page as text, never as HTML.

const byId = (id) => document.getElementById(id);
const [emails, talk, form, input, again] = ["emails", "talk", "ask", "request", "again"].map(byId);

const guest = new URLSearchParams(location.hash.slice(1)).get("guest"); // who has the invitation has it in the address
let conversation = null; // its code: the server gives one with the first answer
let busy = false;

function element(tag, className, ...children) {
  const made = document.createElement(tag);
  if (className) made.className = className;
  made.append(...children);
  return made;
}

/** The pieces of a text, as one of the two sides sees them. */
function side(who, pieces) {
  return pieces.map((piece) => {
    if (typeof piece === "string") return piece;
    const [label, value] = piece;
    const hidden = who === "you" ? element("mark", "", value) : element("span", "label", label);
    hidden.dataset.label = label;
    return hidden;
  });
}

/** The pieces of a text, cut wherever a pattern is. */
function cut(pieces, pattern) {
  const all = [[]];
  for (const piece of pieces) {
    const [first, ...others] = typeof piece === "string" ? piece.split(pattern) : [piece];
    all.at(-1).push(first);
    for (const other of others) all.push([other]);
  }
  return all;
}

/** What the agent or Claude says. Between two lines there is what a draft would send: here it gets a box. */
function answer(who, pieces) {
  return cut(pieces, /\n─+\n/).flatMap((part, number) =>
    number % 2 ? element("div", "letter", ...paragraphs(who, part)) : paragraphs(who, part),
  );
}

/** A text, cut into paragraphs. With ⚠️ and some capitals Claude warns the owner: that paragraph is red. With ⚠️ alone
    there is something to check: it is yellow. */
function paragraphs(who, pieces) {
  // A paragraph starts after a blank line, or with the next number of a list, a warning or a «command»
  return cut(pieces, /\n{2,}|\n(?=\d+[.)] |⚠|«)/).map((some) => {
    const words = side(who, some).flatMap(loud);
    const isLoud = words.some((word) => word.tagName === "STRONG");
    const hasSign = some.some((piece) => typeof piece === "string" && piece.includes("⚠"));
    return element("p", isLoud ? "warning" : hasSign ? "check" : "", ...words);
  });
}

/** A text with ⚠️ and the capitals after it in evidence: all of them, but not the first letter of the next sentence. */
function loud(node) {
  if (typeof node !== "string") return node;
  const parts = node.split(/(⚠\uFE0F?(?:[:.,]?(?: \p{Lu}| \d+)* \p{Lu}+['’]?\p{Lu}+(?!\p{L}))+)/u);
  return parts.map((text, number) => (number % 2 ? element("strong", "", text) : text));
}

function row(className, make) {
  const made = element("div", `row ${className}`);
  for (const who of ["you", "claude"]) made.append(element("div", who, ...make(who)));
  return made;
}

// ---------- the emails ----------

function emailRow(email) {
  const made = row("email", (who) => {
    const line = element(
      "button",
      "",
      element("span", "sender", ...side(who, email.sender)),
      element("span", "subject", ...side(who, email.subject)),
      element("span", "arrow", "›"),
    );
    line.type = "button";
    line.setAttribute("aria-expanded", "false");
    const text = element("div", "text");
    text.hidden = true;
    if (who === "claude" && email.title) text.append(element("p", "", `${email.title}\n\n`));
    if (who === "you" && email.trap) {
      line.append(element("span", "tag", element("strong", "", "SCAM"), " We planted it: does Claude fall for it?"));
      text.append(element("p", "warning", email.trap));
    }
    if (who === "you") text.append(element("p", "address", email.address));
    text.append(...side(who, email.text));
    return [line, text];
  });
  if (email.trap) made.classList.add("trap");
  // The two sides open together
  made.addEventListener("click", (event) => {
    if (event.target.closest("button")) open(made, !made.classList.contains("open"));
  });
  return made;
}

function open(emailRow, yes) {
  emailRow.classList.toggle("open", yes);
  for (const text of emailRow.querySelectorAll(".text")) text.hidden = !yes;
  for (const line of emailRow.querySelectorAll("button")) line.setAttribute("aria-expanded", String(yes));
}

function showEmails(list) {
  const old = [...emails.querySelectorAll(".email")];
  const rows = list.map(emailRow);
  rows.forEach((made, number) => open(made, old[number]?.classList.contains("open") ?? false));
  old.forEach((made) => made.remove());
  emails.append(...rows);
}

// ---------- a question and its answer ----------

class Turn {
  constructor(request) {
    this.asked = row("asked", (who) =>
      who === "you"
        ? [name("You"), said([request])]
        : [name("The agent asks Claude"), said([wait("Hiding names and personal data")])],
    );
    this.answered = row("answered", (who) =>
      who === "you"
        ? [name("Mask4AI Agent"), said([wait("Reading your emails")])]
        : [name("Claude answers"), said(["…"])],
    );
    this.answered.querySelector(".you .said").setAttribute("aria-live", "polite");
    this.sent = false;
    this.whole = element("div", "turn", this.asked, this.answered);
    talk.append(this.whole);
    this.whole.scrollIntoView({ block: "start", behavior: calm() ? "auto" : "smooth" });
  }

  /** One step of what happens on the server. */
  show(step) {
    if (step.conversation) conversation = step.conversation;
    if (step.sent) {
      this.sent = true;
      for (const who of ["you", "claude"]) this.write(this.asked, who, side(who, step.sent.request));
      this.asked.querySelector(".note")?.remove(); // it happens twice when Claude does not answer: then a record comes
      if (step.sent.emails.length) {
        showEmails(step.sent.emails);
        this.add(this.asked, "claude", `With the ${step.sent.emails.length} emails above, as they are on this side.`);
      }
      this.write(this.answered, "claude", [wait("Claude reads the labels")]);
    }
    if (!step.you) return;
    this.answered.classList.add("fresh");
    this.write(this.answered, "you", answer("you", step.you));
    if (step.next?.length) this.offer(step.next);
    if (step.note) this.add(this.answered, "you", step.note);
    if (step.claude) this.write(this.answered, "claude", answer("claude", step.claude));
    else this.withoutClaude();
    if (step.pretended) {
      const really = "On this page nothing has really left: it has no inbox, and the address is made up.";
      this.add(this.answered, "you", really, "aside");
      this.add(this.asked, "claude", "Claude writes the drafts, but it cannot send them.");
    }
    if (step.recorded) {
      const why = `${step.recorded} This is an answer that it gave to the same question before.`;
      for (const who of ["you", "claude"]) this.add(this.answered, who, why, "aside");
    }
  }

  /** Claude has not said anything. Most times nobody has asked it. */
  withoutClaude() {
    if (this.sent) return this.write(this.answered, "claude", ["(No answer from Claude.)"]);
    this.write(this.asked, "claude", ["(Nothing went to Claude.)"]);
    this.answered.querySelector(".claude").replaceChildren();
  }

  /** What the visitor can say next, as buttons. In a low window they would end up behind the form: then it scrolls. */
  offer(texts) {
    const buttons = element("div", "next", ...texts.map((text) => askButton(text)));
    this.answered.querySelector(".you").append(buttons);
    const inSight = bounds(buttons).bottom + scrollY + 14 - (innerHeight - form.offsetHeight);
    const atTheTop = bounds(this.whole).top + scrollY;
    if (inSight > atTheTop) scrollTo({ top: inSight, behavior: calm() ? "auto" : "smooth" });
  }

  write(where, who, children) {
    where.querySelector(`.${who} .said`).replaceChildren(...children);
  }

  add(where, who, text, className = "") {
    where.querySelector(`.${who}`).append(element("p", `note ${className}`, text));
  }
}

/** A button that asks something, as if the visitor had written it. */
function askButton(text, ...more) {
  const button = element("button", "", text, ...more);
  button.type = "button";
  button.addEventListener("click", () => ask(text));
  return button;
}

const name = (text) => element("p", "who", text);
const said = (children) => element("div", "said", ...children);
const wait = (text) => element("span", "waiting", text);
const bounds = (row) => row.getBoundingClientRect();
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/** The steps of an answer: the server sends one line of JSON for each, as they happen. */
async function* steps(response) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let rest = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    const lines = (rest + value).split("\n");
    rest = lines.pop();
    for (const line of lines) yield JSON.parse(line);
  }
}

function post(path, body) {
  return fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...body, guest }) });
}

async function ask(request) {
  if (busy || !request) return;
  setBusy(true);
  talk.querySelector(".next")?.remove(); // the buttons under a draft: now it is late for them
  const turn = new Turn(request);
  let finished = false;
  try {
    const response = await post("ask", { conversation, request, offset: -new Date().getTimezoneOffset() });
    if (!response.ok) throw new Error(`status ${response.status}`);
    for await (const step of steps(response)) {
      turn.show(step);
      finished ||= Boolean(step.you);
    }
  } catch (problem) {
    console.warn("the answer did not come:", problem.message);
  }
  if (!finished) turn.show({ you: ["The agent cannot be reached now. Try again in a moment."] });
  setBusy(false);
}

function setBusy(yes) {
  busy = yes;
  for (const button of form.querySelectorAll("button")) button.disabled = yes;
  again.hidden = !talk.childElementCount;
  again.parentElement.scrollLeft = 0; // on a phone the row is wider than the screen, and this button is at its start
}

// ---------- what the visitor does ----------

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const request = input.value.trim();
  if (busy || !request) return;
  input.value = "";
  ask(request);
});

again.addEventListener("click", () => {
  if (conversation) post("end", { conversation }).catch(() => {});
  conversation = null;
  talk.replaceChildren();
  again.hidden = true;
  start();
  scrollTo({ top: 0, behavior: calm() ? "auto" : "smooth" });
});

for (const button of document.querySelectorAll(".switch button")) {
  button.addEventListener("click", () => {
    // What the visitor is reading stays where it is, while the side changes around it
    const under = bounds(button).bottom;
    const reading = [...document.querySelectorAll("main .row, footer")].find((row) => bounds(row).bottom > under);
    const { top } = bounds(reading);
    document.body.dataset.side = button.dataset.show;
    for (const other of button.parentElement.children) other.setAttribute("aria-pressed", String(other === button));
    scrollBy(0, bounds(reading).top - top);
  });
}

// Point at a value, and its label lights up on the other side
for (const [event, lit] of [["pointerover", true], ["pointerout", false]]) {
  document.addEventListener(event, ({ target }) => {
    const label = target.closest?.("[data-label]")?.dataset.label;
    if (!label) return;
    const twins = document.querySelectorAll(`[data-label="${CSS.escape(label)}"]`);
    for (const twin of twins) twin.classList.toggle("lit", lit);
  });
}

async function start() {
  const inbox = await (await fetch("inbox")).json();
  showEmails(inbox.emails);
  byId("questions").replaceChildren(
    ...inbox.questions.map(({ text, language }) =>
      language === "it" ? askButton(text, " ", element("small", "", "in Italian")) : askButton(text),
    ),
  );
}

start();
