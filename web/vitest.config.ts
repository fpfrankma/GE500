import { defineConfig } from "vitest/config";
import { resolve } from "node:path";
import { config } from "dotenv";

// The DB-backed tests read published tables, so load the same env the app uses
// (they skip themselves when GE500_DATABASE_URL is not set).
config({ path: resolve(__dirname, ".env.local") });

export default defineConfig({
  test: {
    environment: "node",
    include: ["src/**/*.test.ts"],
    testTimeout: 20_000,
  },
  resolve: {
    alias: { "@": resolve(__dirname, "src") },
  },
});
