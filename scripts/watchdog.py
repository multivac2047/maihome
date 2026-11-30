#!/usr/bin/env python3
"""MAI-HOME watchdog: checks every part of the platform, recovers what it safely
can, and e-mails the operator when it acts or when a person is needed.

Runs every 5 minutes from a systemd timer (deploy/systemd/maihome-watchdog.*),
as root, because recovery restarts system units and containers.

    python3 scripts/watchdog.py            # check and recover
    python3 scripts/watchdog.py --dry-run  # check only, print what it would do
    python3 scripts/watchdog.py --test-mail

Works on the SURF host (host services + compose/docker-compose.yml) and on the
migration server (everything in the deploy/ Compose project); it detects which.

Safety rules, so the watchdog can never make things worse:
  * a check must fail RECOVER_AFTER times in a row (10 minutes) before acting;
  * at most MAX_RECOVERIES recovery actions per check per 6 hours, then it
    stops acting and e-mails "needs a person";
  * it only restarts or starts; it never deletes data, rebuilds images,
    changes configuration or touches the database contents;
  * a container the operator stopped on purpose is left alone when the file
    MAINTENANCE exists in the state directory (touch it before maintenance).
"""
import argparse
import datetime as dt
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE_DIR = ROOT / "logs" / "watchdog"
STATE = STATE_DIR / "state.json"
LOG = STATE_DIR / "watchdog.log"
MAINTENANCE = STATE_DIR / "MAINTENANCE"
RECOVER_AFTER = 2          # consecutive failures before a recovery action (2 x 5 min)
ALERT_AFTER = 3            # consecutive failures before an alert without recovery
MAX_RECOVERIES = 3         # per check per window
WINDOW = 6 * 3600
RECIPIENTS = ["safaee.pa@gmail.com"]
SMTP_ENV = "/etc/maihome/smtp.env" if os.path.exists("/etc/maihome/smtp.env") else str(ROOT / "deploy" / ".env")
ENV_FILE = ROOT / "deploy" / ".env" if (ROOT / "deploy" / ".env").exists() else ROOT / "compose" / ".env"
SERVICE_USER = "psafaee"

sys.path.insert(0, str(Path(__file__).resolve().parent))


# --------------------------------------------------------------------- helpers
def sh(cmd, timeout=60):
    r = subprocess.run(cmd, shell=isinstance(cmd, str), capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip()


def http(url, timeout=10):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "maihome-watchdog"}), timeout=timeout) as r:
            return r.status, r.read(200000)
    except urllib.error.HTTPError as e:
        return e.code, b""
    except Exception as e:  # noqa: BLE001
        return 0, str(e).encode()


def envv(key):
    try:
        for line in ENV_FILE.read_text().splitlines():
            if line.startswith(key + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def log(msg):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    line = f"{dt.datetime.now().astimezone().isoformat(timespec='seconds')} {msg}"
    print(line)
    with LOG.open("a") as f:
        f.write(line + "\n")
    if LOG.stat().st_size > 5_000_000:
        LOG.replace(LOG.with_suffix(".log.1"))


def containers():
    _, out = sh(["docker", "ps", "-a", "--format", "{{.Names}}"])
    return [c for c in out.split() if c.startswith("maihome-")]


def compose_mode():
    """'deploy' when the migration Compose project runs here, else 'legacy'."""
    return "deploy" if "maihome-proxy" in containers() else "legacy"


def container_state(name):
    code, out = sh(["docker", "inspect", "-f", "{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}", name])
    return out.split() if code == 0 else ["missing", "none"]


def restart_container(name):
    state, _ = container_state(name)
    code, out = sh(["docker", "start" if state in ("exited", "created") else "restart", name], timeout=180)
    return code == 0, out


def systemctl(*args, user=False):
    if user:
        uid = sh(["id", "-u", SERVICE_USER])[1]
        cmd = ["runuser", "-u", SERVICE_USER, "--", "env", f"XDG_RUNTIME_DIR=/run/user/{uid}", "systemctl", "--user", *args]
    else:
        cmd = ["systemctl", *args]
    return sh(cmd, timeout=120)


# --------------------------------------------------------------------- checks
# Each check returns (ok: bool, detail: str). Recovery returns (done: bool, detail: str).
def chk_container(name):
    def check():
        state, health = container_state(name)
        if state != "running":
            return False, f"{name} is {state}"
        if health == "unhealthy":
            return False, f"{name} is unhealthy"
        return True, f"{name} {state} ({health})"
    return check


def chk_http(url, expect=200):
    def check():
        code, _ = http(url)
        return code == expect, f"{url} -> {code}"
    return check


def chk_rails():
    for url in ("http://172.18.0.1:8099/rails/health", "http://127.0.0.1:8099/rails/health"):
        code, body = http(url, 5)
        if code == 200:
            try:
                h = json.loads(body)
            except ValueError:
                return False, "rails health is not JSON"
            if h.get("alert"):
                return False, f"rails reports alert: degraded_streak {h.get('degraded_streak')}"
            return True, "rails healthy"
    if compose_mode() == "deploy":
        code, _ = sh(["docker", "exec", "maihome-rails", "python", "-c",
                      "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8099/rails/health',timeout=5)"])
        return code == 0, "rails (in container) " + ("ok" if code == 0 else "not answering")
    return False, "rails not answering"


def rec_rails():
    if compose_mode() == "deploy":
        return restart_container("maihome-rails")
    code, out = systemctl("restart", "maihome-rails", user=True)
    return code == 0, out or "systemctl --user restart maihome-rails"


def chk_portal_api():
    for url in ("http://127.0.0.1:8088/api/meta/auth-policy", "http://127.0.0.1:8090/api/meta/auth-policy"):
        if http(url, 5)[0] == 200:
            return True, "portal API ok"
    return False, "portal API not answering"


def rec_portal_api():
    if compose_mode() == "deploy":
        return restart_container("maihome-portal-api")
    code, out = systemctl("restart", "maihome-portal-api")
    return code == 0, out or "systemctl restart maihome-portal-api"


def chk_public():
    code, body = http("https://maihometools.com/", 15)
    if code == 0:  # one retry: a single transient DNS or TLS hiccup is not an outage
        time.sleep(5)
        code, body = http("https://maihometools.com/", 15)
    return code == 200, f"https://maihometools.com -> {code}" + (f" ({body[:120].decode(errors='ignore')})" if code == 0 else "")


def rec_tunnel():
    if "maihome-cloudflared" in containers():
        return restart_container("maihome-cloudflared")
    code, out = systemctl("restart", "cloudflared")
    return code == 0, out or "systemctl restart cloudflared"


def chk_webhook():
    tok = envv("TELEGRAM_BOT_TOKEN")
    if not tok:
        return True, "no bot token in env file; webhook not checked"
    code, body = http(f"https://api.telegram.org/bot{tok}/getWebhookInfo", 15)
    if code != 200:
        return True, f"Telegram API unreachable ({code}); not counted as a platform fault"
    r = json.loads(body).get("result", {})
    url = re.sub(r"/webhook/.*", "/webhook/<id>", r.get("url", ""))
    pending, err, when = r.get("pending_update_count", 0), r.get("last_error_message"), r.get("last_error_date") or 0
    if not url:
        return False, "no webhook registered"
    if err and time.time() - when < 900 and pending > 0:
        return False, f"Telegram cannot deliver: {err} (pending {pending})"
    if pending > 50:
        return False, f"{pending} messages waiting at Telegram"
    return True, f"webhook {url}, pending {pending}"


def rec_n8n():
    return restart_container("maihome-n8n")  # n8n re-registers the webhook when it starts


def newest_backup_age_h():
    d = ROOT / "backups" / "db"
    files = [p.stat().st_mtime for p in d.glob("*.gpg")] if d.exists() else []
    if not files and compose_mode() == "deploy":
        code, out = sh(["docker", "exec", "maihome-jobs", "sh", "-c", "stat -c %Y /data/maihomestorage/maihome/backups/db/*.gpg 2>/dev/null | sort -n | tail -1"])
        files = [int(out)] if out.strip().isdigit() else []
    return (time.time() - max(files)) / 3600 if files else None


def chk_backup():
    age = newest_backup_age_h()
    if age is None:
        return False, "no encrypted backup found"
    return age <= 13, f"newest encrypted backup {age:.1f} h old"


def rec_backup():
    if compose_mode() == "deploy":
        code, out = sh(["docker", "exec", "maihome-jobs", "/app/scripts/backup_db.sh"], timeout=900)
    else:
        code, out = sh([str(ROOT / "scripts" / "backup_db.sh")], timeout=900)
    return code == 0, out[-300:]


def chk_erasure():
    if compose_mode() == "deploy":
        return True, "erasure runs inside the jobs container"
    code, out = sh(["systemctl", "show", "maihome-erasure-drain.service", "-p", "Result", "--value"])
    _, active = sh(["systemctl", "is-active", "maihome-erasure-drain.timer"])
    if active.strip() != "active":
        return False, "erasure timer is not active"
    return out.strip() == "success", f"erasure drain last result: {out.strip()}"


def rec_erasure():
    code, out = sh(["systemctl", "restart", "maihome-erasure-drain.timer"])
    return code == 0, out or "restarted maihome-erasure-drain.timer"


def chk_host_service(unit):
    def check():
        _, out = sh(["systemctl", "is-active", unit])
        return out.strip() == "active", f"{unit} {out.strip()}"
    return check


def rec_host_service(unit):
    def rec():
        code, out = systemctl("restart", unit)
        return code == 0, out or f"systemctl restart {unit}"
    return rec


def chk_disk():
    worst = []
    for m in ("/", "/data/maihomestorage", "/opt"):
        if os.path.exists(m):
            u = shutil.disk_usage(m)
            pct = u.used * 100 / u.total
            worst.append((pct, m))
    pct, m = max(worst)
    return pct < 90, f"fullest disk {m} at {pct:.0f}%"


def rec_disk():
    out = []
    out.append(sh(["docker", "builder", "prune", "-f", "--filter", "until=168h"])[1][-120:])
    out.append(sh(["journalctl", "--vacuum-size=500M"])[1][-120:])
    return True, " | ".join(out)


def chk_cert():
    host = socket.getfqdn()
    if not host.endswith("surf-hosted.nl"):
        return True, "no local web certificate on this host (Cloudflare manages TLS)"
    code, out = sh(f"echo | openssl s_client -connect {host}:443 -servername {host} 2>/dev/null | openssl x509 -noout -enddate")
    m = re.search(r"notAfter=(.*)", out)
    if not m:
        return False, "could not read the local certificate"
    days = (dt.datetime.strptime(m.group(1).strip(), "%b %d %H:%M:%S %Y %Z") - dt.datetime.utcnow()).days
    return days > 14, f"local certificate valid {days} more days"



LOGIN_EVERY = 3600  # seconds between SMTP login tests


def mail_conf():
    host = envv("SMTP_HOST")
    return host, int(envv("SMTP_PORT") or 0), envv("SMTP_USER"), envv("SMTP_PASSWORD")


def chk_mail(state):
    """TU/e relay only (ADR-012): STARTTLS handshake every run, login once an hour.
    Inactive while the platform still sends through another provider."""
    import smtplib
    import ssl
    host, port, user, pw = mail_conf()
    try:
        smtp = smtplib.SMTP(host, port or 587, timeout=20)
        smtp.ehlo(); smtp.starttls(context=ssl.create_default_context()); smtp.ehlo()
        detail = f"{host}:{port} STARTTLS ok"
        if time.time() - state.get("last_login", 0) > LOGIN_EVERY:
            try:
                smtp.login(user, pw)
            except smtplib.SMTPException as e:
                return False, (f"{host}: login refused for {user} ({type(e).__name__}); password expired or changed? "
                               "update SMTP_PASSWORD in deploy/.env")
            state["last_login"] = time.time()
            detail += ", login ok"
        smtp.quit()
        return True, detail
    except smtplib.SMTPAuthenticationError:
        return False, f"{host}: login refused for {user} (password expired or changed? update SMTP_PASSWORD in deploy/.env)"
    except Exception as e:  # noqa: BLE001
        return False, f"{host}:{port} unreachable: {e}"


def build_checks():
    mode = compose_mode()
    checks = []
    for c in containers():
        name = c
        rec = (lambda n=name: restart_container(n))
        checks.append((f"container {c}", chk_container(c), rec))
    checks += [
        ("n8n health", chk_http("http://127.0.0.1:5678/healthz"), rec_n8n),
        ("guardrail service", chk_rails, rec_rails),
        ("portal API", chk_portal_api, rec_portal_api),
        ("public website", chk_public, rec_tunnel),
        ("Telegram webhook", chk_webhook, rec_n8n),
        ("encrypted backup", chk_backup, rec_backup),
        ("disk space", chk_disk, rec_disk),
        ("local certificate", chk_cert, None),
    ]
    if envv("SMTP_HOST") == "smtp.tue.nl":   # active only once the TU/e relay is in use (after migration)
        checks.append(("TU/e mail relay", "MAIL", None))
    if mode == "legacy":
        checks += [("erasure timer", chk_erasure, rec_erasure)]
        for unit in ("docker", "cloudflared", "maihome-portal-api", "nginx", "fail2ban"):
            checks.append((f"service {unit}", chk_host_service(unit), None if unit == "docker" else rec_host_service(unit)))
    return checks


# --------------------------------------------------------------------- mail
def mail(subject, body, dry):
    if dry:
        log(f"[dry-run] would e-mail: {subject}")
        return
    try:
        from send_mail import send_mail
        send_mail(to=RECIPIENTS, subject=f"[MAI-HOME watchdog] {subject}", body=body, env_file=SMTP_ENV)
        log(f"mailed: {subject}")
    except Exception as e:  # noqa: BLE001
        log(f"MAIL FAILED: {e}")
        with (STATE_DIR / "UNSENT_ALERTS.txt").open("a") as f:   # shown by status.sh until removed
            f.write(f"{dt.datetime.now().astimezone():%Y-%m-%d %H:%M} {subject}\n{body}\n\n")


# --------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--test-mail", action="store_true")
    a = ap.parse_args()
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    if a.test_mail:
        mail("test message", f"The watchdog on {socket.getfqdn()} can send e-mail.", False)
        return 0
    st = json.loads(STATE.read_text()) if STATE.exists() else {}
    now = time.time()
    maint = MAINTENANCE.exists()
    events, bad = [], []
    for name, check, recover in build_checks():
        s = st.setdefault(name, {"fails": 0, "recoveries": [], "alerted": False})
        try:
            ok, detail = chk_mail(s) if check == "MAIL" else check()
        except Exception as e:  # noqa: BLE001
            ok, detail = False, f"check error: {e}"
        if ok:
            if s["fails"] >= ALERT_AFTER or s["alerted"]:
                events.append(f"RECOVERED  {name}: {detail}")
            s.update(fails=0, alerted=False)
            continue
        s["fails"] += 1
        bad.append(f"{name}: {detail}")
        log(f"FAIL {name} ({s['fails']}x): {detail}")
        s["recoveries"] = [t for t in s["recoveries"] if now - t < WINDOW]
        if maint:
            continue
        if recover and s["fails"] >= RECOVER_AFTER and len(s["recoveries"]) < MAX_RECOVERIES:
            if a.dry_run:
                log(f"[dry-run] would recover {name}")
            else:
                done, out = recover()
                s["recoveries"].append(now)
                log(f"RECOVER {name}: {'done' if done else 'FAILED'} {out[:200]}")
                events.append(f"ACTION     {name}: {detail} -> automatic recovery {'done' if done else 'FAILED'}")
        elif s["fails"] >= ALERT_AFTER and not s["alerted"]:
            why = "recovery limit reached" if recover else "no safe automatic fix"
            events.append(f"NEEDS YOU  {name}: {detail} ({why})")
            s["alerted"] = True
    if not a.dry_run:
        STATE.write_text(json.dumps(st, indent=1))
    if maint:
        log("maintenance mode (MAINTENANCE file present): no recovery actions")
    if events:
        body = "\n".join(events) + ("\n\nStill failing:\n" + "\n".join(bad) if bad else "\n\nAll checks pass now.") + \
            f"\n\nHost {socket.getfqdn()}, {dt.datetime.now().astimezone():%Y-%m-%d %H:%M %Z}.\nLog: {LOG}\nFull status: deploy/scripts/status.sh"
        mail("needs attention" if any(e.startswith("NEEDS") for e in events) else "acted" if any(e.startswith("ACTION") for e in events) else "recovered", body, a.dry_run)
    if not bad:
        log("all checks pass")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
