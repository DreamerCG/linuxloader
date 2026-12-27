from __future__ import annotations

import json
from pathlib import Path
from typing import Final

from batocera_common.dataclasses import cached_dataclass, cached_property
from batocera_common.paths import CONFIGS
from batocera_launch.command import Command
from batocera_launch.devices.controller import Controller, generate_sdl_game_controller_config
from batocera_launch.devices.input import Input
from batocera_launch.emulator import Emulator
from batocera_launch.paths import SYSTEM_ES_DIR, USER_ES_DIR, configure_emulator
from batocera_launch.types import HotkeysContext
from dcg_launch.gamescope_links import ensure_gamescope_links
from dcg_launch.gamescope_options import ensure_open_arcade_linux_marker, open_arcade_gamescope

WAL_DIR: Final = Path("/userdata/system/dcg/emulators/openarcadeloader")
WAL_CONFIG: Final = CONFIGS / "openarcadeloader"
USER_DECORATIONS: Final = Path("/userdata/decorations")


def _es_pads() -> list[Controller]:
    import xml.etree.ElementTree as ET

    pads: dict[str, Controller] = {}
    for conffile in (USER_ES_DIR / "es_input.cfg", SYSTEM_ES_DIR / "es_input.cfg"):
        if not conffile.exists():
            continue
        for element in ET.parse(conffile).getroot().iterfind('./inputConfig[@type="joystick"]'):
            guid = element.get("deviceGUID") or ""
            name = element.get("deviceName") or ""
            if not guid or guid in pads:
                continue
            pads[guid] = Controller(
                name=name, type="joystick", guid=guid, player_number=len(pads) + 1,
                index=len(pads), real_name=name, device_path="", button_count=0,
                hat_count=0, axis_count=0, inputs_=Input.from_parent_element(element),
            )
    return list(pads.values())


def _player_pads(controllers) -> str:
    return ";".join(c.device_path for c in controllers if c.device_path)


def _custom_bezel(config, system: str, rom: Path) -> Path | None:
    bezel = config.get("bezel")
    if bezel == "none":
        return None
    name = rom.name if rom.is_dir() else rom.stem
    if bezel:
        sets = [USER_DECORATIONS / bezel]
    elif USER_DECORATIONS.is_dir():
        sets = sorted(d for d in USER_DECORATIONS.iterdir() if d.is_dir())
    else:
        sets = []
    for directory in sets:
        for png in (directory / "games" / system / f"{name}.png", directory / "games" / f"{name}.png"):
            if png.is_file():
                return png
    return None


@cached_dataclass
class OpenArcadeLoader(Emulator):
    @cached_property
    def hotkeygen_context(self) -> HotkeysContext:
        return {
            "name": "openarcadeloader",
            "keys": {"exit": "/bin/pkill -TERM -x arcade-loader", "coin": "KEY_5"},
        }

    @property
    def handles_bezels(self) -> bool:
        return (
            self.config.get_bool("use_guns")
            or self.config.get("wal_bezel") == "0"
            or _custom_bezel(self.config, str(self.system), self.rom) is not None
        )

    @property
    def execution_path(self) -> Path:
        return WAL_DIR

    def needs_overlayfs(self, _rom: Path, /) -> bool:
        return True

    async def configure(self) -> Command:
        controllers = list(self.controllers)
        if configure_emulator(self.rom):
            controllers = controllers or _es_pads()
            return Command(
                args=[str(WAL_DIR / "arcade-loader"), "gui", "--root", str(WAL_DIR)],
                env={
                    "SDL_GAMECONTROLLERCONFIG": generate_sdl_game_controller_config(controllers),
                    "SDL_JOYSTICK_HIDAPI": "0",
                    "WAL_PLAYER_PADS": _player_pads(controllers),
                },
            )

        ensure_gamescope_links()
        ensure_open_arcade_linux_marker(self.rom)
        WAL_CONFIG.mkdir(parents=True, exist_ok=True)
        top: dict[str, object] = {}
        input_keys: dict[str, object] = {"exit_combo": []}
        env: dict[str, str] = {}

        reshade = self.config.get("wal_reshade")
        if reshade in ("0", "1"):
            top["reshade"] = reshade == "1"
        renderer = self.config.get("wal_renderer")
        if renderer in ("dxvk", "wined3d"):
            top["dxvk"] = renderer == "dxvk"
        mouse_guns = self.config.get("wal_mouse_guns")
        if mouse_guns in ("0", "1"):
            input_keys["guns_mouse"] = mouse_guns == "1"

        border_mode = self.config.get("bordersmode") or "auto"
        if border_mode == "auto":
            border_mode = self.config.get("controllers.guns.bordersmode") or "auto"
        border = {"hidden": "0", "force": "1"}.get(border_mode, "auto")
        override = self.config.get("wal_sinden_border")
        if override in ("auto", "0", "1"):
            border = override
        env["WAL_SINDEN_BORDER"] = border
        env["WAL_SINDEN_BORDER_SIZE"] = str(
            self.config.get("wal_sinden_border_size")
            or self.config.get("controllers.guns.borderssize") or "medium"
        )
        env["WAL_SINDEN_BORDER_COLOR"] = str(
            self.config.get("wal_sinden_border_color")
            or self.config.get("controllers.guns.borderscolor") or "white"
        )
        env["WAL_SINDEN_DETECTED"] = "1" if any(g.needs_borders for g in self.guns) else "0"
        keep_aspect = self.config.get("keep_aspect_ratio")
        if keep_aspect in ("on", "off"):
            env["WAL_KEEP_ASPECT_RATIO"] = "1" if keep_aspect == "on" else "0"

        for option, variable, values in (
            ("wal_scaling", "WAL_SCALING", ("0", "fsr", "sharp")),
            ("wal_shader", "WAL_SHADER", ("0", "crt", "crt-curved", "scanlines")),
            ("wal_fsr_sharpness", "WAL_FSR_SHARPNESS", ("0", "25", "50", "80", "100")),
            ("wal_crt_lines", "WAL_CRT_LINES", ("auto", "224", "240", "288", "360", "480", "540")),
            ("wal_crosshair", "WAL_CROSSHAIR", ("0", "1")),
            ("wal_freeplay", "WAL_FREEPLAY", ("0", "1")),
            ("wal_splitscreen", "WAL_SPLITSCREEN", ("off", "vertical", "horizontal", "monitors", "overlay")),
            ("wal_splitscreen_players", "WAL_SPLITSCREEN_PLAYERS", ("1", "2", "3", "4")),
        ):
            value = self.config.get(option)
            if value in values:
                env[variable] = value
        keyboard = self.config.get("wal_keyboard")
        if keyboard in ("0", "1"):
            input_keys["keyboard_enabled"] = keyboard == "1"

        gamescope = open_arcade_gamescope(
            self.config, self.rom, str(self.system), WAL_DIR,
            {"width": self.resolution.width, "height": self.resolution.height},
            controllers,
        )
        lines = [f"{key}: {json.dumps(value)}" for key, value in top.items()]
        for section, values in (("input", input_keys), ("env", env), ("gamescope", gamescope)):
            if values:
                lines.append(f"{section}:")
                lines.extend(f"  {key}: {json.dumps(value)}" for key, value in values.items())
        layer = WAL_CONFIG / "es-options.yaml"
        layer.write_text("\n".join(lines) + "\n")

        command = [
            str(WAL_DIR / "arcade-loader"), "run", str(self.rom),
            "--root", str(WAL_DIR), "--profile", str(layer),
        ]
        if self.config.get("wal_bezel") == "0":
            command.append("--no-bezel")
        else:
            bezel = _custom_bezel(self.config, str(self.system), self.rom)
            if bezel is not None:
                command.extend(["--bezel", str(bezel)])
        return Command(
            args=command,
            env={
                "SDL_GAMECONTROLLERCONFIG": generate_sdl_game_controller_config(controllers),
                "SDL_JOYSTICK_HIDAPI": "0",
                "WAL_PLAYER_PADS": _player_pads(controllers),
            },
        )
