from __future__ import annotations

import logging
import os
import re
import shlex
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Final

_logger = logging.getLogger(__name__)
OVERLAYS_DIR: Final = Path("/var/run/overlays")
SQUASHFS_DIR: Final = Path("/var/run/squashfs")


def _get_str(config: object, key: str) -> str:
    getter = getattr(config, "get_str", None)
    value = getter(key) if callable(getter) else _get_value(config, key)
    return str(value) if value else ""


def _get_bool(config: object, key: str) -> bool:
    getter = getattr(config, "get_bool", None)
    if callable(getter):
        return bool(getter(key))
    value = _get_value(config, key)
    if isinstance(value, bool):
        return value
    return str(value).lower() in ("1", "true", "yes", "on")


def _get_value(config: object, key: str) -> object | None:
    getter = getattr(config, "get", None)
    if callable(getter):
        return getter(key)
    if isinstance(config, Mapping):
        return config.get(key)
    raise TypeError(f"Unsupported Gamescope configuration type: {type(config).__name__}")


def wal_game_id(rom: Path) -> str:
    """Return the game ID from its WindowsLoader marker, or the ROM name as a fallback."""
    if rom.is_dir():
        markers = [
            path
            for path in rom.iterdir()
            if path.is_file() and path.suffix.casefold() == ".windowsloader"
        ]
        markers.sort(key=lambda path: path.name.casefold())
        if len(markers) > 1:
            raise ValueError(
                f"Multiple WindowsLoader markers in {rom}: {[path.name for path in markers]}"
            )
        if markers:
            return markers[0].stem
    elif rom.suffix.casefold() == ".windowsloader":
        return rom.stem
    return rom.stem


def open_arcade_marker(rom: Path) -> Path | None:
    """Return the arcade loader marker when the ROM provides one."""
    suffixes = {".windowsloader", ".linuxloader"}
    if rom.is_dir():
        markers = sorted(
            (path for path in rom.iterdir() if path.is_file() and path.suffix.casefold() in suffixes),
            key=lambda path: path.name.casefold(),
        )
        if len(markers) > 1:
            raise ValueError(f"Multiple arcade loader markers in {rom}: {[path.name for path in markers]}")
        return markers[0] if markers else None
    if rom.suffix.casefold() in suffixes and rom.is_file():
        return rom
    return None


def open_arcade_game_id(rom: Path) -> tuple[str, bool]:
    """Return the marker ID and whether it identifies a Linux game."""
    marker = open_arcade_marker(rom)
    return (
        marker.stem if marker else rom.stem,
        bool(marker and marker.suffix.casefold() == ".linuxloader"),
    )


def repair_legacy_open_arcade_marker(rom: Path) -> Path | None:
    """Replace an auto-generated `game` marker with the original SquashFS marker."""
    marker = open_arcade_marker(rom)
    if marker is None or marker.read_bytes() != b"game":
        return None

    try:
        relative_rom = rom.relative_to(OVERLAYS_DIR)
    except ValueError:
        return None
    source_dir = SQUASHFS_DIR / relative_rom
    if not source_dir.is_dir():
        return None

    source_markers = [
        path
        for path in source_dir.iterdir()
        if path.is_file()
        and path.suffix.casefold() in {".windowsloader", ".linuxloader"}
    ]
    if len(source_markers) != 1:
        return None

    source = source_markers[0]
    if source.suffix.casefold() != marker.suffix.casefold():
        return None
    marker.write_bytes(source.read_bytes())
    _logger.info(
        "Open Arcade Loader repaired legacy marker %s from %s",
        marker,
        source,
    )
    return source


def open_arcade_gamescope(
    config: object,
    rom: Path,
    system: str,
    loader_dir: Path,
    resolution: Mapping[str, str | int],
    controllers: Iterable[object] = (),
) -> dict[str, object]:
    """Build the ES profile layer without replacing the game's Gamescope defaults."""
    repaired_from = repair_legacy_open_arcade_marker(rom)
    game_id, linux = open_arcade_game_id(rom)
    marker = open_arcade_marker(rom)
    marker_bytes = marker.read_bytes() if marker else None
    marker_content = (
        marker_bytes.decode("utf-8", errors="replace")
        if marker_bytes is not None
        else None
    )
    profile_name, profile = gamescope_profile_details(
        loader_dir, "linuxloader" if linux else system, game_id,
    )
    has_gamescope = bool(profile and profile[0])
    profile_args = profile[1] if profile else []
    backend = str(_get_value(config, "gamescope_backend") or "").lower()
    wayland = bool(os.environ.get("WAYLAND_DISPLAY")) or os.environ.get(
        "XDG_SESSION_TYPE", ""
    ).lower() == "wayland"
    force_sdl = backend in ("", "auto") and wayland and has_gamescope
    switches = {"gamescope_hdr", "gamescope_hdr_itm_enabled"}
    keys = getattr(config, "keys")()

    def option_set(key: str) -> bool:
        value = str(_get_value(config, key) or "")
        return bool(value) and not (key in switches and value == "0")

    gamescope = _get_value(config, "gamescope")
    if gamescope != "0" and (
        force_sdl or any(
            key.startswith("gamescope_") and option_set(key)
            and not (key == "gamescope_backend" and backend == "auto")
            for key in keys
        )
    ):
        gamescope = "1"

    result: dict[str, object] = {}
    if gamescope in ("0", "1"):
        result["enabled"] = gamescope == "1"
    if gamescope == "1":
        nested = _get_value(config, "gamescope_nested_resolution")
        if nested:
            width, separator, height = str(nested).partition("x")
            if not separator:
                raise ValueError(f"Invalid Gamescope nested resolution: {nested}")
            result["width"], result["height"] = int(width), int(height)
        effective_backend = "sdl" if force_sdl else backend
        args_options_set = any(
            key.startswith("gamescope_") and key != "gamescope_backend" and option_set(key)
            for key in getattr(config, "keys")()
        )
        if effective_backend in ("sdl", "drm") or args_options_set:
            args = ["--backend", effective_backend] if effective_backend in ("sdl", "drm") else []
            args.extend(profile_args)
            if args_options_set:
                args.extend(gamescope_args(config, resolution, nested=False))
            result["args"] = args
    controller_descriptions = [
        f"P{getattr(controller, 'player_number')}: "
        f"{getattr(controller, 'real_name', '') or getattr(controller, 'name')}"
        + (f" ({getattr(controller, 'device_path')})" if getattr(controller, "device_path") else "")
        for controller in controllers
    ]
    gamescope_state = (
        "disabled" if gamescope == "0"
        else "enabled" if gamescope == "1"
        else "profile defaults" if has_gamescope
        else "not configured in profile"
    )
    effective_backend = "sdl" if force_sdl and gamescope != "0" else backend or "auto"
    print(
        "\n".join([
            "=== Open Arcade Loader ===",
            f"  Jeu                 : {rom.name} (ID: {game_id})",
            f"  Marqueur loader     : {marker.name if marker else 'absent'}",
            f"  Chemin marqueur     : {marker if marker else 'absent'}",
            f"  Source marqueur     : {repaired_from if repaired_from else 'inchangée'}",
            f"  Octets marqueur     : {marker_bytes!r}",
            "  Contenu du marqueur :",
            *(
                [f"    {line}" for line in (marker_content.splitlines() or ["<vide>"])]
                if marker_bytes is not None else ["    <absent>"]
            ),
            f"  Profil WAL          : {profile_name or 'introuvable'}",
            f"  Gamescope           : {gamescope_state} (backend: {effective_backend})",
            f"  Arguments du profil : {profile_args}",
            f"  Arguments ES        : {result.get('args', [])}",
            f"  Contrôleurs reconnus ({len(controller_descriptions)}):",
            *(
                [f"    {controller}" for controller in controller_descriptions]
                if controller_descriptions else ["    none"]
            ),
            "=== Open Arcade Loader ===",
        ]),
        file=sys.stderr,
    )
    _logger.info(
        "Open Arcade Loader game=%s profile=%s gamescope=%s profile_args=%s",
        game_id, profile_name, result, profile_args,
    )
    return result


def gamescope_profile_details(
    wal_dir: Path,
    system: str,
    game_id: str,
) -> tuple[str | None, tuple[bool, list[str]] | None]:
    """Return the resolved WAL profile name and its Gamescope settings."""
    system_profiles_dir = wal_dir / "systemprofiles"
    system_profile_dir = system_profiles_dir / system
    profile_id = game_id
    if not (system_profile_dir / f"{profile_id}.yaml").is_file():
        rom_name_tokens = set(re.findall(r"[a-z0-9]+", game_id.lower()))
        normalized_game_id = " ".join(game_id.casefold().split())
        profile_id_matches: list[tuple[str, str]] = []
        candidates: list[tuple[int, str, str]] = []
        exact_matches: list[tuple[str, str]] = []
        for candidate in system_profiles_dir.glob("*/*.yaml"):
            if candidate.stem.casefold() == game_id.casefold():
                profile_id_matches.append((candidate.parent.name, candidate.stem))
            for line in candidate.read_text(encoding="utf-8").splitlines():
                match = re.match(r"^\s*name:\s*(.*?)\s*(?:#.*)?$", line)
                if not match:
                    continue
                name = match.group(1).strip().strip("\"'")
                normalized_name = " ".join(name.casefold().split())
                if normalized_name == normalized_game_id:
                    exact_matches.append((candidate.parent.name, candidate.stem))
                name_tokens = set(re.findall(r"[a-z0-9]+", name.lower()))
                compact_name = "".join(re.findall(r"[a-z0-9]+", name.lower()))
                compact_rom_name = "".join(re.findall(r"[a-z0-9]+", game_id.lower()))
                if name_tokens and (
                    name_tokens.issubset(rom_name_tokens)
                    or compact_name == compact_rom_name
                ):
                    candidates.append((len(name_tokens), candidate.parent.name, candidate.stem))
                break

        if profile_id_matches:
            best_matches = profile_id_matches
        elif exact_matches:
            best_matches = exact_matches
        elif candidates:
            best_score = max(score for score, _, _ in candidates)
            best_matches = [
                (candidate_system, candidate_id)
                for score, candidate_system, candidate_id in candidates
                if score == best_score
            ]
        else:
            return None, None

        if len(best_matches) != 1:
            raise ValueError(
                f"Ambiguous WAL profile name for {system}/{game_id}: {best_matches}"
            )
        profile_system, profile_id = best_matches[0]
        system_profile_dir = system_profiles_dir / profile_system

    has_gamescope = False
    args: list[str] = []
    profile_name = profile_id
    for profile in (
        system_profile_dir / f"{profile_id}.yaml",
        wal_dir / "userprofiles" / system_profile_dir.name / f"{profile_id}.yaml",
    ):
        try:
            lines = profile.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            continue

        for index, line in enumerate(lines):
            name_match = re.match(r"^\s*name:\s*(.*?)\s*(?:#.*)?$", line)
            if name_match:
                profile_name = name_match.group(1).strip().strip("\"'") or profile_id
            if line.strip() != "gamescope:":
                continue
            has_gamescope = True
            section_indent = len(line) - len(line.lstrip())
            for option_index in range(index + 1, len(lines)):
                option_line = lines[option_index]
                stripped = option_line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                indent = len(option_line) - len(option_line.lstrip())
                if indent <= section_indent:
                    break
                if indent != section_indent + 2 or not stripped.startswith("args:"):
                    continue

                value = stripped[len("args:"):].strip()
                if value.startswith("["):
                    closing_bracket = value.rfind("]")
                    if closing_bracket < 0:
                        raise ValueError(f"Unclosed Gamescope args list in {profile}")
                    lexer = shlex.shlex(value[1:closing_bracket], posix=True)
                    lexer.whitespace += ","
                    lexer.whitespace_split = True
                    lexer.commenters = "#"
                    args = list(lexer)
                elif not value:
                    args = []
                    for item_line in lines[option_index + 1:]:
                        item = item_line.strip()
                        if not item or item.startswith("#"):
                            continue
                        item_indent = len(item_line) - len(item_line.lstrip())
                        if item_indent <= indent:
                            break
                        if item.startswith("- "):
                            lexer = shlex.shlex(item[2:], posix=True)
                            lexer.whitespace_split = True
                            lexer.commenters = "#"
                            args.extend(lexer)
                else:
                    raise ValueError(f"Unsupported Gamescope args value in {profile}: {value}")
                break
            else:
                continue
            break
    return profile_name, (has_gamescope, args)


def gamescope_profile(
    wal_dir: Path,
    system: str,
    game_id: str,
) -> tuple[bool, list[str]] | None:
    """Return Gamescope section presence and args, resolving profile IDs or display names."""
    _, profile = gamescope_profile_details(wal_dir, system, game_id)
    return profile


def gamescope_args(
    config: object,
    current_resolution: Mapping[str, str | int],
    *,
    nested: bool = True,
) -> list[str]:
    """Build Gamescope arguments; nested=False leaves game sizing to the loader profile."""
    args: list[str] = []

    output_resolution = _get_str(config, "gamescope_output_resolution")
    if output_resolution:
        output_width, _, output_height = output_resolution.partition("x")
    else:
        output_width = str(current_resolution["width"])
        output_height = str(current_resolution["height"])
    args.extend(["-W", output_width.strip(), "-H", output_height.strip()])

    nested_resolution = _get_str(config, "gamescope_nested_resolution")
    if nested_resolution and nested:
        nested_width, _, nested_height = nested_resolution.partition("x")
        args.extend(["-w", nested_width.strip(), "-h", nested_height.strip()])

    nested_refresh = _get_str(config, "gamescope_nested_refresh")
    if nested_refresh:
        args.extend(["-r", nested_refresh])

    scaler = _get_str(config, "gamescope_scaler")
    if scaler:
        args.extend(["-S", scaler])

    filter_name = _get_str(config, "gamescope_filter")
    if filter_name:
        args.extend(["-F", filter_name])

    sharpness = _get_str(config, "gamescope_sharpness")
    if sharpness:
        args.extend(["--sharpness", sharpness])

    if _get_bool(config, "gamescope_hdr"):
        sdr_gamut = _get_str(config, "gamescope_sdr_gamut_wideness")
        if sdr_gamut:
            args.extend(["--sdr-gamut-wideness", sdr_gamut])

        hdr_sdr_nits = _get_str(config, "gamescope_hdr_sdr_content_nits")
        if hdr_sdr_nits:
            args.extend(["--hdr-sdr-content-nits", hdr_sdr_nits])

        if _get_bool(config, "gamescope_hdr_itm_enabled"):
            args.append("--hdr-itm-enabled")

        hdr_itm_sdr_nits = _get_str(config, "gamescope_hdr_itm_sdr_nits")
        if hdr_itm_sdr_nits:
            args.extend(["--hdr-itm-sdr-nits", hdr_itm_sdr_nits])

        hdr_itm_target = _get_str(config, "gamescope_hdr_itm_target_nits")
        if hdr_itm_target:
            args.extend(["--hdr-itm-target-nits", hdr_itm_target])

    windows_mode = _get_str(config, "gamescope_windows_mode")
    if windows_mode in ("borderless", "bordeless"):
        args.append("-b")
    elif windows_mode == "fullscreen":
        args.append("-f")

    reshade_effect = _get_str(config, "gamescope_reshade_effect")
    if reshade_effect:
        args.extend(["--reshade-effect", reshade_effect])

    _logger.debug("GameScope arguments: %s", args)
    return args
