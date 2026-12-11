/**
 * Guard: the provider portal must never render a patient's full phone number.
 * Every reference to `patient.phone` in a component must be either a
 * truthiness check (`patient?.phone ? ...`) or wrapped in `maskPhone(...)`.
 */
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const PROVIDER_DIR = fileURLToPath(new URL("../src/provider", import.meta.url));

function tsxFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) return tsxFiles(full);
    return entry.name.endsWith(".tsx") ? [full] : [];
  });
}

const FILES = tsxFiles(PROVIDER_DIR);
const PHONE_REF = /patient(?:\?)?\.phone/g;

describe("provider portal phone masking", () => {
  it("finds the provider components to check", () => {
    expect(FILES.length).toBeGreaterThan(0);
  });

  it.each(FILES.map((file) => [file.slice(PROVIDER_DIR.length + 1), file]))(
    "%s never renders a full phone number",
    (_name, file) => {
      const source = readFileSync(file, "utf8");
      const unmasked: string[] = [];

      for (const match of source.matchAll(PHONE_REF)) {
        const start = match.index;
        const end = start + match[0].length;
        const before = source.slice(Math.max(0, start - "maskPhone(".length - 12), start);
        const after = source.slice(end);
        const isMasked = /maskPhone\(\s*appointment\.$/.test(before);
        const isCondition = /^\s*\?(?!\.)/.test(after);
        if (!isMasked && !isCondition) {
          unmasked.push(source.slice(start, end + 20).split("\n")[0]);
        }
      }

      expect(unmasked).toEqual([]);
      expect(source).not.toMatch(/tel:/);
    }
  );
});
