#!/bin/bash
# Installation du pack DCG / Open Arcade Loader / TeknoParrot dans Batocera.
# Usage (SSH sur Batocera) :
#   curl -Ls https://raw.githubusercontent.com/DreamerCG/linuxloader/main/install.sh | bash
# Le script télécharge l'archive complète du dépôt, puis FUSIONNE son dossier
# "system/" dans /userdata/system/ et sauvegarde les anciens fichiers du lanceur.

set -eo pipefail

REPO_URL="${ARCHIVE_URL:-https://github.com/DreamerCG/linuxloader/archive/refs/heads/main.tar.gz}"
OPEN_PREFIX_URL_BASE="${OPEN_PREFIX_URL_BASE:-https://github.com/DreamerCG/linuxloader/releases/download/openarcadeloader-prefixes-v1}"
DEST="/userdata"
# Dossier temporaire sur /userdata (le /tmp de Batocera est en RAM)
WORK="$DEST/system/.dcg_install_tmp"
BACKUP="$DEST/system/dcg_backup_$(date +%Y%m%d_%H%M%S)"
TOTAL_STEPS=7

# --- Affichage -------------------------------------------------------------
if [ -t 1 ]; then
    B=$'\033[1m'; G=$'\033[32m'; R=$'\033[31m'; Y=$'\033[33m'; C=$'\033[36m'; N=$'\033[0m'
else
    B=""; G=""; R=""; Y=""; C=""; N=""
fi
STEP=0
step() { STEP=$((STEP + 1)); printf "\n${B}${C}[%s/%s]${N} ${B}%s${N}\n" "$STEP" "$TOTAL_STEPS" "$1"; }
ok()   { printf "  ${G}✔${N} %s\n" "$1"; }
warn() { printf "  ${Y}!${N} %s\n" "$1"; }
fail() { printf "\n${R}✘ ERREUR : %s${N}\n" "$1"; exit 1; }

DOWNLOAD_ATTEMPTS=10

# Télécharge une archive .tar.gz avec plusieurs tentatives.
download_file() {
    local url="$1" dest="$2" label="$3" attempt=1
    command -v curl >/dev/null 2>&1 || command -v wget >/dev/null 2>&1 \
        || fail "ni curl ni wget n'est disponible pour télécharger $label"
    while [ "$attempt" -le "$DOWNLOAD_ATTEMPTS" ]; do
        rm -f "$dest"
        if command -v curl >/dev/null 2>&1; then
            curl -fsSL --retry 2 --retry-delay 2 --connect-timeout 20 -o "$dest" "$url" || rm -f "$dest"
        else
            wget -q -T 30 -O "$dest" "$url" || rm -f "$dest"
        fi
        if [ -f "$dest" ] \
            && ! head -n 1 "$dest" | grep -qF 'version https://git-lfs.github.com/spec/v1' \
            && gzip -t "$dest" >/dev/null 2>&1; then
            return 0
        fi
        if [ "$attempt" -lt "$DOWNLOAD_ATTEMPTS" ]; then
            warn "Échec du téléchargement de $label (tentative $attempt/$DOWNLOAD_ATTEMPTS), nouvel essai dans $((attempt * 3))s..."
            sleep $((attempt * 3))
        fi
        attempt=$((attempt + 1))
    done
    return 1
}

backup_legacy_windows_arcade_loader() {
    local relative source destination
    for relative in \
        system/dcg/emulators/windows-arcade-loader \
        system/dcg/configgen/generators/windows-arcade-loader \
        system/dcg/configgen/dcg_launch/windows_arcade_loader.py \
        system/configs/windows-arcade-loader \
        system/configs/emulationstation/es_features_windowsarcadeloader.cfg \
        system/tools/windows-arcade-loader.desktop; do
        source="$DEST/$relative"
        destination="$BACKUP/legacy-windows-arcade-loader/$relative"
        if [ -e "$source" ] || [ -L "$source" ]; then
            if [ -e "$destination" ] || [ -L "$destination" ]; then
                fail "sauvegarde déjà existante, ancien fichier conservé : $destination"
            fi
            mkdir -p "$(dirname "$destination")" \
                || fail "création du dossier de sauvegarde impossible : $destination"
            mv "$source" "$destination" \
                || fail "sauvegarde de l'ancien fichier impossible : $source"
            ok "Ancien fichier sauvegardé : $relative"
        fi
    done
}

backup_legacy_linuxloader() {
    local relative source destination
    for source in \
        "$DEST/system/dcg/emulators/linuxloader" \
        "$DEST/system/dcg/configgen/generators/linuxloader" \
        "$DEST/system/dcg/configgen/dcg_launch/linuxloader.py" \
        "$DEST/system/dcg/configgen/dcg_launch/__pycache__"/linuxloader.*.pyc \
        "$DEST/system/configs/linuxloader" \
        "$DEST/system/configs/linuxloader_teknoparrot" \
        "$DEST/system/configs/emulationstation/es_features_linuxloader.cfg"; do
        relative="${source#"$DEST/"}"
        destination="$BACKUP/legacy-linuxloader/$relative"
        if [ -e "$source" ] || [ -L "$source" ]; then
            if [ -e "$destination" ] || [ -L "$destination" ]; then
                fail "sauvegarde déjà existante, ancien fichier conservé : $destination"
            fi
            mkdir -p "$(dirname "$destination")" \
                || fail "création du dossier de sauvegarde impossible : $destination"
            mv "$source" "$destination" \
                || fail "sauvegarde de l'ancien fichier impossible : $source"
            ok "Ancien fichier sauvegardé : $relative"
        fi
    done
}

cleanup() {
    code=$?
    rm -rf "$WORK"
    if [ "$code" -ne 0 ] && [ -d "$BACKUP" ]; then
        printf "\n${Y}Sauvegarde conservée (installation interrompue) : %s${N}\n" "$BACKUP"
    fi
}
trap cleanup EXIT

printf "${B}${C}\n=========================================\n"
printf "   Installation DCG / Open Arcade Loader\n"
printf "=========================================${N}\n"

[ -d "$DEST" ] || fail "$DEST n'existe pas (ce script doit tourner sur Batocera)"

# --- 1. Téléchargement -----------------------------------------------------
step "Téléchargement de l'archive"
rm -rf "$WORK"
mkdir -p "$WORK"
download_file "$REPO_URL" "$WORK/archive.tar.gz" "l'archive du dépôt" \
    || fail "téléchargement impossible après $DOWNLOAD_ATTEMPTS tentatives (vérifiez la connexion Internet)"
SIZE="$(du -h "$WORK/archive.tar.gz" | cut -f1)"
ok "Archive téléchargée ($SIZE)"

# --- 2. Extraction ---------------------------------------------------------
step "Extraction"
tar -xzf "$WORK/archive.tar.gz" -C "$WORK" || fail "archive corrompue"
rm -f "$WORK/archive.tar.gz"
# L'archive GitHub contient un dossier racine (ex: linuxloader-main/)
SRC="$(find "$WORK" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
[ -n "$SRC" ] && [ -d "$SRC/system" ] || fail "dossier 'system' introuvable dans l'archive"

# Ne jamais écraser une archive OpenArcadeLoader déjà installée.
OPEN_PREFIX_DIR="$SRC/system/dcg/emulators/openarcadeloader/wine-prefix"
INSTALLED_OPEN_PREFIX_DIR="$DEST/system/dcg/emulators/openarcadeloader/wine-prefix"
mkdir -p "$OPEN_PREFIX_DIR"
for prefix in full dotnet11 dotnet48; do
    case "$prefix" in
        full) expected_sha=ce0d4c45481ee24aed5d4f64aad083912a777af2f63e301bff979408b11c641c ;;
        dotnet11) expected_sha=f783ffe53c0d521348403b621a2bd979c11953f49b14b5001ec771e8df479209 ;;
        dotnet48) expected_sha=f78b2a4f953f7720489263f79526430ff709513bd883a48dd3f029a58eb7864f ;;
    esac
    installed="$INSTALLED_OPEN_PREFIX_DIR/$prefix.tar.gz"
    archive="$OPEN_PREFIX_DIR/$prefix.tar.gz"
    if [ -e "$installed" ] || [ -L "$installed" ]; then
        [ -f "$installed" ] && gzip -t "$installed" >/dev/null 2>&1 \
            || fail "archive existante invalide, conservée sans modification : $installed"
        rm -f "$archive"
        ok "Archive OpenArcadeLoader existante conservée : $prefix"
    else
        download_file "$OPEN_PREFIX_URL_BASE/$prefix.tar.gz" "$archive" "le préfixe $prefix" \
            || fail "téléchargement impossible du préfixe $prefix (release publiée nécessaire)"
        [ "$(sha256sum "$archive" | awk '{print $1}')" = "$expected_sha" ] \
            || fail "empreinte SHA-256 incorrecte pour le préfixe $prefix"
        ok "Archive OpenArcadeLoader téléchargée : $prefix"
    fi
done

NFILES="$(find "$SRC/system" -type f | wc -l)"
ok "$NFILES fichiers prêts à installer"

# --- 3. Sauvegarde ---------------------------------------------------------
step "Sauvegarde des fichiers existants"
NBACKUP=0
while read -r f; do
    if [ -f "$DEST/$f" ]; then
        mkdir -p "$BACKUP/$(dirname "$f")"
        cp -p "$DEST/$f" "$BACKUP/$f"
        NBACKUP=$((NBACKUP + 1))
    fi
done < <(cd "$SRC" && find system -type f \
    ! -path 'system/dcg/emulators/windows-arcade-loader/*' \
    ! -path 'system/dcg/emulators/linuxloader/*' \
    ! -path 'system/dcg/emulators/openarcadeloader/*' \
    ! -path 'system/dcg/configgen/generators/windows-arcade-loader/*' \
    ! -path 'system/dcg/configgen/generators/linuxloader/*' \
    ! -path 'system/dcg/configgen/dcg_launch/windows_arcade_loader.py' \
    ! -path 'system/dcg/configgen/dcg_launch/linuxloader.py' \
    ! -path 'system/dcg/configgen/dcg_launch/__pycache__/linuxloader.*.pyc' \
    ! -path 'system/configs/linuxloader/*' \
    ! -path 'system/configs/linuxloader_teknoparrot/*' \
    ! -path 'system/tools/windows-arcade-loader.desktop' \
    ! -path 'system/configs/emulationstation/es_features_windowsarcadeloader.cfg' \
    ! -path 'system/configs/emulationstation/es_features_linuxloader.cfg')
if [ "$NBACKUP" -gt 0 ]; then
    ok "$NBACKUP fichier(s) sauvegardé(s)"
else
    ok "Première installation, rien à sauvegarder"
fi

# --- 4. Copie --------------------------------------------------------------
step "Copie des fichiers vers $DEST/system"
mkdir -p "$DEST/system"
tar -C "$SRC/system" \
    --exclude='./dcg/emulators/windows-arcade-loader' \
    --exclude='./dcg/emulators/linuxloader' \
    --exclude='./dcg/emulators/openarcadeloader' \
    --exclude='./dcg/configgen/generators/windows-arcade-loader' \
    --exclude='./dcg/configgen/generators/linuxloader' \
    --exclude='./dcg/configgen/dcg_launch/windows_arcade_loader.py' \
    --exclude='./dcg/configgen/dcg_launch/linuxloader.py' \
    --exclude='./dcg/configgen/dcg_launch/__pycache__/linuxloader.*.pyc' \
    --exclude='./configs/linuxloader' \
    --exclude='./configs/linuxloader_teknoparrot' \
    --exclude='./tools/windows-arcade-loader.desktop' \
    --exclude='./configs/emulationstation/es_features_windowsarcadeloader.cfg' \
    --exclude='./configs/emulationstation/es_features_linuxloader.cfg' \
    -cf - . | tar -C "$DEST/system" -xpf - \
    || fail "copie des fichiers impossible"
mkdir -p "$INSTALLED_OPEN_PREFIX_DIR" || fail "création du dossier des préfixes impossible"
for prefix in full dotnet11 dotnet48; do
    archive="$OPEN_PREFIX_DIR/$prefix.tar.gz"
    if [ -f "$archive" ]; then
        cp -p "$archive" "$INSTALLED_OPEN_PREFIX_DIR/$prefix.tar.gz" \
            || fail "copie du préfixe $prefix impossible"
        if [ -f "$OPEN_PREFIX_DIR/$prefix.version" ]; then
            cp -p "$OPEN_PREFIX_DIR/$prefix.version" "$INSTALLED_OPEN_PREFIX_DIR/$prefix.version" \
                || fail "copie de la version du préfixe $prefix impossible"
        fi
    fi
done
# Le GUI Batocera vient du pack DCG, pas de la release Open Arcade Loader.
cp -f "$SRC/system/dcg/emulators/openarcadeloader/arcade-loader-gui" \
    "$DEST/system/dcg/emulators/openarcadeloader/arcade-loader-gui" \
    || fail "copie de arcade-loader-gui depuis le pack DCG impossible"
chmod 755 "$DEST/system/dcg/emulators/openarcadeloader/arcade-loader-gui" \
    || fail "permissions de arcade-loader-gui impossibles"
bash "$SRC/system/services/dcg_arcade_update" openarcadeloader \
    || fail "installation de la dernière release Open Arcade Loader impossible (voir /userdata/system/logs/dcg_arcade_update.log)"
for f in arcade-loader arcade-loader-gui launcher.yaml linuxloader/linuxloader linuxloader/linuxloader64; do
    [ -f "$DEST/system/dcg/emulators/openarcadeloader/$f" ] \
        || fail "fichier Open Arcade Loader manquant après installation : $f"
done
ok "Fichiers copiés"

OLD_DESKTOP="/usr/share/applications/windows-arcade-loader.desktop"
if [ -f "$OLD_DESKTOP" ]; then
    mkdir -p "$BACKUP/usr/share/applications"
    cp -p "$OLD_DESKTOP" "$BACKUP/usr/share/applications/" \
        || fail "sauvegarde de l'ancien raccourci impossible"
    tmp_desktop="$(mktemp "${OLD_DESKTOP}.XXXXXX")" \
        || fail "création du fichier temporaire de raccourci impossible"
    cp -p "$OLD_DESKTOP" "$tmp_desktop" \
        || { rm -f "$tmp_desktop"; fail "copie des permissions du raccourci impossible"; }
    awk '
        { sub(/\r$/, "") }
        /^\[/ { in_desktop = ($0 == "[Desktop Entry]") }
        in_desktop && /^Hidden=/ { next }
        { print }
        in_desktop && $0 == "[Desktop Entry]" { print "Hidden=true"; found = 1 }
        END { if (!found) exit 1 }
    ' "$OLD_DESKTOP" > "$tmp_desktop" \
        || { rm -f "$tmp_desktop"; fail "désactivation de l'ancien raccourci impossible"; }
    mv "$tmp_desktop" "$OLD_DESKTOP" \
        || { rm -f "$tmp_desktop"; fail "remplacement de l'ancien raccourci impossible"; }
    ok "Ancien raccourci masqué et sauvegardé"
fi

OPEN_WAL_DESKTOP="$DEST/system/dcg/tools/openarcadeloader.desktop"
if [ -f "$OPEN_WAL_DESKTOP" ]; then
    mkdir -p /usr/share/applications
    if [ -f /usr/share/applications/openarcadeloader.desktop ]; then
        mkdir -p "$BACKUP/usr/share/applications"
        cp -p /usr/share/applications/openarcadeloader.desktop "$BACKUP/usr/share/applications/" \
            || fail "sauvegarde du raccourci Open Arcade Loader impossible"
    fi
    cp -f "$OPEN_WAL_DESKTOP" /usr/share/applications/openarcadeloader.desktop \
        || fail "copie du raccourci Open Arcade Loader impossible"
    chmod 644 /usr/share/applications/openarcadeloader.desktop \
        || fail "permissions du raccourci Open Arcade Loader impossibles"
    ok "Raccourci Open Arcade Loader installé dans /usr/share/applications"
else
    warn "Raccourci introuvable : $OPEN_WAL_DESKTOP"
fi

# --- 5. Finalisation -------------------------------------------------------
step "Finalisation (fins de ligne, droits, dossiers)"
for f in \
    "$DEST/system/dcg/configgen/dcglauncher" \
    "$DEST/system/configs/emulationstation/es_systems_teknoparrot.cfg" \
    "$DEST/system/configs/emulationstation/es_systems_nesicax.cfg" \
    "$DEST/system/configs/emulationstation/es_systems_nesicax2.cfg" \
    "$DEST/system/configs/emulationstation/es_systems_rawthrills.cfg" \
    "$DEST/system/configs/emulationstation/es_systems_typex.cfg" \
    "$DEST/system/configs/emulationstation/es_systems_typex2.cfg" \
    "$DEST/system/configs/emulationstation/es_systems_segare.cfg" \
    "$DEST/system/configs/emulationstation/es_systems_segarw.cfg" \
    "$DEST/system/configs/emulationstation/es_systems_segaer.cfg" \
    "$DEST/system/configs/emulationstation/es_systems_segaalls.cfg" \
    "$DEST/system/configs/emulationstation/es_systems_seganu.cfg" \
    "$DEST/system/configs/emulationstation/es_systems_unis.cfg" \
    "$DEST/system/configs/emulationstation/es_systems_konamipc.cfg" \
    "$DEST/system/configs/emulationstation/es_systems_globalvr.cfg" \
    "$DEST/system/configs/emulationstation/es_systems_adrenaline.cfg" \
    "$DEST/system/configs/emulationstation/es_systems_namcoes3.cfg" \
    "$DEST/system/configs/emulationstation/es_systems_arcadepc.cfg" \
    "$DEST/system/configs/emulationstation/es_systems_igspc.cfg" \
    "$DEST/system/configs/emulationstation/es_features_openarcadeloader.cfg"; do
    [ -f "$f" ] && sed -i 's/\r$//' "$f"
done
while IFS= read -r f; do
    [ -f "$DEST/$f" ] && sed -i 's/\r$//' "$DEST/$f"
done < <(cd "$SRC" && find system/dcg/configgen -name '*.py' -type f \
    ! -path 'system/dcg/configgen/generators/windows-arcade-loader/*' \
    ! -path 'system/dcg/configgen/generators/linuxloader/*' \
    ! -path 'system/dcg/configgen/dcg_launch/windows_arcade_loader.py' \
    ! -path 'system/dcg/configgen/dcg_launch/linuxloader.py')
ok "Fins de ligne corrigées"

chmod +x "$DEST/system/dcg/configgen/dcglauncher" 2>/dev/null || true
chmod +x "$DEST/system/dcg/bin/batocera-wine" 2>/dev/null || true
chmod +x "$DEST/system/dcg/bin/batocera-wine-guns" 2>/dev/null || true

GAMESCOPE="$DEST/system/dcg/gamescope"
if [ -d "$GAMESCOPE" ]; then
    for f in gamescope gamescopectl gamescopereaper gamescopestream Xwayland; do
        [ -f "$GAMESCOPE/$f" ] || fail "binaire Gamescope introuvable : $GAMESCOPE/$f"
        chmod +x "$GAMESCOPE/$f" || fail "impossible d'appliquer les droits d'exécution à $GAMESCOPE/$f"
    done
fi

OPEN_WAL="$DEST/system/dcg/emulators/openarcadeloader"
if [ -d "$OPEN_WAL" ]; then
    for f in arcade-loader arcade-loader-gui linuxloader/linuxloader linuxloader/linuxloader64; do
        [ -f "$OPEN_WAL/$f" ] || fail "binaire Open Arcade Loader introuvable : $OPEN_WAL/$f"
        chmod +x "$OPEN_WAL/$f" || fail "impossible d'appliquer les droits d'exécution à $OPEN_WAL/$f"
    done
fi
ok "Droits d'exécution appliqués"

SVC="$DEST/system/services/dcg_arcade_update"
if [ -f "$SVC" ]; then
    # Désactive l'ancien service sans supprimer ses fichiers.
    OLD_SVC="$DEST/system/services/dcg_update"
    if [ -e "$OLD_SVC" ]; then
        if command -v batocera-services >/dev/null 2>&1; then
            batocera-services disable dcg_update >/dev/null 2>&1 || true
        fi
        ok "Ancien service dcg_update conservé"
    fi

    sed -i 's/\r$//' "$SVC"
    chmod +x "$SVC"
    if command -v batocera-services >/dev/null 2>&1; then
        batocera-services enable dcg_arcade_update >/dev/null 2>&1 || warn "activation du service impossible"
    fi
    ok "Service dcg_arcade_update installé"
fi

# Crée les dossiers ROM uniquement s'ils ne sont pas des liens symboliques existants.
for dir in \
    teknoparrot \
    segare \
    segarw \
    segaer \
    segaalls \
    seganu \
    konamipc \
    nesicax \
    nesicax2 \
    unis \
    rawthrills \
    typex \
    typex2 \
    arcadepc \
    igspc \
    adrenaline \
    namcoes3 \
    globalvr; do

    path="$DEST/roms/$dir"

    if [ -L "$path" ]; then
        # Conserve le lien symbolique, même si sa cible est inaccessible.
        continue
    fi

    if [ -d "$path" ]; then
        continue
    fi

    if ! mkdir -p "$path" 2>/dev/null; then
        warn "Impossible de créer $path (dossier ou NAS inaccessible)"
    fi
done

ok "Dossiers ROM et configs vérifiés"

# --- 6. Préconfiguration des jeux (batocera.conf) --------------------------
step "Préconfiguration des jeux (batocera.conf)"
BATOCERA_CONF="$DEST/system/batocera.conf"
if [ -f "$BATOCERA_CONF" ]; then
    mkdir -p "$BACKUP/system"
    cp -p "$BATOCERA_CONF" "$BACKUP/system/batocera.conf" \
        || fail "sauvegarde de batocera.conf impossible"
    tmp_conf="$(mktemp "${BATOCERA_CONF}.XXXXXX")" \
        || fail "création du fichier temporaire de migration impossible"
    cp -p "$BATOCERA_CONF" "$tmp_conf" \
        || { rm -f "$tmp_conf"; fail "copie des permissions de batocera.conf impossible"; }
    last_char="$(tail -c 1 "$BATOCERA_CONF")" \
        || { rm -f "$tmp_conf"; fail "lecture de batocera.conf impossible"; }
    conf_terminated=1
    [ -z "$last_char" ] || conf_terminated=0
    awk -v terminated="$conf_terminated" -v bom="$(printf '\357\273\277')" '
        NR > 1 && kept { printf "\n"; kept = 0 }
        $0 == bom || $0 == bom "\r" { next }
        $0 !~ /^[[:space:]]*#/ && /^[[:space:]]*[^=]+\.(emulator|core)[[:space:]]*=[[:space:]]*linuxloader-dcg[[:space:]]*$/ {
            next
        }
        /^[^#].*\.(emulator|core)=windows-arcade-loader\r?$/ {
            sub(/=windows-arcade-loader/, "=openarcadeloader")
        }
        { printf "%s", $0; kept = 1 }
        END { if (kept && terminated) printf "\n" }
    ' "$BATOCERA_CONF" > "$tmp_conf" \
        || { rm -f "$tmp_conf"; fail "migration de batocera.conf impossible"; }
    mv "$tmp_conf" "$BATOCERA_CONF" \
        || { rm -f "$tmp_conf"; fail "remplacement de batocera.conf impossible"; }
else
    touch "$BATOCERA_CONF"
fi

# Ajoute ou remplace les clés fournies par temp.conf, sans modifier les autres.
conf_set() {
    local line="$1" key="${1%%=*}"
    if awk -v k="$key=" 'index($0, k) == 1 { found = 1 } END { exit !found }' "$BATOCERA_CONF"; then
        local tmp_conf
        tmp_conf="$(mktemp "${BATOCERA_CONF}.XXXXXX")" \
            || fail "création d'un fichier temporaire pour batocera.conf impossible"
        cp -p "$BATOCERA_CONF" "$tmp_conf" \
            || fail "copie des permissions de batocera.conf impossible"
        awk -v k="$key=" -v replacement="$line" '
            index($0, k) == 1 { print replacement; next }
            { print }
        ' "$BATOCERA_CONF" > "$tmp_conf" \
            || { rm -f "$tmp_conf"; fail "mise à jour de batocera.conf impossible"; }
        mv "$tmp_conf" "$BATOCERA_CONF" \
            || { rm -f "$tmp_conf"; fail "remplacement de batocera.conf impossible"; }
        return 1
    fi
    # S'assure que le fichier se termine par un saut de ligne
    if [ -s "$BATOCERA_CONF" ] && [ -n "$(tail -c 1 "$BATOCERA_CONF")" ]; then
        echo >> "$BATOCERA_CONF"
    fi
    if [ "$CONF_HEADER_DONE" != 1 ]; then
        printf '\n# Préconfiguration linuxloader (install DCG)\n' >> "$BATOCERA_CONF"
        CONF_HEADER_DONE=1
    fi
    printf '%s\n' "$line" >> "$BATOCERA_CONF"
}

CONF_HEADER_DONE=0
CONF_ADDED=0
CONF_UPDATED=0

TEMP_CONF="$SRC/temp.conf"
if [ -f "$TEMP_CONF" ]; then
    sed -i 's/\r$//' "$TEMP_CONF"
    utf8_bom="$(printf '\357\273\277')"
    first_line=1
    while IFS= read -r line || [ -n "$line" ]; do
        if [ "$first_line" -eq 1 ]; then
            line="${line#"$utf8_bom"}"
            first_line=0
        fi
        case "$line" in ''|\#*) continue ;; esac
        key="${line%%=*}"
        case "$key" in
            *'['*'].emulator'|*'['*'].core')
                if awk -v k="$key=" 'index($0, k) == 1 { found = 1 } END { exit !found }' "$BATOCERA_CONF"; then
                    continue
                fi
                ;;
        esac
        if conf_set "$line"; then
            CONF_ADDED=$((CONF_ADDED + 1))
        else
            CONF_UPDATED=$((CONF_UPDATED + 1))
        fi
    done < "$TEMP_CONF"
else
    warn "temp.conf introuvable dans l'archive : batocera.conf non modifié"
fi

if [ "$CONF_ADDED" -gt 0 ]; then
    ok "$CONF_ADDED ligne(s) ajoutée(s) à batocera.conf"
fi
if [ "$CONF_UPDATED" -gt 0 ]; then
    ok "$CONF_UPDATED ligne(s) de batocera.conf mises à jour depuis temp.conf"
fi
if [ "$CONF_ADDED" -eq 0 ] && [ "$CONF_UPDATED" -eq 0 ]; then
    ok "batocera.conf déjà à jour"
fi

# --- 7. Vérification -------------------------------------------------------
step "Vérification"
missing=0
for f in \
    system/dcg/configgen/dcglauncher \
    system/dcg/configgen/generators/wine/wineGenerator.py \
    system/dcg/configgen/generators/openarcadeloader/openArcadeLoaderGenerator.py \
    system/dcg/emulators/openarcadeloader/arcade-loader \
    system/dcg/emulators/openarcadeloader/arcade-loader-gui \
    system/dcg/emulators/openarcadeloader/launcher.yaml \
    system/dcg/emulators/openarcadeloader/wine-prefix/full.tar.gz \
    system/dcg/emulators/openarcadeloader/wine-prefix/dotnet11.tar.gz \
    system/dcg/emulators/openarcadeloader/wine-prefix/dotnet48.tar.gz \
    system/configs/emulationstation/es_systems_teknoparrot.cfg \
    system/configs/emulationstation/es_systems_nesicax.cfg \
    system/configs/emulationstation/es_systems_nesicax2.cfg \
    system/configs/emulationstation/es_systems_rawthrills.cfg \
    system/configs/emulationstation/es_systems_typex.cfg \
    system/configs/emulationstation/es_systems_typex2.cfg \
    system/configs/emulationstation/es_systems_globalvr.cfg \
    system/configs/emulationstation/es_systems_segare.cfg \
    system/configs/emulationstation/es_systems_segaer.cfg \
    system/configs/emulationstation/es_systems_segarw.cfg \
    system/configs/emulationstation/es_systems_segaalls.cfg \
    system/configs/emulationstation/es_systems_seganu.cfg \
    system/configs/emulationstation/es_systems_unis.cfg \
    system/configs/emulationstation/es_systems_konamipc.cfg \
    system/configs/emulationstation/es_systems_arcadepc.cfg \
    system/configs/emulationstation/es_systems_igspc.cfg \
    system/configs/emulationstation/es_systems_namcoes3.cfg \
    system/configs/emulationstation/es_systems_adrenaline.cfg \
    system/configs/emulationstation/es_features_openarcadeloader.cfg; do
    if [ -e "$DEST/$f" ]; then
        ok "$f"
    else
        printf "  ${R}✘${N} %s ${R}(manquant)${N}\n" "$f"
        missing=1
    fi
done
sync

if [ "$missing" != 1 ]; then
    backup_legacy_windows_arcade_loader
    backup_legacy_linuxloader
    if [ -f "$DEST/system/dcg/VERSION" ]; then
        mkdir -p "$BACKUP/system/dcg"
        cp -p "$DEST/system/dcg/VERSION" "$BACKUP/system/dcg/VERSION" \
            || fail "sauvegarde de la version DCG impossible"
    fi
    cp -f "$SRC/VERSION" "$DEST/system/dcg/VERSION" \
        || fail "enregistrement de la version DCG impossible"
fi

if [ -d "$BACKUP" ]; then
    ok "Sauvegarde conservée : $BACKUP"
fi

printf "\n"
if [ "$missing" = 1 ]; then
    fail "Installation incomplète : des fichiers sont manquants."
else
    printf "${B}${G}✔ Installation terminée avec succès !${N}\n"
fi
printf "  Placez vos jeux dans : ${B}%s/roms/teknoparrot${N}\n" "$DEST"

# --- Remerciements ---------------------------------------------------------
printf "\n${B}${C}╔══════════════════════════════════════════════╗${N}\n"
printf   "${B}${C}║${N}              ${B}${Y}REMERCIEMENTS${N}                   ${B}${C}║${N}\n"
printf   "${B}${C}╠══════════════════════════════════════════════╣${N}\n"
printf   "${B}${C}║${N}                                              ${B}${C}║${N}\n"
printf   "${B}${C}║${N}   Un immense merci à :                       ${B}${C}║${N}\n"
printf   "${B}${C}║${N}                                              ${B}${C}║${N}\n"
printf   "${B}${C}║${N}      ${B}${G}@Spirit${N}                                 ${B}${C}║${N}\n"
printf   "${B}${C}║${N}      ${B}${G}@Psman69${N}                                ${B}${C}║${N}\n"
printf   "${B}${C}║${N}      ${B}${G}la Team TPN${N}                             ${B}${C}║${N}\n"
printf   "${B}${C}║${N}                                              ${B}${C}║${N}\n"
printf   "${B}${C}║${N}   pour leur travail et leur passion !        ${B}${C}║${N}\n"
printf   "${B}${C}║${N}                                              ${B}${C}║${N}\n"
printf   "${B}${C}╚══════════════════════════════════════════════╝${N}\n"
