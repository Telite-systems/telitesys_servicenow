#!/usr/bin/env bash
# See how the container that owns ports 80 and 443 is set up, to plan sharing them. It only reads.
#   web-check.sh CONTAINER
# It shows addresses, file locations and routing lines. It leaves out environment variables, keys and page contents.
set -u
c="${1:?give the container name}"
part() { printf '\n== %s\n' "$1"; }
label() { docker inspect -f "{{index .Config.Labels \"com.docker.compose.$1\"}}" "$c"; }
hide() { sed -E 's#//[^/@ ]*@#//***@#g; s#(Authorization|Bearer|Basic|token|secret|password|api[_-]?key)([" :=]+).*#\1\2***#Ig'; }
part "Container"
docker inspect -f 'user={{.Config.User}} read_only={{.HostConfig.ReadonlyRootfs}} restart={{.HostConfig.RestartPolicy.Name}} started={{.State.StartedAt}}' "$c"
docker inspect -f '{{range .Mounts}}{{.Type}} {{.Source}} -> {{.Destination}} rw={{.RW}}{{println}}{{end}}' "$c"
docker inspect -f '{{range $n, $v := .NetworkSettings.Networks}}network {{$n}} {{$v.IPAddress}}{{println}}{{end}}' "$c"
part "Compose"
echo "folder: $(label project.working_dir)"; echo "files:  $(label project.config_files)"
part "Program"
docker top "$c" -eo pid,args 2>/dev/null | awk 'NR > 1 {$1 = ""; print}' | cut -c1-120 | sort -u
part "Routing"
if docker exec "$c" sh -c 'command -v nginx' >/dev/null 2>&1; then
  docker exec "$c" nginx -T 2>/dev/null | grep -E '^# configuration file|^[[:space:]]*(server|location|listen|server_name|return|proxy_pass|include|root|ssl_certificate|set_real_ip_from|real_ip_header|limit_req|limit_req_zone|allow|deny)[[:space:]]' | hide
elif docker exec "$c" sh -c 'test -r /etc/caddy/Caddyfile' >/dev/null 2>&1; then docker exec "$c" cat /etc/caddy/Caddyfile | hide
else echo "neither nginx nor Caddy found"; fi
part "Certificates"
grep -hE '^(authenticator|installer|webroot_path|pre_hook|post_hook|renew_hook|deploy_hook) ' /etc/letsencrypt/renewal/*.conf 2>/dev/null | hide
ls /etc/letsencrypt/renewal-hooks/*/ 2>/dev/null
systemctl list-timers --no-legend 2>/dev/null | grep -i certbot
part "End"
