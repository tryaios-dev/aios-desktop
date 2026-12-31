import { existsSync } from "node:fs";
import path from "node:path";

/** Packaged into a test build of a target that does not ship yet (build/platforms/test-build.txt). */
export const TEST_BUILD_MARKER = "test-build.txt";

/** The installed app is marked as a test build of a port (ADR 0024): it may start on an OS that
 * does not ship yet, where the platform allows it (`allowsTestBuilds`), and says so. A build for a
 * shipped OS never has the marker. */
export function isTestBuild(resourcesPath: string = process.resourcesPath): boolean {
  return existsSync(path.join(resourcesPath, TEST_BUILD_MARKER));
}

export const TEST_BUILD_NOTICE = {
  message: "This is a test build of AIOS",
  detail:
    "AIOS does not ship for this operating system yet. This build is for testing the port only: do not use it with real data.",
};
