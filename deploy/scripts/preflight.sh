#!/usr/bin/env bash
# Run on the NEW server before moving day. Read only. Checks that the server
# can reach everything MAI-HOME needs, so IT can fix gaps before the move.
#
#   bash preflight.sh
set -uo pipefail
fail=0
ok()  { printf '  \033[32mOK\033[0m    %s\n' "$*"; }
bad() { printf '  \033[31mFAIL\033[0m  %s\n' "$*"; fail=$((fail+1)); }
tcp() { timeout 8 bash -c "</dev/tcp/$1/$2" 2>/dev/null; }

echo "MAI-HOME preflight on $(hostname)  $(date '+%F %T')"
echo "Software"
command -v docker >/dev/null && ok "docker $(docker version --format '{{.Server.Version}}' 2>/dev/null)" || bad "docker missing (run setup-host.sh)"
docker compose version >/dev/null 2>&1 && ok "$(docker compose version)" || bad "docker compose plugin missing"
for c in git gpg rsync python3 curl; do command -v $c >/dev/null && ok "$c" || bad "$c missing"; done
echo "Outbound network (TCP)"
for hp in region1.v2.argotunnel.com:7844 region2.v2.argotunnel.com:7844 api.cloudflare.com:443 \
          api.telegram.org:443 api.openai.com:443 api.portkey.ai:443 smtp.tue.nl:587 \
          web-api.tp.entsoe.eu:443 api.open-meteo.com:443 api.zippopotam.us:443 \
          registry-1.docker.io:443 pypi.org:443 registry.npmjs.org:443 huggingface.co:443; do
  tcp "${hp%:*}" "${hp#*:}" && ok "$hp" || bad "$hp blocked (ask IT, see NetworkRequest.md)"
done
echo "TU/e mail relay"
if timeout 15 openssl s_client -starttls smtp -connect smtp.tue.nl:587 -crlf -brief </dev/null 2>&1 | grep -q -i "Protocol"; then
  ok "smtp.tue.nl STARTTLS handshake"; else bad "smtp.tue.nl STARTTLS handshake failed"; fi
echo "Disk and memory"
avail=$(df -BG --output=avail / | tail -1 | tr -dc 0-9); [ "$avail" -ge 40 ] && ok "root disk ${avail}G free" || bad "root disk only ${avail}G free (40G+ needed)"
mem=$(free -g | awk '/Mem:/{print $2}'); [ "$mem" -ge 4 ] && ok "memory ${mem}G" || bad "memory ${mem}G (4G+ needed)"
echo "Clock"
timedatectl show -p NTPSynchronized --value 2>/dev/null | grep -q yes && ok "clock synchronised" || bad "clock not synchronised (NTP)"
echo
[ $fail -eq 0 ] && echo "RESULT: ready for moving day" || { echo "RESULT: $fail problem(s); fix before moving day"; exit 1; }
