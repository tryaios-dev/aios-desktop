// How the desktop app is packaged, for one build target (ADR 0023).
//
// The target is AIOS_TARGET (set by build/package.py), or this machine's. This file holds what
// every target ships; build/platforms/<os>/electron-builder.mjs adds the OS's own resources,
// installer and signing. Engine folders follow the target's variants in build/targets.json.
// Paths are relative to apps/desktop.
import { selectedTarget } from "../../build/targets.mjs";

const target = selectedTarget();

let platformPart;
try {
  ({ default: platformPart } = await import(`../../build/platforms/${target.platform}/electron-builder.mjs`));
} catch (err) {
  throw new Error(`no packaging configuration for ${target.id} (build/platforms/${target.platform}/)`, {
    cause: err,
  });
}
const part = platformPart({ target });

const engines = ["llama", "whisper"].flatMap((engine) =>
  // llama-server (D-03) and whisper-server (speech to text, ADR 0016), built from the sources
  // pinned in build/engines/<engine>/manifest.json by build/engines/build.py.
  target.engines.variants.map((variant) => ({
    from: `../../build/out/${engine}/${variant}`,
    to: `${engine}/${variant}`,
  })),
);

export default {
  appId: "com.tryaios.aios",
  productName: "AIOS",
  directories: { output: "release" },
  files: ["dist/**", "package.json"],
  extraResources: [
    { from: "../ui/dist", to: "ui" },
    { from: "../../build/out/backend", to: "backend" },
    // the only program that opens evidence.db (F-01); started by the backend
    { from: "../../build/out/evidence-writer", to: "evidence-writer" },
    // the independent evidence verifier (F-03/F-04), run with the app's own Node.js runtime
    { from: "../verifier-cli/dist", to: "verifier/dist" },
    { from: "../verifier-cli/package.json", to: "verifier/package.json" },
    ...(part.extraResources ?? []),
    ...engines,
    // licence texts for bundled binaries and models (licenses/README.md)
    { from: "../../licenses", to: "licenses" },
    // AIOS's own licence and notice (Apache-2.0)
    { from: "../../LICENSE", to: "LICENSE.txt" },
    { from: "../../NOTICE", to: "NOTICE.txt" },
    // Lets the app start before its OS ships, as a marked test build (build/targets.json).
    ...(!target.test_build ? [] : [{ from: "../../build/platforms/test-build.txt", to: "test-build.txt" }]),
  ],
  ...Object.fromEntries(Object.entries(part).filter(([key]) => key !== "extraResources")),
  publish: {
    provider: "generic",
    url: "https://updates.example.eu/aios", // B-06: real update-feed host from A-05
  },
};
