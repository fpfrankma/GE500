import { types } from "pg";
import { describe, expect, it } from "vitest";
import "../db";

describe("SQL dates", () => {
  it("stay the text the database sent, whatever this server's time zone is", () => {
    expect(types.getTypeParser(types.builtins.DATE)("2026-07-01")).toBe("2026-07-01");
  });
});
