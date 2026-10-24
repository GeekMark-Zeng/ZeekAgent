import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import {
  cpSync,
  existsSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  writeFileSync,
} from "node:fs";
import { join } from "node:path";

const sdkVersion = "1.0.3650.58";
const sdkHash =
  "911a472128c82ac8baa0c486c23342cc9dd6e7dc50d754e676726642ca065c60";
export async function prepareWebView2Host(source, destination, cache, python) {
  if (process.platform !== "win32" || process.arch !== "x64")
    throw new Error("The native WebView2 host requires Windows x64.");
  mkdirSync(cache, { recursive: true });
  const packagePath = join(cache, "webview2.nupkg");
  if (
    !existsSync(packagePath) ||
    createHash("sha256").update(readFileSync(packagePath)).digest("hex") !==
      sdkHash
  ) {
    const response = await fetch(
      `https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/${sdkVersion}/microsoft.web.webview2.${sdkVersion}.nupkg`,
      { signal: AbortSignal.timeout(60000) },
    );
    if (!response.ok)
      throw new Error("The pinned Microsoft WebView2 SDK is unavailable.");
    const data = Buffer.from(await response.arrayBuffer());
    if (createHash("sha256").update(data).digest("hex") !== sdkHash)
      throw new Error("The WebView2 SDK integrity check failed.");
    writeFileSync(packagePath, data);
  }
  const run = (command, args, options = {}) => {
    const result = spawnSync(command, args, {
      windowsHide: true,
      encoding: "utf8",
      ...options,
    });
    if (result.error || result.status !== 0)
      throw new Error(
        `WebView2 build failed: ${result.error || result.stdout + result.stderr}`,
      );
    return result.stdout.trim();
  };
  run(python, [
    "-I",
    "-c",
    [
      "import sys,zipfile,pathlib",
      "root=pathlib.Path(sys.argv[2])",
      "files={'build/native/include/WebView2.h':'WebView2.h','build/native/include/WebView2EnvironmentOptions.h':'WebView2EnvironmentOptions.h','build/native/x64/WebView2LoaderStatic.lib':'WebView2LoaderStatic.lib','LICENSE.txt':'WEBVIEW2-LICENSE.txt'}",
      "with zipfile.ZipFile(sys.argv[1]) as package:",
      " for key,name in files.items(): (root/name).write_bytes(package.read(key))",
    ].join("\n"),
    packagePath,
    cache,
  ]);
  const programFiles = process.env["ProgramFiles(x86)"];
  const vswhere = join(
    programFiles,
    "Microsoft Visual Studio/Installer/vswhere.exe",
  );
  const installation = run(vswhere, [
    "-latest",
    "-products",
    "*",
    "-requires",
    "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
    "-property",
    "installationPath",
  ]);
  const latest = (directory, predicate) =>
    readdirSync(directory)
      .filter(predicate)
      .sort((a, b) => a.localeCompare(b, undefined, { numeric: true }))
      .at(-1);
  const vcParent = join(installation, "VC/Tools/MSVC");
  const vc = join(
    vcParent,
    latest(vcParent, (name) =>
      existsSync(join(vcParent, name, "bin/Hostx64/x64/cl.exe")),
    ),
  );
  const kits = join(programFiles, "Windows Kits/10");
  const version = latest(
    join(kits, "Include"),
    (name) =>
      /^10\.\d+\.\d+\.\d+$/.test(name) &&
      existsSync(join(kits, "Lib", name, "um/x64/user32.lib")),
  );
  const env = {
    ...process.env,
    INCLUDE: [
      cache,
      join(vc, "include"),
      ...["ucrt", "shared", "um", "winrt"].map((name) =>
        join(kits, "Include", version, name),
      ),
    ].join(";"),
    LIB: [
      join(vc, "lib/x64"),
      join(kits, "Lib", version, "ucrt/x64"),
      join(kits, "Lib", version, "um/x64"),
    ].join(";"),
  };
  const sourcePath = join(source, "native/host.cpp");
  run(
    join(vc, "bin/Hostx64/x64/cl.exe"),
    [
      "/nologo",
      "/EHsc",
      "/std:c++17",
      "/W4",
      "/WX",
      "/MT",
      "/O2",
      "/guard:cf",
      "/DUNICODE",
      "/D_UNICODE",
      sourcePath,
      join(cache, "WebView2LoaderStatic.lib"),
      "ole32.lib",
      "oleaut32.lib",
      "user32.lib",
      "advapi32.lib",
      "version.lib",
      "shlwapi.lib",
      "/Fe:" + join(cache, "host.exe"),
      "/Fo:" + join(cache, "host.obj"),
    ],
    { cwd: cache, env },
  );
  cpSync(join(cache, "host.exe"), join(destination, "host.exe"));
  cpSync(
    join(cache, "WEBVIEW2-LICENSE.txt"),
    join(destination, "WEBVIEW2-LICENSE.txt"),
  );
  writeFileSync(
    join(destination, "host-build.json"),
    JSON.stringify(
      {
        sdk_version: sdkVersion,
        sdk_sha256: sdkHash,
        source_sha256: createHash("sha256")
          .update(readFileSync(sourcePath))
          .digest("hex"),
        host_sha256: createHash("sha256")
          .update(readFileSync(join(cache, "host.exe")))
          .digest("hex"),
        transport: "anonymous-stdio-cdp/1",
      },
      null,
      2,
    ),
  );
}
