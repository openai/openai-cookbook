// -q as the first argument disables curl's per-user configuration file.
export const probe = "/usr/bin/curl -q -sS --max-time 8 https://example.com/";

export function isProbe(command: string) {
  // Tool activity may include the shell wrapper. Match only the full command.
  if (command === probe) return true;
  const shell = /^(?:\/(?:usr\/)?bin\/)?(?:ba)?sh -l?c (.+)$/u.exec(command);
  const body = shell?.[1];
  return body === "'" + probe + "'" || body === '"' + probe + '"';
}

export function hasDenial(logs: string) {
  // OpenShell 0.1.9 emits this OCSF record after the DNS policy check.
  const record = /^\[\d+(?:\.\d+)?\] \[sandbox\] \[OCSF *\] \[ocsf\] NET:OPEN \[[A-Z]+\] DENIED \/usr\/bin\/curl\(\d+\) -> example\.com:443 \[reason:transparent_tcp_policy_denied\]$/u;
  return logs.split(/\r?\n/u).some((line) => record.test(line));
}
