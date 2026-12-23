// An ad-hoc signature over the whole app, for macOS test builds (ADR 0023, D2: no Developer ID
// while AIOS is developed). Run by electron-builder after packing, before the disk image is made.
//
// electron-builder 25 does not sign without an identity. That left Electron's own signature on a
// bundle it had changed (name, Info.plist, our resources), which macOS reports as "damaged" once
// the app is downloaded. An ad-hoc signature ("-") needs no certificate and is valid, so macOS
// asks instead ("Apple could not verify…", with Open Anyway in System Settings).
import { execFileSync } from "node:child_process";
import path from "node:path";

export default async function adhocSign(context, run = execFileSync) {
  if (context.electronPlatformName !== "darwin") return;
  const app = path.join(context.appOutDir, `${context.packager.appInfo.productFilename}.app`);
  run("codesign", ["--force", "--deep", "--sign", "-", app], { stdio: "inherit" });
  run("codesign", ["--verify", "--deep", "--strict", "--verbose=2", app], { stdio: "inherit" });
}
