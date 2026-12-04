#!/usr/bin/env bash
set -euo pipefail
# Run on the VPS with the unpacked release directory as the only argument.
release="$(cd "$1" && pwd)"
# Recusar credenciais reconhecíveis nos recursos que o navegador recebe.
if LC_ALL=C grep -Eq 'AIza[0-9A-Za-z_-]{35}|sk-(proj-)?[A-Za-z0-9_-]{32,}|-----BEGIN ([A-Z]+ )*PRIVATE KEY-----' "$release"/web/*.{js,css,html}; then
  echo "Deploy bloqueado: possível segredo nos recursos públicos." >&2
  exit 1
else
  scan_status=$?
  if (( scan_status != 1 )); then exit "$scan_status"; fi
fi
app=/opt/disparador-fornecedores
# Comparar também os segredos próprios do serviço, sem imprimir seu conteúdo.
python3 - "$app" "$release/web" <<'PYSCAN'
import sys
from pathlib import Path
app, web = map(Path, sys.argv[1:])
secrets = []
for name in ("api_v1_key.txt", "session_secret.txt"):
    path = app / name
    if path.is_file():
        secret = path.read_bytes().strip()
        if secret:
            secrets.append(secret)
for asset in web.iterdir():
    if asset.suffix in {".html", ".js", ".css"}:
        content = asset.read_bytes()
        if any(secret in content for secret in secrets):
            sys.exit("Deploy bloqueado: segredo do serviço encontrado nos recursos públicos.")
PYSCAN
backup="/opt/backups/buscabusca-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$backup"
chmod 700 /opt/backups "$backup"
backup_candidates=(
  painel.py android_catalog.py daily_review.py ai_line_reader.py color_guardian.py category_guardians.py coverage_guardian.py access_control.py
  whatsapp_bridge.js capture_queue.js invite_queue.js invite_policy.js parser_listas.py
  price_guardian.py apple_reference.py apple_launch_guardian.py apple_reference_seed.json package.json package-lock.json
  README.md .gitignore web tests scripts systemd
)
backup_paths=()
for path in "${backup_candidates[@]}"; do
  if [ -e "$app/$path" ]; then backup_paths+=("$path"); fi
done
tar -czf "$backup/application.tar.gz" -C "$app" "${backup_paths[@]}"
chmod 600 "$backup/application.tar.gz"
if [ -f /var/lib/ofornecedor-db/accounts.db ]; then
  python3 - /var/lib/ofornecedor-db/accounts.db "$backup/accounts.db" <<'PY'
import sqlite3
import sys

with sqlite3.connect(sys.argv[1]) as source, sqlite3.connect(sys.argv[2]) as destination:
    source.backup(destination)
PY
  chmod 600 "$backup/accounts.db"
fi
systemd_backup="$backup/systemd"
mkdir -p "$systemd_backup"
ai_line_reader_was_present=0
if [ -f "$app/ai_line_reader.py" ]; then
  ai_line_reader_was_present=1
fi
timer_was_active=0
timer_was_enabled=0
if systemctl is-active --quiet ofornecedor-daily-review.timer; then
  timer_was_active=1
fi
if systemctl is-enabled --quiet ofornecedor-daily-review.timer; then
  timer_was_enabled=1
fi
for unit in ofornecedor-daily-review.service ofornecedor-daily-review.timer; do
  if [ -f "/etc/systemd/system/$unit" ]; then
    cp -p "/etc/systemd/system/$unit" "$systemd_backup/$unit"
  else
    touch "$systemd_backup/$unit.absent"
  fi
done
systemctl cat disparador-pxt > "$backup/service.txt"
cd "$release"
npm ci --omit=dev --no-audit --no-fund
npm test
python3 -m py_compile painel.py ai_line_reader.py parser_listas.py price_guardian.py scripts/daily_audit.py scripts/configurar_admin_loja.py scripts/apply_admin_margins.py
node --check whatsapp_bridge.js
node --check web/admin.js
restore() {
  systemctl stop ofornecedor-daily-review.timer || true
  systemctl stop ofornecedor-daily-review.service || true
  systemctl stop disparador-pxt || true
  tar -xzf "$backup/application.tar.gz" -C "$app"
  if (( ! ai_line_reader_was_present )); then
    rm -f "$app/ai_line_reader.py"
  fi
  if test -d "$backup/node_modules"; then
    rm -rf "$app/node_modules"
    mv "$backup/node_modules" "$app/node_modules"
  fi
  for unit in ofornecedor-daily-review.service ofornecedor-daily-review.timer; do
    if [ -f "$systemd_backup/$unit" ]; then
      install -m 0644 "$systemd_backup/$unit" "/etc/systemd/system/$unit"
    else
      rm -f "/etc/systemd/system/$unit"
    fi
  done
  systemctl daemon-reload || true
  systemctl start disparador-pxt
  if (( timer_was_enabled )); then
    systemctl enable ofornecedor-daily-review.timer || true
  else
    systemctl disable ofornecedor-daily-review.timer || true
  fi
  if (( timer_was_active )); then
    systemctl start ofornecedor-daily-review.timer || true
  else
    systemctl stop ofornecedor-daily-review.timer || true
  fi
}
trap 'restore' ERR
systemctl stop ofornecedor-daily-review.timer || true
systemctl stop ofornecedor-daily-review.service || true
systemctl stop disparador-pxt
mv "$app/node_modules" "$backup/node_modules"
mv "$release/node_modules" "$app/node_modules"
mkdir -p "$app/web/fonts" "$app/tests" "$app/scripts" "$app/systemd"
for file in painel.py daily_review.py ai_line_reader.py color_guardian.py category_guardians.py coverage_guardian.py access_control.py whatsapp_bridge.js capture_queue.js invite_queue.js invite_policy.js parser_listas.py price_guardian.py apple_reference.py apple_launch_guardian.py apple_reference_seed.json package.json package-lock.json README.md .gitignore; do
  cp "$release/$file" "$app/$file"
done
cp "$release/web/"*.html "$release/web/"*.css "$release/web/"*.js "$app/web/"
cp "$release/web/fonts/geist-latin-wght.woff2" "$release/web/fonts/LICENSE-Geist-OFL.txt" "$app/web/fonts/"
cp "$release/tests/"*.py "$release/tests/"*.cjs "$app/tests/"
cp "$release/scripts/review_catalog.py" "$app/scripts/review_catalog.py"
cp "$release/scripts/audit_display.mjs" "$app/scripts/"
cp "$release/scripts/patch-baileys.cjs" "$app/scripts/patch-baileys.cjs"
cp "$release/scripts/showcase.mjs" "$app/scripts/showcase.mjs"
cp "$release/scripts/daily_audit.py" "$app/scripts/daily_audit.py"
cp "$release/scripts/configurar_admin_loja.py" "$app/scripts/configurar_admin_loja.py"
cp "$release/scripts/apply_admin_margins.py" "$app/scripts/apply_admin_margins.py"
cp "$release/systemd/ofornecedor-daily-review.service" "$app/systemd/"
cp "$release/systemd/ofornecedor-daily-review.timer" "$app/systemd/"
install -m 0644 "$release/systemd/ofornecedor-daily-review.service" /etc/systemd/system/ofornecedor-daily-review.service
install -m 0644 "$release/systemd/ofornecedor-daily-review.timer" /etc/systemd/system/ofornecedor-daily-review.timer
systemctl daemon-reload
systemd-analyze verify /etc/systemd/system/ofornecedor-daily-review.service /etc/systemd/system/ofornecedor-daily-review.timer
systemd-analyze calendar '*-*-* 18:15:00 America/Sao_Paulo' >/dev/null
for file in android_catalog.py audit_prods.cjs clean_groups.cjs purge_unwanted.cjs price_guardian.cjs disparador.py delivery_tracking.js; do
  rm -f "$app/$file"
done
rm -f "$app/tests/test_campaign.py" "$app/tests/delivery_tracking.test.cjs"
systemctl start disparador-pxt
for attempt in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:3050/api/products > "$backup/health.json"; then break; fi
  sleep 1
done
curl -fsS http://127.0.0.1:3050/login | python3 -c 'import sys; assert "O Fornecedor" in sys.stdin.read()'
systemctl is-active --quiet disparador-pxt
systemctl enable --now ofornecedor-daily-review.timer
systemctl is-active --quiet ofornecedor-daily-review.timer
trap - ERR
printf 'DEPLOY_OK backup=%s\n' "$backup"
# Update the installed copy only after this running script has finished reading its source.
cp "$release/scripts/deploy-vps.sh" "$app/scripts/deploy-vps.sh"
