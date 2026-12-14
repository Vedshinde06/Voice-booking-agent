import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { TAGLINE } from "../src/brand.js";
import {
  CALL_TIMER,
  CTA_NOTE,
  DEMO_HINT,
  EXAMPLE_CALL,
  FINAL_STATUS,
  HERO_BADGE,
  HERO_SECOND_LINE,
  HERO_SUPPORT,
  PRIMARY_CTA,
  REPO_URL,
  ARCHITECTURE,
  ARCHITECTURE_DESCRIPTION,
  CALL_FLOW,
  DECISIONS,
  GUARDRAILS,
  callTimeline,
  lineState,
} from "../src/landing/landingContent.js";
import { BOOK_HREF, PROVIDER_HREF } from "../src/routes.js";

const here = dirname(fileURLToPath(import.meta.url));

// Loaded by a path held in a variable: Vitest compiles the TSX, while tsc for
// this Node-only test project (no JSX) does not follow the import.
const landingModule = "../src/landing/LandingPage.tsx";
const { LandingPage } = (await import(/* @vite-ignore */ landingModule)) as {
  LandingPage: () => ReactElement;
};
const html = renderToStaticMarkup(createElement(LandingPage));

/**
 * Accessible text: aria-hidden spans dropped, tags removed and the few
 * entities React emits decoded.
 */
function text(fragment: string): string {
  return fragment
    .replace(/<span aria-hidden="true"[^>]*>[\s\S]*?<\/span>/g, "")
    .replace(/<[^>]+>/g, "")
    .replace(/&#x27;/g, "'")
    .replace(/&quot;/g, '"')
    .replace(/&amp;/g, "&")
    .replace(/\s+/g, " ")
    .trim();
}

/** The <section> labelled by the heading with this id. */
function sectionById(headingId: string): string {
  const match = html.match(
    new RegExp(`<section[^>]*aria-labelledby="${headingId}"[^>]*>[\\s\\S]*?</section>`),
  );
  if (!match) throw new Error(`no section labelled by #${headingId}`);
  return match[0];
}

function section(tag: string): string {
  const match = html.match(new RegExp(`<${tag}[\\s>][\\s\\S]*?</${tag}>`));
  if (!match) throw new Error(`no <${tag}> in landing markup`);
  return match[0];
}

interface Link {
  href: string;
  attrs: string;
  classes: string[];
  label: string;
}

function links(fragment: string): Link[] {
  return [...fragment.matchAll(/<a([^>]*)>([\s\S]*?)<\/a>/g)].map(([, attrs, inner]) => ({
    href: attrs.match(/href="([^"]*)"/)?.[1] ?? "",
    attrs,
    classes: (attrs.match(/class="([^"]*)"/)?.[1] ?? "").split(/\s+/),
    label: text(inner),
  }));
}

const byLabel = (list: Link[], label: string) => {
  const found = list.filter((l) => l.label.startsWith(label));
  expect(found, `link "${label}"`).toHaveLength(1);
  return found[0];
};

describe("landing top bar", () => {
  const navLinks = links(section("nav"));

  it("has the demo button and the provider portal link, nothing else", () => {
    expect(navLinks.map((l) => l.label)).toEqual(["Provider portal", "Try the demo"]);
    expect(byLabel(navLinks, "Try the demo").href).toBe(BOOK_HREF);
    expect(byLabel(navLinks, "Provider portal").href).toBe(PROVIDER_HREF);
  });

  it("shows only the demo button on a phone", () => {
    const demo = byLabel(navLinks, "Try the demo");
    const portal = byLabel(navLinks, "Provider portal");
    expect(demo.classes).not.toContain("hidden");
    expect(portal.classes).toContain("hidden");
    expect(portal.classes).toContain("sm:inline-flex");
  });

  it("styles the demo button and the portal link differently on hover", () => {
    const demo = byLabel(navLinks, "Try the demo");
    const portal = byLabel(navLinks, "Provider portal");
    expect(demo.classes).toContain("bg-accent");
    expect(demo.classes).toContain("hover:bg-accent-hover");
    expect(portal.classes.some((c) => c.startsWith("bg-"))).toBe(false);
    expect(portal.classes).toContain("hover:underline");
  });
});

describe("landing footer", () => {
  const footerLinks = links(section("footer"));

  it("carries the provider portal link, visible at every width", () => {
    const portal = byLabel(footerLinks, "Provider portal");
    expect(portal.href).toBe(PROVIDER_HREF);
    expect(portal.classes).not.toContain("hidden");
  });

  it("marks external links as opening in a new tab", () => {
    for (const link of footerLinks.filter((l) => l.href.startsWith("http"))) {
      expect(link.attrs).toContain('target="_blank"');
      expect(link.attrs).toContain('rel="noopener noreferrer"');
      expect(link.label).toContain("(opens in new tab)");
    }
  });
});

describe("landing tap targets", () => {
  it("every link is at least 44px tall (min-h-11 or h-12)", () => {
    const all = links(html);
    expect(all.length).toBeGreaterThan(0);
    for (const link of all) {
      const tall = link.classes.includes("min-h-11") || link.classes.includes("h-12");
      expect(tall, `"${link.label}" tap target`).toBe(true);
    }
  });
});

describe("landing hero", () => {
  const hero = section("main");
  const heroLinks = links(hero);
  const heroText = text(hero);

  it("makes the tagline the one h1, with a Voice-first badge above it", () => {
    expect(html.match(/<h1[\s>]/g)).toHaveLength(1);
    expect(text(section("h1"))).toBe(TAGLINE);
    expect(HERO_BADGE).toBe("Voice-first");
    expect(heroText.indexOf(HERO_BADGE)).toBeGreaterThanOrEqual(0);
    expect(heroText.indexOf(HERO_BADGE)).toBeLessThan(heroText.indexOf(TAGLINE));
  });

  it("leads the supporting copy with voice", () => {
    expect(heroText).toContain(
      "OnCall answers the call, books the visit and holds it until the doctor approves.",
    );
    expect(heroText).toContain("Talk to it in your browser, or use text chat.");
    expect(heroText).toContain(DEMO_HINT);
  });

  it("keeps the phone order: badge, headline, copy, hint, buttons, note, then the card", () => {
    const order = [
      HERO_BADGE,
      TAGLINE,
      HERO_SUPPORT,
      HERO_SECOND_LINE,
      DEMO_HINT,
      PRIMARY_CTA,
      "View the code",
      CTA_NOTE,
      "Example call",
    ].map((needle) => heroText.indexOf(needle));
    expect(order.every((i) => i >= 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
  });

  it("top-aligns the text column with the card on desktop", () => {
    const heroSection = hero.match(/<section class="([^"]*)"/)?.[1] ?? "";
    expect(heroSection).toContain("lg:items-start");
    expect(heroSection).not.toContain("lg:items-center");
  });

  it("primary button starts a demo call on the booking page, with a phone icon", () => {
    const call = byLabel(heroLinks, PRIMARY_CTA);
    expect(call.label).toBe("Start a demo call");
    expect(call.href).toBe(BOOK_HREF);
    expect(call.attrs).not.toContain("target=");
    const inner = hero.match(/<a[^>]*href="#\/book"[^>]*>([\s\S]*?)<\/a>/)?.[1] ?? "";
    expect(inner).toMatch(/<svg[^>]*aria-hidden="true"/);
  });

  it("notes the microphone under the buttons and ties it to the call button", () => {
    expect(CTA_NOTE).toBe("Uses your microphone. No signup.");
    expect(hero).toContain(`<p id="demo-call-note" class="mt-3 text-sm text-ink-soft">${CTA_NOTE}</p>`);
    expect(byLabel(heroLinks, PRIMARY_CTA).attrs).toContain('aria-describedby="demo-call-note"');
  });

  it("secondary button opens the repo in a new tab with a hidden note", () => {
    const code = byLabel(heroLinks, "View the code");
    expect(code.href).toBe(REPO_URL);
    expect(code.attrs).toContain('target="_blank"');
    expect(code.attrs).toContain('rel="noopener noreferrer"');
    expect(code.label).toBe("View the code (opens in new tab)");
    expect(hero).toContain('<span class="sr-only"> (opens in new tab)</span>');
  });

  it("secondary hover is a darker soft green, never the primary fill", () => {
    const code = byLabel(heroLinks, "View the code");
    expect(code.classes).toContain("bg-accent-soft");
    expect(code.classes).toContain("hover:bg-accent-soft-hover");
    expect(code.classes).not.toContain("hover:bg-accent");
    expect(code.classes).toContain("text-accent-hover");
  });

  it("uses one corner radius for the buttons and cards", () => {
    for (const link of [...heroLinks, ...links(section("nav"))]) {
      expect(link.classes).toContain("rounded-xl");
    }
    expect(hero).toMatch(/<figure class="[^"]*\brounded-xl\b/);
    const cards = [
      ...sectionById("call-flow-heading").matchAll(/<li[^>]*class="([^"]*)"/g),
      ...sectionById("safety-heading").matchAll(/<li[^>]*class="([^"]*)"/g),
    ].map((m) => m[1]);
    expect(cards).toHaveLength(CALL_FLOW.length + GUARDRAILS.length);
    for (const c of cards) expect(c).toContain("rounded-xl");
    expect(html).not.toMatch(/rounded-(2xl|lg|md|\[)/);
  });
});

describe("example call card", () => {
  const hero = section("main");
  const card = hero.match(/<figure[\s\S]*?<\/figure>/)?.[0] ?? "";
  const captions = [...card.matchAll(/<li[\s\S]*?<\/li>/g)].map((m) => m[0]);

  it("uses exactly the scripted lines, alternating Agent and Caller", () => {
    expect(EXAMPLE_CALL.map((l) => `${l.speaker}: ${l.text}`)).toEqual([
      "Agent: Hi! I can help you book an appointment. May I have your name and phone number?",
      "Caller: Sam, 98765 43210.",
      "Agent: Which doctor would you like to see: Physiotherapy, Dentist or Skin Specialist?",
      "Caller: Physiotherapy, tomorrow morning.",
      "Agent: The open times are 10:30 AM, 11:00 AM or 12:30 PM. Which one works for you?",
      "Caller: 10:30.",
      "Agent: You're booked with Dr. Priya Shah for tomorrow at 10:30 AM.",
    ]);
    EXAMPLE_CALL.forEach((line, i) => {
      expect(line.speaker).toBe(i % 2 === 0 ? "Agent" : "Caller");
    });
  });

  it("has a call header: Example call, a phone icon and a static 0:42 timer", () => {
    const header = card.match(/<figcaption[\s\S]*?<\/figcaption>/)?.[0] ?? "";
    expect(text(header)).toContain("Example call");
    expect(CALL_TIMER).toBe("0:42");
    expect(text(header)).toMatch(/0:42$/);
    expect(header).toMatch(/<svg[^>]*aria-hidden="true"/);
  });

  it("has 24 waveform bars, hidden from assistive tech", () => {
    const wave = card.match(/<div class="call-wave[^"]*"[^>]*>/)?.[0] ?? "";
    expect(wave).toContain('aria-hidden="true"');
    expect(card.match(/class="animate-wave /g)).toHaveLength(24);
  });

  it("status chip is plain text, not a live region", () => {
    expect(card).not.toContain("aria-live");
    expect(card).not.toContain('role="status"');
    expect(card).not.toContain('role="log"');
    expect(text(card)).toContain(FINAL_STATUS);
  });

  it("renders every line as a caption, in order", () => {
    expect(captions.map((c) => text(c))).toEqual(EXAMPLE_CALL.map((l) => `${l.speaker}${l.text}`));
  });

  it("captions are not chat bubbles: no backgrounds, no left/right alignment", () => {
    for (const caption of captions) {
      expect(caption).not.toMatch(/\bbg-/);
      expect(caption).not.toMatch(/\b(self-end|self-start|items-end|justify-end|text-right|ml-auto|max-w-\[)/);
    }
  });

  it("small uppercase speaker labels, caption text at 15px, long lines wrap", () => {
    for (const caption of captions) {
      const label = caption.match(/<span class="([^"]*)">(Agent|Caller)<\/span>/);
      expect(label, "speaker label").not.toBeNull();
      expect(label![1]).toContain("uppercase");
      expect(label![1]).toContain("text-xs");
      expect(caption).toMatch(/<p class="[^"]*\btext-\[15px\][^"]*\bbreak-words\b/);
    }
  });

  it("with no animation every line shows at full strength", () => {
    expect(captions.every((c) => c.includes('data-state="shown"'))).toBe(true);
    expect(card).not.toContain("opacity-0");
  });

  it("has no pending-approval tag and no appointment slip", () => {
    expect(text(card)).not.toMatch(/pending|approval/i);
    expect(html).not.toContain('aria-label="Appointment confirmation"');
  });
});

describe("example call timeline", () => {
  const steps = callTimeline();

  it("cycles Speaking, Listening and Thinking in step with the speakers", () => {
    expect(steps.map((s) => `${s.line}:${s.status}`)).toEqual([
      "0:Speaking",
      "1:Listening",
      "1:Thinking",
      "2:Speaking",
      "3:Listening",
      "3:Thinking",
      "4:Speaking",
      "5:Listening",
      "5:Thinking",
      "6:Speaking",
    ]);
    for (const s of steps) expect(s.ms).toBeGreaterThan(0);
  });

  it("shows the spoken line in full, mutes earlier ones and hides later ones", () => {
    expect([0, 1, 2, 3, 4].map((i) => lineState(i, { line: 2 }))).toEqual([
      "past",
      "past",
      "current",
      "future",
      "future",
    ]);
    expect(lineState(3, null)).toBe("shown");
  });

  it("static bars and no cycling when the user prefers reduced motion", () => {
    const css = readFileSync(resolve(here, "../src/index.css"), "utf8");
    const reduced = css.match(/@media \(prefers-reduced-motion: reduce\) \{[\s\S]*?\n\}/)?.[0] ?? "";
    expect(reduced).toContain(".animate-wave");
    expect(reduced).toContain("animation: none !important");
    const card = readFileSync(resolve(here, "../src/landing/ExampleCall.tsx"), "utf8");
    expect(card).toContain('matchMedia("(prefers-reduced-motion: reduce)")');
    expect(card).toContain("if (!animate || stepIndex >= STEPS.length) return;");
  });
});

describe("How a call goes", () => {
  const flow = sectionById("call-flow-heading");
  const steps = [...flow.matchAll(/<li[\s\S]*?<\/li>/g)].map((m) => m[0]);

  it("has a serif h2 heading", () => {
    expect(flow).toMatch(/<h2 id="call-flow-heading" class="font-serif[^"]*">How a call goes<\/h2>/);
  });

  it("renders the five step labels and sentences, in order", () => {
    expect(CALL_FLOW.map((s) => s.label)).toEqual([
      "Greets and takes your details",
      "Picks a doctor",
      "Finds a time",
      "Confirms with you",
      "Doctor approves",
    ]);
    expect(steps).toHaveLength(5);
    steps.forEach((step, i) => {
      expect(text(step)).toBe(`${i + 1}${CALL_FLOW[i].label}${CALL_FLOW[i].text}`);
    });
    expect(text(steps[0])).toContain(
      "The assistant asks for your name and phone number and reads them back to confirm.",
    );
    expect(text(steps[4])).toContain(
      "The request lands in the provider portal. Nothing is final until the doctor approves.",
    );
  });

  it("emphasises step 5, doctor approval, and only that step", () => {
    const marked = steps.filter((s) => s.includes('data-emphasis="true"'));
    expect(marked).toHaveLength(1);
    expect(marked[0]).toBe(steps[4]);
    expect(steps[4]).toMatch(/class="[^"]*\bborder-accent\b[^"]*\bbg-accent-soft\b/);
    for (const step of steps.slice(0, 4)) expect(step).not.toContain("border-accent");
  });

  it("puts the number and label on one row, the sentence below, with compact padding", () => {
    for (const step of steps) {
      expect(step).toMatch(/<li[^>]*class="[^"]*\bp-4\b/);
      expect(step).toMatch(/<div class="flex [^"]*"><span[^>]*>\d<\/span><h3/);
      expect(step).toMatch(/<\/div><p class="mt-2 text-base/);
    }
  });

  it("replaces the old flat section", () => {
    expect(text(html)).not.toContain("How a booking flows");
  });
});

describe("Built to be safe", () => {
  const safety = sectionById("safety-heading");
  const cards = [...safety.matchAll(/<li[\s\S]*?<\/li>/g)].map((m) => m[0]);

  it("has a serif heading and the intro line", () => {
    expect(safety).toMatch(/<h2 id="safety-heading" class="font-serif[^"]*">Built to be safe<\/h2>/);
    expect(text(safety)).toContain(
      "A voice agent that books real appointments needs hard limits. These are enforced in code, not left to the model.",
    );
  });

  it("renders the four guardrail titles and texts, in order", () => {
    expect(GUARDRAILS.map((g) => g.title)).toEqual([
      "No booking without a clear yes",
      "No changes over the phone",
      "Numbers checked in code",
      "A doctor in the loop",
    ]);
    expect(cards.map((c) => text(c))).toEqual(GUARDRAILS.map((g) => `${g.title}${g.text}`));
  });

  it("gives each card a decorative inline SVG icon", () => {
    for (const card of cards) expect(card).toMatch(/<svg[^>]*aria-hidden="true"/);
  });

  it("sits on its own background, different from the hero and the steps section", () => {
    expect(safety).toMatch(/^<section class="[^"]*\bbg-band\b/);
    expect(sectionById("call-flow-heading")).toMatch(/^<section class="[^"]*\bbg-surface\b/);
  });
});

describe("section text size and contrast", () => {
  const below = sectionById("call-flow-heading") + sectionById("safety-heading");

  it("body text is at least 16px (no text-xs or text-sm sentences)", () => {
    const paragraphs = [...below.matchAll(/<p class="([^"]*)"/g)].map((m) => m[1]);
    expect(paragraphs.length).toBe(CALL_FLOW.length + GUARDRAILS.length + 1);
    for (const c of paragraphs) {
      expect(c).toContain("text-base");
      expect(c).not.toMatch(/\btext-(xs|sm)\b/);
    }
  });

  it("text colors are only the ones measured at 4.5:1 or more on these backgrounds", () => {
    const colors = new Set([...below.matchAll(/\btext-(ink-soft|ink|accent-hover|white|accent)\b/g)].map((m) => m[1]));
    expect([...colors].sort()).toEqual(["accent-hover", "ink", "ink-soft", "white"]);
  });
});

describe("Under the hood", () => {
  const hood = sectionById("hood-heading");

  it("has a serif heading and the intro line, on a background unlike the section above", () => {
    expect(hood).toMatch(/<h2 id="hood-heading" class="font-serif[^"]*">Under the hood<\/h2>/);
    expect(text(hood)).toContain(
      "Real components, deployed and tested. This is how a call flows through the system.",
    );
    expect(hood).toMatch(/^<section class="[^"]*\bbg-surface\b/);
    expect(sectionById("safety-heading")).toMatch(/^<section class="[^"]*\bbg-band\b/);
    const order = ["call-flow-heading", "safety-heading", "hood-heading"].map((id) => html.indexOf(`id="${id}"`));
    expect([...order].sort((x, y) => x - y)).toEqual(order);
  });

  it("hides the diagram from assistive tech and describes it in hidden text", () => {
    const diagram = hood.match(/<div class="[^"]*" aria-hidden="true">[\s\S]*?Provider portal[\s\S]*?<\/div><\/div><\/div>/)?.[0] ?? "";
    expect(diagram).not.toBe("");
    const titles = ARCHITECTURE.map((n) => n.title);
    expect(titles).toEqual(["Caller", "Voice worker", "Agent API", "Postgres", "Provider portal"]);
    const positions = titles.map((t) => diagram.indexOf(`>${t}<`));
    expect(positions.every((i) => i >= 0)).toBe(true);
    expect([...positions].sort((x, y) => x - y)).toEqual(positions);
    expect(diagram.match(/<svg/g)?.length).toBe(2 * (titles.length - 1));

    expect(hood).toContain(`<p class="sr-only" id="architecture-description">${ARCHITECTURE_DESCRIPTION}</p>`);
    for (const word of ["WebRTC", "voice worker", "FastAPI", "LangGraph", "five tools", "Postgres", "provider portal"]) {
      expect(ARCHITECTURE_DESCRIPTION).toContain(word);
    }
  });

  it("lists the stack as plain text chips, in order", () => {
    const stack = hood.match(/<ul class="[^"]*" aria-label="Stack">([\s\S]*?)<\/ul>/)?.[1] ?? "";
    const chips = [...stack.matchAll(/<li[^>]*>([\s\S]*?)<\/li>/g)].map((m) => m[1]);
    expect(chips).toEqual([
      "LiveKit",
      "FastAPI",
      "LangGraph",
      "Postgres (Neon)",
      "React + Vite",
      "Render",
      "Vercel",
    ]);
    expect(stack).not.toMatch(/<(svg|img)/);
  });

  it("renders the three engineering decisions, in order", () => {
    expect(DECISIONS.map((d) => d.title)).toEqual([
      "Fixed replies in code",
      "One turn at a time",
      "Never silent",
    ]);
    const cards = [...hood.matchAll(/<li class="rounded-xl[^"]*p-4">([\s\S]*?)<\/li>/g)].map((m) => text(m[1]));
    expect(cards).toEqual(DECISIONS.map((d) => `${d.title}${d.text}`));
  });

  it("has the proof line and no other figures", () => {
    expect(text(hood)).toContain(
      "800+ automated tests across the backend, the voice worker and the frontend.",
    );
    expect(text(hood).match(/\d+/g)).toEqual(["800"]);
  });

  it("body text is at least 16px and diagram labels at least 14px", () => {
    const paragraphs = [...hood.matchAll(/<p class="([^"]*)"/g)].map((m) => m[1]).filter((c) => c !== "sr-only");
    expect(paragraphs.length).toBeGreaterThan(0);
    for (const c of paragraphs) {
      expect(c).toMatch(/\btext-base\b/);
      expect(c).not.toMatch(/(^|\s)text-(xs|sm)\b/);
      expect(c).not.toMatch(/lg:text-xs/);
    }
    for (const chip of hood.matchAll(/<li class="([^"]*)">/g)) expect(chip[1]).not.toMatch(/(^|\s)text-(xs|sm)\b/);
  });
});

describe("landing footer content", () => {
  const footer = section("footer");
  const footerLinks = links(footer);

  it("credits the author and says the clinic is a demo", () => {
    expect(text(footer)).toContain("Built by Vedant Shinde, final-year AI and Data Science student.");
    expect(text(footer)).toContain("Demo clinic with sample doctors. No real patient data.");
    expect(text(footer)).not.toContain("Portfolio project by");
  });

  it("has exactly these links and hrefs, Provider portal first", () => {
    expect(footerLinks.map((l) => [l.label.replace(" (opens in new tab)", ""), l.href])).toEqual([
      ["Provider portal", PROVIDER_HREF],
      ["Source", REPO_URL],
      ["GitHub", "https://github.com/Vedshinde06"],
      ["LinkedIn", "https://www.linkedin.com/in/vedant-shinde-66531a346"],
      ["Email", "mailto:vedantshinde501@gmail.com"],
    ]);
    expect(REPO_URL).toBe("https://github.com/Vedshinde06/Voice-booking-agent");
  });

  it("external links open in a new tab and say so; internal and email links do not", () => {
    for (const link of footerLinks) {
      const external = link.href.startsWith("http");
      expect(link.attrs.includes('target="_blank"'), link.href).toBe(external);
      expect(link.label.endsWith("(opens in new tab)"), link.href).toBe(external);
      if (external) expect(link.attrs).toContain('rel="noopener noreferrer"');
    }
    expect(footerLinks.filter((l) => l.href.startsWith("http"))).toHaveLength(3);
  });
});

describe("booking page", () => {
  it("opens on the Voice tab", () => {
    const app = readFileSync(resolve(here, "../src/App.tsx"), "utf8");
    expect(app).toContain('useState<Tab>("voice")');
  });
});
