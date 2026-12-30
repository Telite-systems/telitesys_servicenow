#!/usr/bin/env bash
# Look at a server before installing next to another app. It only reads: nothing is installed, changed or sent.
# It shows no passwords, settings files, logs or data. Run as root to see which program owns each port.
set -u
part() { printf '\n== %s\n' "$1"; }
have() { command -v "$1" >/dev/null 2>&1; }
part "System"; . /etc/os-release 2>/dev/null && echo "$PRETTY_NAME, $(uname -m)"; echo "processors: $(nproc)"; uptime
free -m; df -h / | tail -1; swapon --show 2>/dev/null
part "Listening ports"; ss -ltnpH 2>/dev/null | awk '{print $4, $6}' | sort -u
part "Docker"
if have docker; then docker --version; docker compose version 2>&1 | head -1; docker ps --format '{{.Names}} | {{.Image}} | {{.Ports}}' 2>&1; docker network ls --format '{{.Name}}' 2>/dev/null | tr '\n' ' '; echo; else echo "not installed"; fi
part "Web server"
for s in nginx apache2 caddy traefik; do have "$s" && echo "$s: $(systemctl is-active "$s" 2>/dev/null)"; done
if have nginx; then nginx -v 2>&1; nginx -T 2>/dev/null | grep -E '^# configuration file|^\s*(listen|server_name|proxy_pass)\s' | sed 's#//[^/@ ]*@#//***@#'; fi
[[ -r /etc/caddy/Caddyfile ]] && grep -E '^[^#[:space:]].*\{|reverse_proxy' /etc/caddy/Caddyfile
have certbot && { certbot --version 2>&1; ls /etc/letsencrypt/live 2>/dev/null; }
part "Services"; systemctl list-units --type=service --state=running --no-legend --plain 2>/dev/null | awk '{print $1}' | grep -vE '^(systemd|dbus|getty|serial|user@|polkit|cron|rsyslog|multipathd|udisks|ModemManager|networkd|unattended)' | tr '\n' ' '; echo
have pm2 && pm2 ls 2>/dev/null | grep -vi 'in-memory' | cut -c1-60
part "Firewall"; if have ufw; then ufw status 2>/dev/null; else echo "ufw not installed"; fi
part "Sign-in"; sshd -T 2>/dev/null | grep -E '^(port|permitrootlogin|passwordauthentication) '; if id telite >/dev/null 2>&1; then id telite; else echo "user telite: not created"; fi
have fail2ban-client && echo "fail2ban: installed"
[[ -f /var/run/reboot-required ]] && echo "a restart is waiting"
part "End"
