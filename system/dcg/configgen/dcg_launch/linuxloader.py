from __future__ import annotations

import logging
import os
import re
import subprocess
import shutil
from pathlib import Path
from typing import Final

from evdev import ecodes

from batocera_common.dataclasses import cached_dataclass, cached_property
from batocera_common.paths import CONFIGS
from batocera_launch.command import Command
from batocera_launch.devices.controller import generate_sdl_game_controller_config
from batocera_launch.emulator import Emulator
from batocera_launch.types import HotkeysContext
from dcg_launch.gamescope_links import ensure_gamescope_links
from dcg_launch.gamescope_options import gamescope_args

_logger = logging.getLogger(__name__)
LINUXLOADER_DIR: Final = Path("/userdata/system/dcg/emulators/linuxloader")
LINUXLOADER_CONFIG: Final = CONFIGS / "linuxloader_teknoparrot"

_GAMESCOPE_SWITCHES: Final = {"gamescope_hdr", "gamescope_hdr_itm_enabled"}
_GAMESCOPE_BINARY: Final = Path("/userdata/system/dcg/gamescope/gamescope")

_GUN_BUTTONS: Final = {
    "left": ("BUTTON_1", ecodes.BTN_LEFT),
    "right": ("BUTTON_2", ecodes.BTN_RIGHT),
    "1": ("BUTTON_START", ecodes.BTN_1),
    "middle": ("BUTTON_START", ecodes.BTN_MIDDLE),
    "2": ("COIN", ecodes.BTN_2),
}
_GUN_BUTTONS_WITH_START: Final = {**_GUN_BUTTONS, "middle": ("BUTTON_3", ecodes.BTN_MIDDLE)}
_HALO_GUN_BUTTONS: Final = {
    "left": ("BUTTON_1", ecodes.BTN_LEFT),
    "right": ("BUTTON_2", ecodes.BTN_RIGHT),
    "middle": ("BUTTON_3", ecodes.BTN_MIDDLE),
    "1": ("BUTTON_START", ecodes.BTN_1),
    "2": ("COIN", ecodes.BTN_2),
}

# Deal or No Deal: case, DEAL, NO DEAL, and Double Deal.
_PAD_DOND: Final = {"b": "BUTTON_1", "y": "BUTTON_2", "a": "BUTTON_3", "x": "BUTTON_4"}
_PAD_COMMON: Final = {"start": "BUTTON_START", "select": "COIN", "r3": "TEST_BUTTON", "l3": "BUTTON_SERVICE"}
_PAD_DRIVING: Final = {
    "y": "BUTTON_1", "b": "BUTTON_2", "a": "BUTTON_3", "up": "BUTTON_UP", "down": "BUTTON_DOWN",
}
_WHEEL_DRIVING: Final = {**_PAD_DRIVING, "pageup": "BUTTON_2", "pagedown": "BUTTON_3"}
_PAD_MOTOGP: Final = {"up": "BUTTON_7", "down": "BUTTON_8"}
_TANK_FIRE: Final = {"BUTTON_LEFT": ('pageup', 'x'), "BUTTON_RIGHT": ('pagedown', 'y')}
_PAD_TANK: Final = {"a": "BUTTON_1", "b": "BUTTON_2", "up": "BUTTON_UP", "down": "BUTTON_DOWN"}
_PAD_BIKE: Final = {
    "b": "BUTTON_1", "y": "BUTTON_2", "pageup": "BUTTON_3", "pagedown": "BUTTON_4",
    "up": "BUTTON_UP", "down": "BUTTON_DOWN",
}
_PAD_WMMT4: Final = {
    "b": "BUTTON_1", "y": "BUTTON_2", "x": "BUTTON_5",
    "pageup": "BUTTON_4", "pagedown": "BUTTON_3",
}
_BIKE_SHIFT: Final = {"pageup": "PLAYER_2_BUTTON_DOWN", "pagedown": "PLAYER_2_BUTTON_UP"}
_PAD_DEADHEAT: Final = {
    "b": "BUTTON_1", "a": "BUTTON_5", "y": "BUTTON_4", "up": "BUTTON_UP", "down": "BUTTON_DOWN",
}

_PAD_DHRIDERS: Final = {
    "b": "BUTTON_1", "l2": "BUTTON_3", "y": "BUTTON_4", "a": "BUTTON_5",
    "up": "BUTTON_UP", "down": "BUTTON_DOWN",
}
_PAD_JOYSTICK: Final = {"b": "BUTTON_1"}
_PAD_SKYCURSER: Final = {"b": "BUTTON_1", "a": "BUTTON_2", "y": "BUTTON_3"}
_PAD_TMNT: Final = {"a": "BUTTON_1", "b": "BUTTON_2", "x": "BUTTON_3"}
# Marvel Contest of Champions: light, medium, heavy, special.
_PAD_MCOC: Final = {"y": "BUTTON_1", "x": "BUTTON_2", "a": "BUTTON_3", "b": "BUTTON_4"}
_PAD_GHOSTBUSTERS: Final = {
    "b": "BUTTON_1", "a": "BUTTON_2", "y": "BUTTON_3", "up": "BUTTON_UP", "down": "BUTTON_DOWN",
}
_PAD_WOF: Final = {
    "b": "BUTTON_1", "a": "BUTTON_1", "left": "BUTTON_LEFT", "right": "BUTTON_RIGHT",
    "up": "BUTTON_UP", "down": "BUTTON_DOWN",
}
_PAD_THEACT: Final = {
    "b": "BUTTON_1", "a": "BUTTON_1", "left": "BUTTON_LEFT", "right": "BUTTON_RIGHT",
}
_PAD_GOLDCAPTAIN: Final = {
    "b": "BUTTON_1", "a": "BUTTON_2", "left": "BUTTON_LEFT", "right": "BUTTON_RIGHT",
}
_PAD_PIRATEREVENGE: Final = {
    "b": "BUTTON_1", "a": "BUTTON_2", "x": "BUTTON_3",
    "pageup": "BUTTON_4", "pagedown": "BUTTON_5",
    "left": "BUTTON_LEFT", "right": "BUTTON_RIGHT",
}
_PAD_SPEEDDRIVER: Final = {
    "b": "BUTTON_1", "x": "BUTTON_2", "pageup": "BUTTON_4", "pagedown": "BUTTON_5",
}

# Speed Driver 2, 3 and 4 (one seat): BUTTON_4 is their gear up, BUTTON_5 down.
_PAD_SPEEDDRIVER234: Final = {
    "b": "BUTTON_1",
    "x": "BUTTON_2",
    "pageup": "BUTTON_5",
    "pagedown": "BUTTON_4",
}

# Speed Rider 1 and 2: BUTTON_1 is the bike's start/turbo button.
_PAD_SPEEDRIDER: Final = {
    "b": "BUTTON_1",
}

# Gaelco: b the view, y the siren (Tokyo Cop), R1/L1 the gear up/down
# (Tuning Race: player 2's up and down, the driving games' gears).
_PAD_GAELCO: Final = {
    'b': 'BUTTON_2',
    'y': 'BUTTON_1',
    'pagedown': 'PLAYER_2_BUTTON_UP',
    'pageup': 'PLAYER_2_BUTTON_DOWN',
}

_DIRECTIONS: Final = ("up", "down", "left", "right")
_POINTER_BUTTONS: Final = {
    "BUTTON_1": ecodes.BTN_LEFT, "BUTTON_2": ecodes.BTN_RIGHT, "BUTTON_3": ecodes.BTN_MIDDLE,
}
_EVENT_RE: Final = re.compile(r"^/dev/input/event(\d+)$")


def _detect_batocera_version() -> int | None:
    try:
        result = subprocess.run(
            ["batocera-es-swissknife", "--version"], capture_output=True, text=True, check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    match = re.search(r"^\s*(\d+)", result.stdout)
    return int(match.group(1)) if match else None


def _pointers(guns: list, /) -> list[tuple[str, str, set[int]]]:
    import evdev
    import pyudev

    context = pyudev.Context()
    gun_nodes = {gun.node for gun in guns}
    gun_paths = set()
    for node in gun_nodes:
        try:
            gun_paths.add(pyudev.Devices.from_device_file(context, node).properties.get("ID_PATH"))
        except OSError:
            continue
    gun_paths.discard(None)

    found: list[tuple[bool, int, str, str, set[int]]] = []
    for device in context.list_devices(subsystem="input"):
        node = device.device_node
        match = _EVENT_RE.match(node) if node else None
        props = device.properties
        if match is None or node in gun_nodes or props.get("ID_INPUT_GUN") == "1":
            continue
        if props.get("ID_INPUT_MOUSE") != "1" and props.get("ID_INPUT_TOUCHPAD") != "1":
            continue
        if props.get("ID_PATH") in gun_paths:
            continue
        virtual = (props.get("DEVPATH") or "").startswith("/devices/virtual/input/")
        if virtual and any(props.get(prop) == "1" for prop in (
            "ID_INPUT_KEYBOARD", "ID_INPUT_TOUCHSCREEN", "ID_INPUT_TABLET",
        )):
            continue
        try:
            caps = evdev.InputDevice(node).capabilities()
        except OSError:
            continue
        relative = set(caps.get(ecodes.EV_REL, []))
        absolute = {code if isinstance(code, int) else code[0] for code in caps.get(ecodes.EV_ABS, [])}
        if {ecodes.REL_X, ecodes.REL_Y} <= relative:
            axis = "REL"
        elif {ecodes.ABS_X, ecodes.ABS_Y} <= absolute:
            axis = "ABS"
        else:
            continue
        found.append((virtual, int(match.group(1)), node, axis, set(caps.get(ecodes.EV_KEY, []))))
    return [(node, axis, keys) for _, _, node, axis, keys in sorted(found)]


def _flattened_links(kind: str, dirs: list[Path], /) -> Path | None:
    """Links to the libraries whose symlinks an archive flattened into small
    files holding their target's name, in a directory of their own (the
    rom may be a read-only squashfs)."""
    links = Path('/tmp') / f'linuxloader-{kind}-libs'
    shutil.rmtree(links, ignore_errors=True)
    made = False
    for directory in dirs:
        for path in directory.glob('*.so*'):
            try:
                if path.is_symlink() or not path.is_file() or path.stat().st_size >= 128:
                    continue
                target = path.read_text(errors='replace').strip()
                if not target or '/' in target or not (directory / target).is_file():
                    continue
                links.mkdir(parents=True, exist_ok=True)
                link = links / path.name
                if not link.exists():
                    link.symlink_to(directory / target)
                    made = True
            except OSError as e:
                _logger.warning('linuxloader: cannot link %s (%s)', path, e)
    return links if made else None


def _fix_pt2_sound_daemon(game_dir: Path, /) -> None:
    link = game_dir / "pt2snd"
    if not (game_dir / "pt2s_g11").is_file() or not link.exists():
        return
    try:
        if not link.is_symlink() and link.stat().st_size < 64:
            target = link.read_text(errors="replace").strip()
            if target and "/" not in target and (game_dir / target).is_file():
                link.unlink()
                link.symlink_to(target)
                _logger.info("linuxloader: %s -> %s restored", link, target)
        daemon = link.resolve()
        if not os.access(daemon, os.X_OK):
            daemon.chmod(daemon.stat().st_mode | 0o111)
            _logger.info("linuxloader: %s made executable", daemon)
    except OSError as error:
        _logger.warning("linuxloader: cannot repair %s (%s), the game will have no sound", link, error)


def _game_kind(rom: Path, /) -> str:
    name = rom.name.lower()
    flat = re.sub(r"[^a-z0-9]", "", name)
    if "halo" in name:
        return "halo"
    if "theact" in flat:
        return "theact"
    if "goldcaptain" in flat:
        return "goldcaptain"
    if "piraterevenge" in flat:
        return "piraterevenge"
    # IGS drum, piano, fish and E2100 games use linuxloader's own input.
    # This includes We Dancing Online 2, Panda Family and EZ Touch, whose
    # cabinet packages need their runtime libraries added to LD_LIBRARY_PATH.
    if any(k in flat for k in (
        "percussionmaster", "rockfever", "muzibox", "fishhunter",
        "oceanparty", "demonhunter", "heroofrobots", "wedancing", "pandafamily", "eztouch",
        "iqparadise", "iqnet", "vibraphone",
    )) or flat.startswith("scratch"):
        return "igsown"
    if re.search(r'speeddriver[234]', re.sub(r'[^a-z0-9]', '', name)):
        return 'speeddriver234'
    if 'powertruck' in flat:
        return 'speeddriver234'
    if 'speedrider' in flat:
        return 'speedrider'
    if "speeddriver" in flat:
        return "speeddriver"
    if "bowlorama" in flat:
        return "bowl"
    if "gogostrike" in flat:
        return "gogostrike"
    if "orangecountychoppers" in flat or "occpinball" in flat:
        return "occpinball"
    if "skycurser" in flat:
        return "skycurser"
    if "templerun" in flat:
        return "templerun"
    if "seawolf" in flat:
        return "seawolf"
    if "tokyocop" in flat or "ringriders" in flat or "ringraiders" in flat or "tuningrace" in flat:
        return "gaelco"
    if "teenage mutant ninja turtles" in name or "tmnt" in name:
        return "tmnt"
    if "contestofchampions" in flat or "mcoc" in flat:
        return "mcoc"
    if "ghostbusters" in flat:
        return "ghostbusters"
    if "spaceinvadersfrenzy" in flat:
        return "gun"
    if "worldslargestpacman" in flat:
        return "joystick"
    if "centipede" in name:
        return "centipede"
    if "minecraft" in name:
        return "minecraft"
    # Nitro Trucks reads the keyboard and first pad or wheel itself.
    if "nitrotrucks" in flat:
        return "nitrotrucks"
    if "cruis" in name or "superbikes" in flat:
        return "driving"
    if "motogp" in flat:
        return "motogp"
    # Gundam: Bonds of the Battlefield (Namco ES1): linuxloader reads the
    # pad itself (twin levers on the sticks, pedals on the triggers); no
    # gun or pointer on its lever buttons.
    if "senjonokizuna" in flat or ("gundam" in flat and ("bonds" in flat or "kizuna" in flat)):
        return "gundam"
    if re.search(r"(maximumtune|wmmt|wmn)[45]", re.sub(r"[^a-z0-9]", "", name)):
        return "wmmt4"
    # Wangan Midnight Maximum Tune 3 uses the same panel as 4.
    if "wangan" in name or "maximum tune" in name:
        return "wmmt4"
    if "nirin" in name:
        return "bike"
    if "deadheatriders" in flat or "dhriders" in flat:
        return "dhriders"
    if "deadheat" in flat or "maximumheat" in flat:
        return "deadheat"
    if "tanktanktank" in flat:
        return "tank"
    if "counterstrike" in flat or "csneo" in flat:
        return "csneo"
    if "doodlejump" in flat:
        return "doodlejump"
    if "dealornodeal" in flat or "dealornotdeal" in flat:
        return "dond"
    if "galaga" in name or "pac" in name or "panther" in name:
        return "joystick"
    if "fortune" in name:
        return "wof"
    return "gun"


def _pad_input(pad, name: str, /, *, digital: bool) -> str | None:
    inp = pad.inputs.get(name)
    if inp is None:
        return None
    device = pad.device_path
    if inp.type == "button" and inp.code is not None:
        return f"{device}:KEY:{inp.code}"
    if inp.type == "hat":
        vertical = inp.value in ("1", "4")
        axis = ecodes.ABS_HAT0X + int(inp.id) * 2 + int(vertical)
        return f"{device}:ABS:{axis}:{'MIN' if inp.value in ('1', '8') else 'MAX'}"
    if inp.type == "axis" and inp.code is not None:
        if digital:
            return f"{device}:ABS:{inp.code}:{'MIN' if int(inp.value) < 0 else 'MAX'}"
        relaxed = pad.get_mapping_axis_relaxed_values().get(name)
        return f"{device}:{'ABS_NEG' if relaxed and relaxed['reversed'] else 'ABS'}:{inp.code}"
    return None


def _stick_direction(pad, direction: str, /) -> str | None:
    source = _pad_input(
        pad, "joystick1up" if direction in ("up", "down") else "joystick1left", digital=True,
    )
    if source is None or ":ABS:" not in source or direction in ("up", "left"):
        return source
    return source[:-3] + ("MAX" if source.endswith("MIN") else "MIN")


def _set(evdev: dict[str, str], key: str, value: str | None, /) -> None:
    if value is not None and key not in evdev:
        evdev[key] = value


def _setup_pad(evdev: dict[str, str], kind: str, nplayer: int, pad, /, *, wheel: bool = False) -> None:
    player = f"PLAYER_{nplayer}_"
    for name, action in _PAD_COMMON.items():
        key = action if action.startswith("TEST") else player + action
        if nplayer == 1 or not action.startswith("TEST"):
            _set(evdev, key, _pad_input(pad, name, digital=True))

    if kind == "speeddriver":
        if nplayer > 2:
            return
        first = (nplayer - 1) * 3
        _set(evdev, f"ANALOGUE_{first + 1}", _pad_input(pad, "joystick1left", digital=False))
        _set(evdev, f"ANALOGUE_{first + 2}", _pad_input(pad, "r2", digital=False))
        _set(evdev, f"ANALOGUE_{first + 3}", _pad_input(pad, "l2", digital=False))
        for name, action in _PAD_SPEEDDRIVER.items():
            _set(evdev, player + action, _pad_input(pad, name, digital=True))
    elif kind in ('speeddriver234', 'speedrider'):
        if nplayer != 1:
            return
        _set(evdev, 'ANALOGUE_1', _pad_input(pad, 'joystick1left', digital=False))
        _set(evdev, 'ANALOGUE_2', _pad_input(pad, 'r2', digital=False))
        _set(evdev, 'ANALOGUE_3', _pad_input(pad, 'l2', digital=False))
        for name, action in (_PAD_SPEEDDRIVER234 if kind == 'speeddriver234' else _PAD_SPEEDRIDER).items():
            _set(evdev, player + action, _pad_input(pad, name, digital=True))
        for direction in _DIRECTIONS:
            _set(evdev, player + 'BUTTON_' + direction.upper(), _pad_input(pad, direction, digital=True))
    elif kind in ("driving", "motogp", "bike", "deadheat", "dhriders", "tank", "wmmt4"):
        if nplayer != 1:
            return
        _set(evdev, "ANALOGUE_1", _pad_input(pad, "joystick1left", digital=False))
        _set(evdev, "ANALOGUE_2", _pad_input(pad, "r2", digital=False))
        if kind == "dhriders":
            for name, action in _PAD_DHRIDERS.items():
                _set(evdev, player + action, _pad_input(pad, name, digital=True))
            return
        if kind == 'deadheat':
            for name, action in _PAD_DEADHEAT.items():
                _set(evdev, player + action, _pad_input(pad, name, digital=True))
            # The brake button: x and L2 (a wheel's brake pedal) both.
            brake = (_pad_input(pad, 'x', digital=True), _pad_input(pad, 'l2', digital=True))
            _set(evdev, player + 'BUTTON_3', ','.join(dict.fromkeys(b for b in brake if b)) or None)
            for name, key in _BIKE_SHIFT.items():
                _set(evdev, key, _pad_input(pad, name, digital=True))
            return
        _set(evdev, 'ANALOGUE_3', _pad_input(pad, 'l2', digital=False))
        if kind == "motogp":
            for name, action in _PAD_MOTOGP.items():
                _set(evdev, player + action, _pad_input(pad, name, digital=True))
            return
        if kind == 'tank':
            for name, action in _PAD_TANK.items():
                _set(evdev, player + action, _pad_input(pad, name, digital=True))
            for action, names in _TANK_FIRE.items():
                sources = (_pad_input(pad, name, digital=True) for name in names)
                _set(evdev, player + action, ','.join(dict.fromkeys(s for s in sources if s)) or None)
            return
        if kind == "bike":
            for name, action in _PAD_BIKE.items():
                _set(evdev, player + action, _pad_input(pad, name, digital=True))
            return
        if kind == "wmmt4":
            for name, action in _PAD_WMMT4.items():
                _set(evdev, player + action, _pad_input(pad, name, digital=True))
            return
        mapping = _WHEEL_DRIVING if wheel else _PAD_DRIVING
        for name, action in mapping.items():
            _set(evdev, player + action, _pad_input(pad, name, digital=True))
    elif kind == "ghostbusters":
        _set(evdev, f"ANALOGUE_{nplayer * 2 - 1}", _pad_input(pad, "joystick1left", digital=False))
        _set(evdev, f"ANALOGUE_{nplayer * 2}", _pad_input(pad, "joystick1up", digital=False))
        for name, action in _PAD_GHOSTBUSTERS.items():
            _set(evdev, player + action, _pad_input(pad, name, digital=True))
    elif kind == "theact":
        if nplayer != 1:
            return
        _set(evdev, "ANALOGUE_1", _pad_input(pad, "joystick1left", digital=False))
        for name, action in _PAD_THEACT.items():
            _set(evdev, player + action, _pad_input(pad, name, digital=True))
    elif kind == "goldcaptain":
        if nplayer != 1:
            return
        _set(evdev, "ANALOGUE_1", _pad_input(pad, "joystick1left", digital=False))
        for name, action in _PAD_GOLDCAPTAIN.items():
            _set(evdev, player + action, _pad_input(pad, name, digital=True))
    elif kind == "gaelco":
        if nplayer != 1:
            return
        _set(evdev, "ANALOGUE_1", _pad_input(pad, "joystick1left", digital=False))
        _set(evdev, "ANALOGUE_2", _pad_input(pad, "r2", digital=False))
        _set(evdev, "ANALOGUE_3", _pad_input(pad, "l2", digital=False))
        for name, action in _PAD_GAELCO.items():
            key = action if action.startswith("PLAYER_") else player + action
            _set(evdev, key, _pad_input(pad, name, digital=True))
    elif kind == "piraterevenge":
        if nplayer != 1:
            return
        _set(evdev, "ANALOGUE_1", _pad_input(pad, "joystick1left", digital=False))
        for name, action in _PAD_PIRATEREVENGE.items():
            _set(evdev, player + action, _pad_input(pad, name, digital=True))
    elif kind == "wof":
        if nplayer != 1:
            return
        _set(evdev, "ANALOGUE_3", _pad_input(pad, "joystick1left", digital=False))
        for name, action in _PAD_WOF.items():
            _set(evdev, player + action, _pad_input(pad, name, digital=True))
    elif kind == "doodlejump":
        if nplayer != 1:
            return
        for direction in ("left", "right"):
            sources = (_pad_input(pad, direction, digital=True), _stick_direction(pad, direction))
            _set(evdev, player + "BUTTON_" + direction.upper(), ",".join(dict.fromkeys(s for s in sources if s)) or None)
    elif kind == "dond":
        if nplayer != 1:
            return
        _set(evdev, "ANALOGUE_5", _pad_input(pad, "joystick1left", digital=False))
        _set(evdev, "ANALOGUE_6", _pad_input(pad, "joystick1up", digital=False))
        for name, action in _PAD_DOND.items():
            source = _pad_input(pad, name, digital=True)
            key = player + action
            if source is not None:
                evdev[key] = f"{evdev[key]},{source}" if key in evdev else source
    elif kind == "skycurser":
        for name, action in _PAD_SKYCURSER.items():
            _set(evdev, player + action, _pad_input(pad, name, digital=True))
        for direction in _DIRECTIONS:
            sources = (_pad_input(pad, direction, digital=True), _stick_direction(pad, direction))
            _set(
                evdev, player + "BUTTON_" + direction.upper(),
                ",".join(dict.fromkeys(source for source in sources if source)) or None,
            )
    elif kind in ("joystick", "tmnt"):
        mapping = _PAD_TMNT if kind == "tmnt" else _PAD_JOYSTICK
        for name, action in mapping.items():
            _set(evdev, player + action, _pad_input(pad, name, digital=True))
        for direction in _DIRECTIONS:
            sources = (_pad_input(pad, direction, digital=True), _stick_direction(pad, direction))
            _set(
                evdev, player + "BUTTON_" + direction.upper(),
                ",".join(dict.fromkeys(source for source in sources if source)) or None,
            )
        if kind == "tmnt" and nplayer == 1:
            _set(evdev, "VOLUME_UP", _pad_input(pad, "pageup", digital=True))
            _set(evdev, "VOLUME_DOWN", _pad_input(pad, "pagedown", digital=True))
    elif kind == "mcoc":
        for name, action in _PAD_MCOC.items():
            _set(evdev, player + action, _pad_input(pad, name, digital=True))
        for direction in _DIRECTIONS:
            sources = (_pad_input(pad, direction, digital=True), _stick_direction(pad, direction))
            _set(evdev, player + "BUTTON_" + direction.upper(), ",".join(dict.fromkeys(s for s in sources if s)) or None)
        if nplayer == 1:
            _set(evdev, "VOLUME_UP", _pad_input(pad, "pageup", digital=True))
            _set(evdev, "VOLUME_DOWN", _pad_input(pad, "pagedown", digital=True))


@cached_dataclass
class LinuxLoader(Emulator):
    @cached_property
    def hotkeygen_context(self) -> HotkeysContext:
        return {"name": "linuxloader", "keys": {"exit": "KEY_ESC", "coin": "KEY_5"}}

    @property
    def handles_bezels(self) -> bool:
        return True

    def needs_overlayfs(self, _rom: Path, /) -> bool:
        return True

    @cached_property
    def in_game_ratio(self) -> float:
        return 16 / 9

    @property
    def execution_path(self) -> Path:
        return LINUXLOADER_DIR

    def _gamescope_command(
        self,
        command: list[str],
        /,
        *,
        default_nested: tuple[str, str] | None = None,
        fullscreen: bool = False,
        default_scaler: bool = False,
        default_filter: bool = False,
    ) -> list[str]:
        args = gamescope_args(
            self.config,
            {"width": self.resolution.width, "height": self.resolution.height},
        )
        backend = str(self.config.get("gamescope_backend") or "").lower()
        if backend in ("sdl", "drm"):
            args[:0] = ["--backend", backend]

        if default_nested and not self.config.get("gamescope_nested_resolution"):
            args.extend(["-w", default_nested[0], "-h", default_nested[1]])
        if fullscreen and not self.config.get("gamescope_windows_mode"):
            args.append("-f")
        if default_scaler and not self.config.get("gamescope_scaler"):
            args.extend(["-S", "fit"])
        if default_filter and not self.config.get("gamescope_filter"):
            args.extend(["-F", "linear"])

        gamescope_binary = _GAMESCOPE_BINARY
        if not gamescope_binary.is_file():
            system_binary = shutil.which("gamescope")
            if system_binary:
                gamescope_binary = Path(system_binary)
            else:
                raise FileNotFoundError(
                    f"Gamescope executable not found at {_GAMESCOPE_BINARY} or on PATH"
                )
        return [str(gamescope_binary), *args, "--", *command]

    def _gamescope_options_set(self) -> bool:
        return any(
            str(self.config.get(key) or "") != ""
            and not (key in _GAMESCOPE_SWITCHES and self.config.get(key) == "0")
            and not (key == "gamescope_backend" and self.config.get(key) == "auto")
            for key in self.config.keys()
            if key.startswith("gamescope_")
        )

    def _csneo(self, rom: Path, game_dir: Path, /) -> Command:
        """Run Counter Strike NEO directly with its cabinet runtime."""
        linux = game_dir / "csneo2" / "linux"
        lib = game_dir / "csneo2" / "lib"
        runtime = game_dir / "csneo2" / "shim"

        axis = Path("/tmp/csneo-axis")
        (axis / "etc").mkdir(parents=True, exist_ok=True)
        (axis / "lib").mkdir(parents=True, exist_ok=True)
        for name in ("libaxis_xercesc.so.0", "libaxis2_transport.so.0"):
            link = axis / "lib" / name
            link.unlink(missing_ok=True)
            link.symlink_to(lib / name)
        (axis / "etc" / "axiscpp.conf").write_text(
            f"XMLParser:{axis}/lib/libaxis_xercesc.so.0\n"
            f"Transport_http:{axis}/lib/libaxis2_transport.so.0\n"
        )

        preload = [
            runtime / "libcsneo_display.so",
            lib / "libSDL-1.2.so.0",
            runtime / "libCg.so",
            runtime / "libCgGL.so",
            Path("/lib32/libGLU.so.1"),
        ]
        openal = Path("/lib32/libopenal.so.1")
        if openal.exists():
            preload.append(openal)

        command = [
            str(lib / "ld-linux.so.2"),
            "--preload", ":".join(str(path) for path in preload),
            "--library-path", ":".join(["/lib32", "/lib32/pulseaudio", str(lib), str(linux)]),
            "./hlds_amd", "-game", "czero", "-console", "-norestart",
        ]

        saves = Path("/userdata/saves") / str(self.system) / rom.stem / "players"
        saves.mkdir(parents=True, exist_ok=True)
        os.chdir(linux)
        return Command(
            args=command,
            env={
                "AXISCPP_DEPLOY": str(axis),
                "CSNEO_SAVE_DIR": str(saves),
                "LIBGL_DRIVERS_PATH": "/lib32/dri:/usr/lib/dri",
                "SPA_PLUGIN_DIR": "/lib32/spa-0.2:/usr/lib/spa-0.2",
                "PIPEWIRE_MODULE_DIR": "/lib32/pipewire-0.3:/usr/lib/pipewire-0.3",
            },
        )

    def _seawolf(self, game_dir: Path, controllers, /) -> Command:
        """Run Sea Wolf: The Next Mission from its cabinet directory."""
        os.chdir(game_dir)
        return Command(
            args=[str(LINUXLOADER_DIR / "linuxloader_freebsd"), "./seawolf"],
            env={
                "LD_LIBRARY_PATH": ":".join([
                    str(game_dir / "lib"), "/lib32/pulseaudio", "/lib32",
                    "/lib32/extralibs", str(LINUXLOADER_DIR),
                ]),
                "LIBGL_DRIVERS_PATH": "/lib32/dri:/usr/lib/dri",
                "SPA_PLUGIN_DIR": "/lib32/spa-0.2:/usr/lib/spa-0.2",
                "PIPEWIRE_MODULE_DIR": "/lib32/pipewire-0.3:/usr/lib/pipewire-0.3",
                "SDL_GAMECONTROLLERCONFIG": generate_sdl_game_controller_config(controllers),
                "SDL_JOYSTICK_HIDAPI": "0",
            },
        )

    async def configure(self) -> Command:
        rom = self.rom
        game_dir = rom if rom.is_dir() else rom.parent
        kind = _game_kind(rom)
        ensure_gamescope_links()
        if kind == "csneo" and (game_dir / "csneo2" / "linux" / "hlds_amd").is_file():
            return self._csneo(rom, game_dir)
        LINUXLOADER_CONFIG.mkdir(parents=True, exist_ok=True)
        config_file = LINUXLOADER_CONFIG / "linuxloader.ini"

        conf: dict[str, dict[str, str]] = {
            "Display": {
                "WIDTH": str(self.resolution.width),
                "HEIGHT": str(self.resolution.height),
                "FULLSCREEN": "1" if "nerf" in rom.name.lower()
                or "bigbuckhunterpro" in re.sub(r"[^a-z]", "", rom.name.lower()) else "0",
                "BORDER_ENABLED": "false",
                "ROTATE_VERTICAL": "1" if (
                    self.config.get_bool("linuxloader_rotate")
                    or self.resolution.height > self.resolution.width
                ) else "0",
                "BEZEL_ENABLED": "0" if (
                    self.config.get("linuxloader_bezel") == "0"
                    or self.resolution.height > self.resolution.width
                ) else "-1",
                "KEEP_ASPECT_RATIO": "0" if self.config.get("keep_aspect_ratio") == "off" else "1",
            },
            "Input": {"INPUT_MODE": "2"},
            "CrossHairs": {"ENABLE_CROSSHAIRS": "1" if self.config.get_bool("linuxloader_crosshair") else "0"},
            "EVDEV": {},
        }
        evdev = conf["EVDEV"]
        cabinet = str(self.config.get("linuxloader_cabinet") or "0")
        if kind == "nitrotrucks" and cabinet in {str(i) for i in range(1, 9)}:
            conf["Network"] = {"CABINET_NUMBER": cabinet}
        if kind == "bowl":
            conf["Display"].update({"WIDTH": "640", "HEIGHT": "480", "FULLSCREEN": "1"})
        # These Geode games need SDL full-screen scaling.
        if any(k in re.sub(r"[^a-z]", "", rom.name.lower()) for k in ("eztouch", "iqparadise", "iqnet", "percussionmasterkids")):
            conf["Display"]["FULLSCREEN"] = "1"
        # Go Go Strike: liballeg scales its 640x480 screen to full screen.
        if kind == "gogostrike":
            conf["Display"].update({"WIDTH": "640", "HEIGHT": "480"})
        # Orange County Choppers Pinball: its portrait picture turned upright
        # into the full screen.
        if kind == "occpinball":
            conf["Display"]["FULLSCREEN"] = "1"
        if kind == "mcoc":
            conf["Display"]["FULLSCREEN"] = "1"
        guns_enabled = self.config.get_bool("use_guns")
        guns = list(self.guns)
        controllers = list(self.controllers)
        wheels = self.wheels

        max_players = 4 if kind in ("halo", "tmnt") else 1 if kind == "dond" else 2
        gun_players = 0
        if kind in ("gun", "halo", "ghostbusters", "dond") and guns_enabled and guns:
            if any(gun.needs_borders for gun in guns):
                conf["Display"]["BORDER_ENABLED"] = "true"
            for nplayer, gun in enumerate(guns[:max_players], start=1):
                evdev[f"ANALOGUE_{nplayer * 2 - 1}"] = f"{gun.node}:ABS:0"
                evdev[f"ANALOGUE_{nplayer * 2}"] = f"{gun.node}:ABS:1"
                if kind == "halo":
                    buttons = _HALO_GUN_BUTTONS
                elif "1" in gun.buttons:
                    buttons = _GUN_BUTTONS_WITH_START
                else:
                    buttons = _GUN_BUTTONS
                for button, (action, code) in buttons.items():
                    key = f"PLAYER_{nplayer}_{action}"
                    if button in gun.buttons and key not in evdev:
                        evdev[key] = f"{gun.node}:KEY:{code}"
                gun_players = nplayer

        if kind in ("gun", "halo", "ghostbusters", "wof", "dond"):
            pointers = _pointers(guns if guns_enabled else [])
            if kind == "wof":
                pointers = [pointer for pointer in pointers if pointer[1] == "REL"][:1]
            for nplayer, (node, axis, keys) in enumerate(
                pointers[:max_players - gun_players], start=gun_players + 1,
            ):
                evdev[f"ANALOGUE_{nplayer * 2 - 1}"] = (
                    f"{node}:{axis}:{ecodes.ABS_X if axis == 'ABS' else ecodes.REL_X}"
                )
                evdev[f"ANALOGUE_{nplayer * 2}"] = (
                    f"{node}:{axis}:{ecodes.ABS_Y if axis == 'ABS' else ecodes.REL_Y}"
                )
                if kind == "wof":
                    continue
                for action, code in _POINTER_BUTTONS.items():
                    if code in keys:
                        evdev.setdefault(f"PLAYER_{nplayer}_{action}", f"{node}:KEY:{code}")

        # Rockin' Bowl-O-Rama and Go Go Strike read them themselves (their
        # trackball is the left stick, which evdev mode does not turn into a
        # trackball), Orange County Choppers Pinball too (shoulders, triggers
        # and face buttons of its own).
        for nplayer, pad in enumerate(controllers[:max_players] if kind not in ('bowl', 'gogostrike', 'occpinball', 'igsown') else [], start=1):
            if nplayer > gun_players or kind == "dond":
                _setup_pad(
                    evdev,
                    kind,
                    nplayer,
                    pad,
                    wheel=self.config.get_bool("use_wheels") and pad.device_path in wheels,
                )

        if not evdev:
            conf["Input"]["INPUT_MODE"] = "1"

        lines: list[str] = []
        for section, values in conf.items():
            lines.append(f"[{section}]")
            lines.extend(f"{key} = {value}" for key, value in values.items())
            lines.append("")
        config_file.write_text("\n".join(lines))
        _logger.debug("linuxloader config (%s) %s:\n%s", kind, config_file, "\n".join(lines))

        if not (game_dir / "game").is_file() and (game_dir / "pm" / "game").is_file():
            game_dir = game_dir / "pm"
        if (game_dir / "System" / "armyops-bin").is_file():
            game_dir = game_dir / "System"
        if (game_dir / "decaf" / "bin" / "decaf_Linux").is_file():
            game_dir = game_dir / "decaf" / "bin"
        if (game_dir / "game" / "sdlinux").is_file():
            game_dir = game_dir / "game"
        # Speed Driver 3/4, Speed Rider, Power Truck: their game/ (sd3;
        # olympus, the cabinet's /SD4/readwrite beside ../data; SR; pt).
        elif any((game_dir / "game" / exe).is_file() for exe in ("sd3", "olympus", "SR", "pt")):
            game_dir = game_dir / "game"
        elif any((game_dir / "game" / exe).is_file() for exe in (
            "PM2008v2", "RF5v2", "mb", "FHSKLv2-8p",
            "OceanParty", "zombie", "SWIN",
        )):
            game_dir = game_dir / "game"
        elif any((game_dir / "game" / "exe" / exe).is_file() for exe in ("pm3", "child_linux")):
            game_dir = game_dir / "game" / "exe"
        # Speed Rider 2: game/bin_linux beside ../data.
        elif (game_dir / "bin_linux" / "SR").is_file():
            game_dir = game_dir / "bin_linux"
        elif (game_dir / "game" / "bin_linux" / "speedrider2").is_file():
            game_dir = game_dir / "game" / "bin_linux"
        # Gaelco: Ring Riders' and Tuning Race's salidas on the cabinet's disk.
        for salidas in ('home/joc2001/joc2003/salidas', 'home/joc2001/joc2004/salidas'):
            if any((game_dir / salidas / exe).is_file() for exe in ('gameport', 'car')):
                game_dir = game_dir / salidas
                break
        _fix_pt2_sound_daemon(game_dir)

        if kind == "templerun" and (game_dir / "tr").is_file():
            os.chdir(game_dir)
            return Command(
                args=[str(LINUXLOADER_DIR / "linuxloader_freebsd"), "./tr"],
                env={
                    "LD_LIBRARY_PATH": ":".join([
                        str(game_dir / "lib"), "/lib32/pulseaudio", "/lib32",
                        "/lib32/extralibs", str(LINUXLOADER_DIR),
                    ]),
                    "LIBGL_DRIVERS_PATH": "/lib32/dri:/usr/lib/dri",
                    "SPA_PLUGIN_DIR": "/lib32/spa-0.2:/usr/lib/spa-0.2",
                    "PIPEWIRE_MODULE_DIR": "/lib32/pipewire-0.3:/usr/lib/pipewire-0.3",
                    "FBSD_ROTATE": "" if (
                        self.config.get_bool("linuxloader_rotate")
                        or self.resolution.height > self.resolution.width
                    ) else "ccw",
                    "FBSD_BEZEL": "0" if (
                        self.config.get("linuxloader_bezel") == "0"
                        or self.resolution.height > self.resolution.width
                    ) else "bezel.png",
                    "SDL_GAMECONTROLLERCONFIG": generate_sdl_game_controller_config(controllers),
                    "SDL_JOYSTICK_HIDAPI": "0",
                },
            )

        if kind == "seawolf" and (game_dir / "seawolf").is_file():
            return self._seawolf(game_dir, controllers)

        command = [str(LINUXLOADER_DIR / "linuxloader"), "-g", str(game_dir), "-c", str(config_file)]
        if self.config.get_bool("linuxloader_test"):
            command.append("-t")

        version = _detect_batocera_version()
        library_dirs = ["/lib32/pulseaudio", "/lib32", "/lib32/extralibs", str(game_dir / "lib")]
        if kind == "speeddriver":
            library_dirs.append(str(game_dir / "lib_extra"))
        if kind in ('speeddriver234', 'speedrider'):
            # lib/ before Batocera's: its libpcsclite.so.1 is a stub without
            # the SCardCancelTransaction/SCardSetTimeout libcasmcard links.
            library_dirs.remove(str(game_dir / 'lib'))
            library_dirs.insert(0, str(game_dir / 'lib'))
            # Speed Rider's disk dump keeps legacy libraries in ../lib.
            if game_dir.name == 'bin_linux' and (game_dir / 'SR').is_file():
                library_dirs.insert(0, str(game_dir.parent / 'lib'))
            # Their libraries beside the ELF (Ogre, Scaleform, Cg...), in
            # libso/ and lib_extra/, their flattened links first.
            dirs = [game_dir] + [game_dir / d for d in ('libso', 'lib_extra') if (game_dir / d).is_dir()]
            links = _flattened_links(kind, dirs)
            if links:
                library_dirs.insert(0, str(links))
            library_dirs.extend(str(d) for d in dirs)
        if kind == "igsown":
            # IGS packages: Rock Fever 4 ships runtime/; Panda Family's
            # libIGS_API.so is in runtime/lib. EZ Touch's own uClibc root
            # must not replace the host C++ runtime; its stand-ins are in lib/.
            library_dirs.remove(str(game_dir / "lib"))
            runtime_lib = game_dir / "runtime" / "lib"
            if (runtime_lib / "ld-uClibc.so.0").exists():
                runtime_lib = None
            dirs = [game_dir / "lib", runtime_lib, game_dir / "libso", game_dir / "runtime", game_dir,
                    game_dir.parent / "lib", game_dir.parent / "data" / "so"]
            library_dirs[:0] = [str(d) for d in dirs if d is not None and d.is_dir()]
        if kind == "occpinball":
            # Its lib/ is the cabinet's /game/dynamic/lib, with its glibc.
            library_dirs.remove(str(game_dir / 'lib'))
        if kind == "wmmt4":
            library_dirs.remove(str(game_dir / "lib"))
            library_dirs.insert(0, str(game_dir / "lib"))
        if (game_dir / "n_gun_station_rel_opt_es1").is_file():
            library_dirs.remove(str(game_dir / "lib"))
            library_dirs.insert(0, str(game_dir / "lib"))
        # Extra libraries used only on Batocera 42.
        if version == 42:
            library_dirs.append(str(LINUXLOADER_DIR / "lib"))
        library_dirs.extend(["/lib", "/usr/lib", str(LINUXLOADER_DIR)])
        
        # Go Go Strike's 640x480 window scaled to the screen by gamescope
        # (unless the gamescope option already wraps the command).
        if kind == "gogostrike" and not self.config.get_bool("gamescope"):
            command = self._gamescope_command(
                command,
                default_nested=("640", "480"),
                fullscreen=True,
                default_scaler=True,
                default_filter=True,
            )
        elif (
            self.config.get("gamescope") != "0"
            and not self.config.get_bool("gamescope")
            and self._gamescope_options_set()
        ):
            command = self._gamescope_command(command)

        return Command(
            args=command,
            env={
                "LD_LIBRARY_PATH": ":".join(library_dirs),
                "LIBGL_DRIVERS_PATH": "/lib32/dri:/usr/lib/dri",
                "SPA_PLUGIN_DIR": "/lib32/spa-0.2:/usr/lib/spa-0.2",
                "PIPEWIRE_MODULE_DIR": "/lib32/pipewire-0.3:/usr/lib/pipewire-0.3",
                "SDL_GAMECONTROLLERCONFIG": generate_sdl_game_controller_config(controllers),
                "SDL_JOYSTICK_HIDAPI": "0",
            },
        )