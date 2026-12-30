#!/usr/bin/env bash
# Install or update Telite on a server that already runs another web app. Run it ON the server, in the source folder.
#   scripts/install-server.sh --domain service.example.com             plan: checks the server, changes nothing
#   scripts/install-server.sh --domain service.example.com --go        install, or update after "git pull"
# Options: --port 18080 (only reachable from this server)   --name live   --workers 2
#          --join NETWORK   when the web server that owns ports 80 and 443 is a container: its Docker network. See share-ports.sh
# It uses its own containers, network, volumes and database. It never edits the other app or the web server that is
# already here: at the end it writes a site file for nginx, and you decide when to switch it on.
source "$(dirname "$0")/lib.sh"
need docker git openssl python3
domain="" join="" port=18080 name=live workers=2 go=""
while [[ $# -gt 0 ]]; do case "$1" in
  --domain) domain="${2:-}"; shift 2 ;;
  --port) port="${2:-}"; shift 2 ;;
  --join) join="${2:-}"; shift 2 ;;
  --name) name="${2:-}"; shift 2 ;;
  --workers) workers="${2:-}"; shift 2 ;;
  --go) go=1; shift ;;
  *) die "Unknown option $1" ;;
esac; done
[[ "$domain" =~ ^[a-z0-9]([a-z0-9.-]*[a-z0-9])?\.[a-z]{2,}$ ]] || die "Give the address with --domain, for example service.example.com."
[[ "$port" =~ ^[0-9]{4,5}$ && "$port" -lt 65000 && "$workers" =~ ^[1-8]$ && "$name" =~ ^[a-z][a-z0-9-]{1,30}$ ]] || die "Check --port, --workers and --name."
export TARGET="$name"; ENV_FILE="$ROOT/.deploy/$TARGET.env"
[[ "$join" =~ ^[A-Za-z0-9_.-]*$ ]] || die "Check --join."
problems=()
docker compose version >/dev/null 2>&1 || problems+=("Docker Compose is missing.")
docker info >/dev/null 2>&1 || problems+=("This user may not use Docker.")
[[ -z "$join" ]] || docker network inspect "$join" >/dev/null 2>&1 || problems+=("There is no Docker network called $join.")
free_mb="$(awk '/MemAvailable/ {print int($2 / 1024)}' /proc/meminfo)"; disk_mb="$(df -Pm . | awk 'NR == 2 {print $4}')"
new=1; [[ -f "$ENV_FILE" ]] && new=""
if [[ -n "$new" ]]; then
  [[ "$free_mb" -ge 1500 ]] || problems+=("Only $free_mb MB of memory is free. 1500 MB is needed so that the other app is not affected.")
  for p in "$port" "$((port + 1))"; do
    ! (exec 3<> "/dev/tcp/127.0.0.1/$p") 2>/dev/null || problems+=("Port $p is already in use. Choose another with --port.")
  done
fi
[[ -n "$new" || "$(setting PUBLIC_BASE_URL)" == "https://$domain" ]] || problems+=("The installation \"$name\" belongs to $(setting PUBLIC_BASE_URL).")
[[ "$disk_mb" -ge 5000 ]] || problems+=("Only $disk_mb MB of disk is free. 5000 MB is needed.")
release="$(release_name)"
[[ "$release" != *-dirty* ]] || problems+=("The source files were changed here. Install an exact commit.")
cat >&2 <<EOF
Plan
  $([[ -n "$new" ]] && echo "new install, empty: no demo data" || echo "update, with a backup first")
  commit      $release
  address     https://$domain, through the web server that is already here
  opens       127.0.0.1:$port and $((port + 1)), not reachable from outside
  network     ${join:-its own only}
  containers  telite-$name: proxy, web, worker, PostgreSQL 16, with their own network and volumes
  server      $free_mb MB memory available, $disk_mb MB disk free
EOF
for p in "${problems[@]}"; do say "  PROBLEM     $p"; done
[[ ${#problems[@]} -eq 0 ]] || die "Nothing was changed."
[[ -n "$go" ]] || { say "Nothing was changed. Run again with --go."; exit 0; }
build_image "$release"
NEIGHBOUR_NETWORK="$join" KIND=production SHARED_PORT="$port" WEB_WORKERS="$workers" bash scripts/on-server.sh up "$release" "$domain"
python3 - "$port" "$domain" <<'EOF' || die "The app started, but does not answer on port $port."
import sys, time, urllib.request
request = urllib.request.Request(f"http://127.0.0.1:{sys.argv[1]}/health/ready", headers={"Host": sys.argv[2], "X-Forwarded-Proto": "https"})
for _ in range(20):
    try:
        if urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=20).status == 200:
            sys.exit(0)
    except OSError:
        time.sleep(1.5)
sys.exit(1)
EOF
[[ -z "$join" ]] || { say "Running $release. Next: scripts/share-ports.sh"; exit 0; }
site=".deploy/nginx-$domain.conf"
sed -e "s/DOMAIN/$domain/g" -e "s/PORT/$port/g" deploy/nginx-site.conf > "$site"; chmod 644 "$site"
say "Running $release. Site file for nginx: $ROOT/$site"
