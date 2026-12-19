import { join } from "node:path";

// Resolved only from the trusted application resources. No profile or remote
// response can choose an executable, an interpreter option or a launcher.
export function bundledRuntime(directory: string) {
  const executable = join(directory, "python.exe");
  const supervisor = join(directory, "studio_supervisor.py");
  const isolated = ["-I", "-u"];
  return {
    executable,
    supervisor,
    serviceFiles: [
      executable, supervisor, join(directory, "studio_sdk_rebase.py"), join(directory, "studio_core.py"),
    ],
    service: [...isolated, supervisor, "service"],
    serviceEnvironment: { PYTHONFAULTHANDLER: "1" },
    sdk: [...isolated, supervisor, "sdk"],
    monitor: [...isolated, join(directory, "studio_monitor.py")],
    browser: {
      executable,
      flags: isolated,
      supervisor: join(directory, "studio_browser_worker.py"),
    },
    maintenance(dataDir: string, action: "upgrade" | "compact") {
      const quote = (path: string) => "'" + path.replaceAll("'", "''") + "'";
      return ["&", quote(executable), "-I -m zeekagent database --data-dir", quote(dataDir), action].join(" ");
    },
  };
}
