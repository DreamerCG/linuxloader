#!/bin/bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
SRC="$tmp/source"
DEST="$tmp/destination"
BACKUP="$tmp/backup"
mkdir -p "$SRC" "$DEST/system"
ok() { :; }
warn() { echo "$*" >&2; }
fail() { echo "$*" >&2; exit 1; }

conf_block="$(sed -n '/^BATOCERA_CONF=/,/^# Ajoute ou remplace/{ /^# Ajoute ou remplace/d; p; }' "$root/install.sh")"
temp_block="$(sed -n '/^conf_set() {/,/^if \[ "[$]CONF_ADDED" -gt 0 \]; then/{ /^if \[ "[$]CONF_ADDED" -gt 0 \]; then/d; p; }' "$root/install.sh")"
[ -n "$conf_block" ] && [ -n "$temp_block" ]
bom="$(printf '\357\273\277')"

if [ "$(head -c 3 "$root/temp.conf")" = "$bom" ]; then
    echo "temp.conf starts with a UTF-8 BOM" >&2
    exit 1
fi

printf 'before=1\n%s\n%s\r\nafter=2\nvalue=%s\n' "$bom" "$bom" "$bom" > "$DEST/system/batocera.conf"
cp "$DEST/system/batocera.conf" "$tmp/original.conf"
eval "$conf_block"
cmp "$tmp/original.conf" "$BACKUP/system/batocera.conf"
printf 'before=1\nafter=2\nvalue=%s\n' "$bom" > "$tmp/expected.conf"
cmp "$tmp/expected.conf" "$BATOCERA_CONF"

printf '%s\r\n# Comment\r\nnew.key=1\r\n' "$bom" > "$SRC/temp.conf"
eval "$temp_block"
printf 'before=1\nafter=2\nvalue=%s\n\n# Préconfiguration linuxloader (install DCG)\nnew.key=1\n' "$bom" > "$tmp/expected.conf"
cmp "$tmp/expected.conf" "$BATOCERA_CONF"
eval "$conf_block"
eval "$temp_block"
cmp "$tmp/expected.conf" "$BATOCERA_CONF"

printf '%s# Comment\nother.key=2\n' "$bom" > "$SRC/temp.conf"
eval "$temp_block"
grep -Fxq 'other.key=2' "$BATOCERA_CONF"
printf '%sfirst.key=3\n' "$bom" > "$SRC/temp.conf"
eval "$temp_block"
grep -Fxq 'first.key=3' "$BATOCERA_CONF"
if grep -Fxq "$bom" "$BATOCERA_CONF"; then
    echo "standalone BOM left in batocera.conf" >&2
    exit 1
fi

echo "Batocera configuration BOM tests passed"
