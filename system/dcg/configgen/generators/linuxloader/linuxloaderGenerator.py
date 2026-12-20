from __future__ import annotations

import logging
import os
import re
import sys
import subprocess
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Final

from evdev import ecodes

from configgen import Command
from configgen.batoceraPaths import CONFIGS, mkdir_if_not_exists
from configgen.controller import generate_sdl_game_controller_config
from configgen.exceptions import BatoceraException
from configgen.generators.Generator import Generator
from configgen.utils import bezels as bezelsUtil
from dcg_launch.gamescope_links import ensure_gamescope_links
from dcg_launch.gamescope_options import gamescope_args

if TYPE_CHECKING:
    from configgen.controller import Controller
    from configgen.types import HotkeysContext

_logger = logging.getLogger(__name__)

# Raw Thrills Linux games (Jurassic Park Arcade, Cruis'n Blast, Galaga
# Assault) run natively through linuxloader (lindbergh-loader fork, branch
# "rawthrills").
#
# The rom is the game directory (the one holding the "game" dump), either as
# a plain directory or packed as a .squashfs image. squashfs images are
# read-only: writesToRom() makes configgen mount them with a writable overlay
# kept in /userdata/saves/<system>/<rom name> (logs, settings, calibration).
#
# Controls are set per game kind, from the rom name: gun games (default),
# driving (Cruis'n Blast), joystick (Galaga Assault, Pac-Man Chomp Mania,
# World's Largest Pac-Man, Pink Panther Jewel Heist) and Wheel of Fortune's
# spinner (wof), Doodle Jump's control bar (doodlejump: pushed by the d-pad
# and the left stick), Deal or No Deal's crosshair (dond: a gun or a mouse,
# and the first pad's left stick alongside).
# On every pad, Start starts, Select inserts a coin, R3 is the
# test switch and L3 service.
#
# Angry Birds Arcade is a gun game here: its cabinet fires balls with a
# slingshot at a touch frame, which linuxloader answers with P1's gun (or a
# mouse), each pull of the trigger a hit where it aims.
# Space Invaders Frenzy is a two-player gun game; classify it explicitly so
# its Sinden border and gun devices are included in the generated config.
#
# Driving: a wheel or a pad steers the same way (left stick or wheel, R2 gas,
# L2 brake); the device steering also gets the game's force feedback, a
# wheel's motor force or, on a pad, a rumble (linuxloader picks it from
# ANALOGUE_1).
#
# MotoGP rides the same way (left stick or wheel leans, R2 throttle, L2
# brake); up/down are its volume buttons, the menus' up and down.
#
# The Namco ES1 games run through linuxloader too. Each rom is the cabinet's
# /opt/arcade/exec (a.elf at its top, with data/ and the save directories),
# and lib/ for what Batocera does not carry: sdl12-compat (libSDL-1.2.so.0)
# for Nirin and Dead Heat, a 32-bit libusb-1.0.so.0 for Dead Heat Riders.
#
# Nirin (a motorbike game) drives like the driving games (left stick or
# wheel, R2 gas, L2 brake); its buttons and gears are its own (_PAD_BIKE).
# Dead Heat and Dead Heat Riders steer with the left stick or the wheel and
# accelerate with R2; both brake with their brake switch (L2, and x for
# Dead Heat). Their buttons are their own (_PAD_DEADHEAT,
# _PAD_DHRIDERS). Maximum Heat 3D (Dead Heat's later build) drives as Dead
# Heat.
# Gundam: Bonds of the Battlefield (kind gundam, the station dump with
# n_gun_station_rel_opt_es1) reads the first pad itself through SDL: left
# and right sticks the two levers, L2/R2 the pedals, the face buttons and
# shoulders the levers' buttons; the generator maps only the common buttons
# (Start, Select coin, R3 test, L3 service), no gun or mouse. Its Banapassport
# card is inserted by linuxloader once a play is paid for, and its online
# servers (matching, pilot database) are linuxloader's own.
# Wangan Midnight Maximum Tune 4 (WMN4r at the rom's top) and 5DX+ (WMN5r)
# drive as the driving games (left stick or wheel, R2 gas, L2 brake), their
# buttons and sequential gears their own (_PAD_WMMT4; in 5DX+'s menus the
# gas pedal decides). Its libcurl (32-bit, absent from
# Batocera) is a shim beside linuxloader (wmmt4/): linuxloader answers its
# servers itself.
#
# The Teamplay games (Crossfire Maximum Paintball, Police Trainer 2, Star
# Trek: Voyager) are gun games, their dumps run through the host's dynamic
# linker by the loader. Star Trek: Voyager's service mode (its test switch)
# is started by linuxloader in the game's place, and the game again after it.
# Police Trainer 2 starts its sound daemon itself, "./pt2snd": a copy of the
# dump that lost it (a symlink flattened into a file naming pt2snd.f7, the
# daemon without its executable mode) is repaired before the game starts.
#
# America's Army (Global VR) is a gun game run from its System/ directory
# (armyops-bin); linuxloader serves its cabinet's I/O link and, with the
# CROSSHAIR option, draws a crosshair per gun, its arcade HUD showing none.
# It plays free (no operator menu): FREEPLAY = false gives coins back.
#
# Halo: Fireteam Raven and Centipede Chaos are 64-bit g7 titles: linuxloader
# hands them to linuxloader64, which preloads linuxloader64.so into the game
# by the dynamic linker. It reads the same linuxloader.ini: resolution, gun
# border and, for Halo, the [EVDEV] map below. Centipede reads the keyboard
# and the gamepads itself (the first three pads are players 1 to 3).
#
# Nerf Arcade is a 64-bit Unity game: linuxloader hands it to linuxloader64,
# which runs it under Unity's own Linux player, kept with the game (its
# unity/<version>, see linuxloader's tools/unity-player.sh), with
# linuxloader64.so standing in for its cabinet's I/O board and dongle. It is
# a gun game, two guns; it renders at its cabinet's 1920x1080 only (its shots
# need that size), so it runs fullscreen and Unity scales it to the screen.
#
# Superbikes 3 is one too (its rom holds fnfmega_Data, the player in its
# unity/ and FMOD 1.10's Linux libraries in fnfmega_Data/Plugins/x86_64, see
# linuxloader's docs/superbikes3.md). It rides as the driving games (left
# stick or wheel leans, R2 throttle, L2 or y brake, b view, a music).
#
# Ghostbusters Arcade is a two-player gun game. Its game, g6/, utils/ and
# hasp/ can sit directly in the rom directory; /pm is redirected there.
# Guns and mice aim normally; a pad's left stick aims, b fires, a reloads
# and y is the third gun button. Up/down navigate the operator menus.
#
# Gold Captain (IGS) is a ship shooter steered with a helm: the rom holds
# GoldCaptain and its lib/ (the card reader's libraries), linuxloader stands
# in for its PLX card and the IGS036 behind it (_PAD_GOLDCAPTAIN).
# Pirate Revenge (IGS) is its predecessor: sship and its lib/, the same
# helm, three buttons and two dodges (_PAD_PIRATEREVENGE).
# Speed Driver (IGS) is a two-seat racing game: the rom holds TeknoRaven's
# game/ (sdlinux, sd/, roms/ with its A27 board's ROM, lib_extra/ with IGS's
# SDL_mixer). Each seat drives as the driving games (left stick or wheel,
# R2 gas, L2 brake: ANALOGUE_1-3 seat 1, 4-6 seat 2), b turbo, x view,
# L1/R1 gear down/up (_PAD_SPEEDDRIVER); seat 1's wheel gets the force
# feedback. linuxloader shows seat 1's screen.
# Speed Driver 2, 3 and 4 (IGS) are one seat each: Speed Driver 2's rom is
# its game directory (sd2, lib_extra/), 3's TeknoRaven's game/ (sd3, libso/,
# lib_extra/), 4's the cabinet's /SD4 (game/ with olympus and its libraries,
# data/, readwrite -> game; the libraries Batocera lacks, libjpeg.so.62,
# libpng12.so.0 and an empty libtiff.so.3, in game/lib). They drive as
# Speed Driver (left stick or wheel, R2 gas, L2 brake), b boost, x view,
# L1/R1 gear down/up (_PAD_SPEEDDRIVER234: their gears' buttons are the other
# way round), the d-pad for their menus; the wheel gets the force feedback.
# Power Truck (IGS) is Speed Driver 3's cabinet with a truck: TeknoRaven's
# game/ (pt, its libraries beside it and in lib_extra/, beside ../data),
# driven as they are (b the horn); L1/R1 move its four-position gear lever.
# Speed Rider 1 and 2 (IGS) are bikes: TeknoRaven's game/ (SR, libso/) and
# game/bin_linux (speedrider2, libso/, beside ../data). The left stick
# leans, R2 throttle, L2 brake, b turbo (and start), the d-pad for the
# menus (_PAD_SPEEDRIDER); no force feedback on the cabinet.
# Their archives' flattened symlinks (small files holding their target's
# name) are offered as links in a directory of their own (_flattened_links).
# Percussion Master 2008, Percussion Master 3, Rock Fever 5, MuziBox and Fish
# Hunter SKL 2 (IGS) run on linuxloader's own input (kind igsown: the
# keyboard and up to four pads, as the loader maps them per game; evdev mode
# has two players only). Their roms are TeknoRaven's packages (game/ and
# data/; Fish Hunter's game/): PM2008v2 and RF5v2 in game/ with libso/
# (libcasmcard.so), pm3 in game/exe (game/lib, exe/libso, data/so), mb in
# game/ (game/lib and beside it, its portrait picture turned upright),
# FHSKLv2-8p in game/ (game/lib). The IGS E2100 games too (game/ dumps):
# Ocean Party (OceanParty), Demon Hunter (zombie) and Scratch (SWIN) in
# game/ (game/lib), Hero of Robots in game/exe (child_linux; ../data/so,
# ../lib). Percussion Master 2 / Plus, Rock Fever 4 (runtime/) and We
# Dancing Online 2 (lib/), Panda Family (runtime/lib, lib/), EZ Touch (lib/,
# the mouse its touch screen), Vibraphone (lib/, its data/p0 written): their
# dumps at the image's root. The drums: a pad's shoulders, triggers and
# face buttons; MuziBox's piano: shoulders, triggers, face buttons and the
# d-pad's up/down; Fish Hunter: four seats, the stick or d-pad turns, a or
# R2 fires, firing puts a coin in (free play). Start, Back coin, R3 test.
# Rockin' Bowl-O-Rama (Cosmodog) is a trackball game: the rom is the
# cabinet's /bowl (bowlgold). It runs on linuxloader's own input: the mouse
# or a trackball rolls the ball, and the first pad (SDL) too, its left stick
# the trackball, Start, Back coin, A replay, X scoresheet, Y jukebox, R3 the
# operator menu, L3 a service credit. It draws at 640x480, scaled full
# screen (a larger frame leaves old frames on the screen).
# Go Go Strike (Paokai) is a trackball bowling game: the rom is its
# directory (bowling_usa, img/, lib/ with the Allegro 4.0, HawkNL and
# libstdc++.so.5 it links). It runs on linuxloader's own input: the mouse or
# a trackball rolls the ball (push it up to throw), and the first pad (SDL)
# too, its left stick the trackball, Start or A start, Back coin, R3 the
# setup menu, L3 the bookkeeping; the keyboard's 1 start, 5 coin, z clears
# errors. Its window is Allegro's 640x480, which gamescope scales to the
# screen (4:3).
# Orange County Choppers Pinball (Incredible Technologies) is a pinball for
# a monitor on its side: the rom is its directory (game.bin, pinball/, lib/
# the cabinet's drivers and glibc, kept off the library path; libpq.so.3 and
# libstdc++.so.5 beside game.bin). It runs on linuxloader's own input: the
# first pad's d-pad left/right, shoulders and triggers the flippers, X/B
# nudge the cabinet left/right, Y both, Start start, Back coin, A select, R3
# the operator menu; the keyboard's arrows, z/x, Up, 1, 5, F2. linuxloader
# turns its picture upright into the screen (rotate option: as drawn).
# Skycurser (Byoyoyo) is a GameMaker: Studio shoot'em up: the rom is its
# directory (runner, assets/, lib/ with the OpenAL Soft and OpenSSL 1.0.0
# it links, bezel.png). The game reads the keyboard only; linuxloader turns
# each player's pad into its keys: d-pad or left stick move, b (bottom)
# the shotgun, a (right) the katana, y (left) the weapon switch, Start,
# Select coin, R3 the operator menu. The runner takes the whole screen,
# its 4:3 picture in the bezel's hole.
# Temple Run (Coastal Amusements) is a FreeBSD game: the rom is its
# directory (tr, its data, lib/ with a 32-bit OpenAL), run by
# linuxloader_freebsd from there, not by linuxloader. Its I/O board reads
# the keyboard and the first pad (SDL): d-pad or left stick turn, jump and
# slide, A or Start start, Back coin, R3 the menu, Esc quits. The frame,
# drawn for a portrait monitor, is turned upright unless the rotate option
# is on (a monitor on its side). Both need SDL 1.2, which Batocera does not
# carry: sdl12-compat's libSDL-1.2.so.0 beside linuxloader.
# Sea Wolf: The Next Mission (Coastal Amusements) is a FreeBSD 6 game run the
# same way (seawolf from its directory). Its "cio" I/O board reads the
# keyboard and every pad (SDL): d-pad or left stick turn the periscope, A /
# X / R1 / R2 fire (left), B / Y / L1 / L2 fire (right; also starts), Back
# coin, R3 the menu, Esc quits. 60 frames a second (its clock counts them).
# The Gaelco games (Tokyo Cop, Ring Riders, Gaelco Championship Tuning
# Race) are driving games (left stick or wheel, R2 gas or throttle, L2
# brake), b the view, y Tokyo Cop's siren, R1/L1 Tuning Race's gear up/down
# (_PAD_GAELCO). Tokyo Cop's rom is its salidas directory (gameport at its
# top, save0/ and save1/), Ring Riders' and Tuning Race's the cabinet's disk
# (home/joc2001/joc2003/salidas/gameport, home/joc2001/joc2004/salidas/car,
# Tuning Race's aux partition at the root), run from that salidas; their
# salidas/lib/ holds a libXmu.so.6 stand-in. They live in the gaelco system
# as "<name> (linuxloader).squashfs", emulator linuxloader per game.
#
# World's Largest Pac-Man is a joystick title: no gun inputs are mapped, and
# the d-pad or left stick controls its four directions.
# TMNT has four independent joystick players and Page Up/Page Down volume.

LINUXLOADER_DIR: Final = Path('/userdata/system/dcg/emulators/linuxloader')
LINUXLOADER_CONFIG: Final = CONFIGS / 'linuxloader_teknoparrot'

_GAMESCOPE_SWITCHES: Final = {'gamescope_hdr', 'gamescope_hdr_itm_enabled'}
_GAMESCOPE_BINARY: Final = Path('/userdata/system/dcg/gamescope/gamescope')

# Batocera gun button -> linuxloader evdev input, first match wins. Trigger
# fires; on a Sinden, button 1 (rear right) starts and button 2 (front right)
# inserts a coin; guns without them start with the middle button.
_GUN_BUTTONS: Final = {
    'left': ('BUTTON_1', ecodes.BTN_LEFT),
    'right': ('BUTTON_2', ecodes.BTN_RIGHT),
    '1': ('BUTTON_START', ecodes.BTN_1),
    'middle': ('BUTTON_START', ecodes.BTN_MIDDLE),
    '2': ('COIN', ecodes.BTN_2),
}

# Guns with a button 1 to start with: the middle button is BUTTON_3, the
# gun's third button (Terminator Salvation's grenade, Big Buck World's
# reload by firing off the screen).
_GUN_BUTTONS_WITH_START: Final = {
    **_GUN_BUTTONS,
    'middle': ('BUTTON_3', ecodes.BTN_MIDDLE),
}

# Halo's guns have three buttons: trigger, reload and action. The middle
# button is the action, so only button 1 starts.
_HALO_GUN_BUTTONS: Final = {
    'left': ('BUTTON_1', ecodes.BTN_LEFT),
    'right': ('BUTTON_2', ecodes.BTN_RIGHT),
    'middle': ('BUTTON_3', ecodes.BTN_MIDDLE),
    '1': ('BUTTON_START', ecodes.BTN_1),
    '2': ('COIN', ecodes.BTN_2),
}

# Deal or No Deal: b (bottom) presses the case under the crosshair, y (left)
# is DEAL, a (right) NO DEAL, x (top) the panel's start (Double Deal).
_PAD_DOND: Final = {
    'b': 'BUTTON_1',
    'y': 'BUTTON_2',
    'a': 'BUTTON_3',
    'x': 'BUTTON_4',
}

# Pad buttons common to all games (es input name -> linuxloader input,
# PLAYER_n_ prefixed unless it starts with TEST).
_PAD_COMMON: Final = {
    'start': 'BUTTON_START',
    'select': 'COIN',
    'r3': 'TEST_BUTTON',
    'l3': 'BUTTON_SERVICE',
}

# Driving: y (left face button) brakes, b (bottom) changes the view, a
# (right) the music, up/down the volume (the menus' up and down).
_PAD_DRIVING: Final = {
    'y': 'BUTTON_1',
    'b': 'BUTTON_2',
    'a': 'BUTTON_3',
    'up': 'BUTTON_UP',
    'down': 'BUTTON_DOWN',
}

# Wheels also change the view and the music with their paddles.
_WHEEL_DRIVING: Final = {**_PAD_DRIVING, 'pageup': 'BUTTON_2', 'pagedown': 'BUTTON_3'}

# MotoGP: up/down are the volume buttons (BUTTON_7/8 in the loader), the
# menus' up and down.
_PAD_MOTOGP: Final = {
    'up': 'BUTTON_7',
    'down': 'BUTTON_8',
}

# Tank! Tank! Tank!: the cabinet's wheel on the left stick, its two pedals
# on R2/L2 (as a driving game's), L1 or x (top face button) the left fire
# button and R1 or y (left) the right one (player 1's left and right
# switches on the cabinet, _TANK_FIRE), a (right) Enter and b (bottom) the
# safety button; up/down move in the menus.
_TANK_FIRE: Final = {'BUTTON_LEFT': ('pageup', 'x'), 'BUTTON_RIGHT': ('pagedown', 'y')}
_PAD_TANK: Final = {
    'a': 'BUTTON_1',
    'b': 'BUTTON_2',
    'up': 'BUTTON_UP',
    'down': 'BUTTON_DOWN',
}

# Nirin: b (bottom face button) is Enter (BUTTON_1), y (left) changes the
# view (BUTTON_2), L1/R1 (a wheel's paddles too) shift up and down
# (BUTTON_3, BUTTON_4); up/down move in the menus, L3 is the service button.
_PAD_BIKE: Final = {
    'b': 'BUTTON_1',
    'y': 'BUTTON_2',
    'pageup': 'BUTTON_3',
    'pagedown': 'BUTTON_4',
    'up': 'BUTTON_UP',
    'down': 'BUTTON_DOWN',
}

# Wangan Midnight Maximum Tune 4: b (bottom face button) is Enter
# (BUTTON_1), y (left) changes the view (BUTTON_2), x (top) is the intrude
# button (BUTTON_5); L1/R1 (a wheel's paddles too) shift down and up
# (BUTTON_4, BUTTON_3), linuxloader working the cabinet's H shifter.
_PAD_WMMT4: Final = {
    'b': 'BUTTON_1',
    'y': 'BUTTON_2',
    'x': 'BUTTON_5',
    'pageup': 'BUTTON_4',
    'pagedown': 'BUTTON_3',
}
# L1/R1 (a wheel's paddles too) shift down and up in Dead Heat: player 2's
# down and up on the cabinet.
_BIKE_SHIFT: Final = {'pageup': 'PLAYER_2_BUTTON_DOWN', 'pagedown': 'PLAYER_2_BUTTON_UP'}

# Dead Heat (and Maximum Heat 3D): b (bottom face button) is Enter, a
# (right) the view (BUTTON_5, the keyboard's V), y (left) the nitrous
# (BUTTON_4, C), x (top) and L2 the brake, a button on the cabinet
# (BUTTON_3, X); L1/R1 (a wheel's paddles too) shift down and up, player 2's
# down and up on the cabinet; up/down move in the menus.
_PAD_DEADHEAT: Final = {
    'b': 'BUTTON_1',
    'a': 'BUTTON_5',
    'y': 'BUTTON_4',
    'up': 'BUTTON_UP',
    'down': 'BUTTON_DOWN',
}

# Dead Heat Riders: b is Enter, y the nitrous, a the view; L2 (a switch on
# this cabinet) brakes.
_PAD_DHRIDERS: Final = {
    'b': 'BUTTON_1',
    'l2': 'BUTTON_3',
    'y': 'BUTTON_4',
    'a': 'BUTTON_5',
    'up': 'BUTTON_UP',
    'down': 'BUTTON_DOWN',
}

# Joystick: b (bottom face button) starts and fires.
_PAD_JOYSTICK: Final = {'b': 'BUTTON_1'}

# Skycurser: b (bottom) the shotgun, a (right) the katana, y (left) the
# weapon switch.
_PAD_SKYCURSER: Final = {
    'b': 'BUTTON_1',
    'a': 'BUTTON_2',
    'y': 'BUTTON_3',
}

_PAD_TMNT: Final = {
    'a': 'BUTTON_1',
    'b': 'BUTTON_2',
    'x': 'BUTTON_3',
}

# Marvel Contest of Champions: the cabinet's four attack buttons, light
# (left face button), medium (top), heavy (right), special (bottom).
_PAD_MCOC: Final = {
    'y': 'BUTTON_1',
    'x': 'BUTTON_2',
    'a': 'BUTTON_3',
    'b': 'BUTTON_4',
}

_PAD_GHOSTBUSTERS: Final = {
    'b': 'BUTTON_1',
    'a': 'BUTTON_2',
    'y': 'BUTTON_3',
    'up': 'BUTTON_UP',
    'down': 'BUTTON_DOWN',
}

# Wheel of Fortune: the left stick turns the spinner (ANALOGUE_3, as fast
# as it is pushed), the d-pad's left/right too, slowly, to move through the
# menus, and its up/down are the volume; b and a are the PUSH button, as Start is. A
# mouse spins it as well (ANALOGUE_1, its horizontal moves).
_PAD_WOF: Final = {
    'b': 'BUTTON_1',
    'a': 'BUTTON_1',
    'left': 'BUTTON_LEFT',
    'right': 'BUTTON_RIGHT',
    'up': 'BUTTON_UP',
    'down': 'BUTTON_DOWN',
}

# The Act (Cecropia): the left stick turns the knob (ANALOGUE_1, as fast as
# it is pushed; it stays where it is let go), the d-pad's left/right too; b
# and a are its button, as Start is. A mouse turns it as well (the game reads
# the pointer itself), and the keyboard's 1 and 5 are start and coin.
_PAD_THEACT: Final = {
    'b': 'BUTTON_1',
    'a': 'BUTTON_1',
    'left': 'BUTTON_LEFT',
    'right': 'BUTTON_RIGHT',
}

# Gold Captain (IGS): the left stick (or a wheel) is the helm (ANALOGUE_1),
# the d-pad's left/right turn it all the way; b is the left button (fire), a
# the right one (start, confirm), as Start is.
_PAD_GOLDCAPTAIN: Final = {
    'b': 'BUTTON_1',
    'a': 'BUTTON_2',
    'left': 'BUTTON_LEFT',
    'right': 'BUTTON_RIGHT',
}

# Pirate Revenge (IGS): the left stick (or a wheel) is the helm
# (ANALOGUE_1), the d-pad's left/right turn it all the way (linuxloader turns
# it no faster than the game's dodge); b and a are the left and right
# buttons (fire), x the start button (special attack, confirm), as Start is;
# l1/r1 dodge left/right (a fast turn of the helm).
_PAD_PIRATEREVENGE: Final = {
    'b': 'BUTTON_1',
    'a': 'BUTTON_2',
    'x': 'BUTTON_3',
    'pageup': 'BUTTON_4',
    'pagedown': 'BUTTON_5',
    'left': 'BUTTON_LEFT',
    'right': 'BUTTON_RIGHT',
}

# Speed Driver: per seat (PLAYER_n_).
_PAD_SPEEDDRIVER: Final = {
    'b': 'BUTTON_1',
    'x': 'BUTTON_2',
    'pageup': 'BUTTON_4',
    'pagedown': 'BUTTON_5',
}

# Speed Driver 2, 3 and 4 (one seat): BUTTON_4 is their gear up, BUTTON_5 down.
_PAD_SPEEDDRIVER234: Final = {
    'b': 'BUTTON_1',
    'x': 'BUTTON_2',
    'pageup': 'BUTTON_5',
    'pagedown': 'BUTTON_4',
}

# Speed Rider 1 and 2: BUTTON_1 is the bike's start/turbo button.
_PAD_SPEEDRIDER: Final = {
    'b': 'BUTTON_1',
}

# Gaelco: b the view, y the siren (Tokyo Cop), R1/L1 the gear up/down
# (Tuning Race: player 2's up and down, the driving games' gears).
_PAD_GAELCO: Final = {
    'b': 'BUTTON_2',
    'y': 'BUTTON_1',
    'pagedown': 'PLAYER_2_BUTTON_UP',
    'pageup': 'PLAYER_2_BUTTON_DOWN',
}

_DIRECTIONS: Final = ('up', 'down', 'left', 'right')

# Mice and touchpads (a gamepad's too) aim like guns for the players left
# without one: the left button (a touchpad's click) fires, the right one
# reloads, the middle one is the third button.
_POINTER_BUTTONS: Final = {
    'BUTTON_1': ecodes.BTN_LEFT,
    'BUTTON_2': ecodes.BTN_RIGHT,
    'BUTTON_3': ecodes.BTN_MIDDLE,
}

_EVENT_RE: Final = re.compile(r'^/dev/input/event(\d+)$')

def _detect_batocera_version() -> int | None:

    try:
        result = subprocess.run(
            ["batocera-es-swissknife", "--version"],
            capture_output=True, text=True, check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None

    m = re.search(r"^\s*(\d+)", result.stdout)
    if not m:
        return None
    return int(m.group(1))

def _pointers(guns, /) -> list[tuple[str, str, set[int]]]:
    """Mice and touchpads, by event number: (node, axis type (REL for a
    mouse, ABS for a touchpad), button codes). Physical pointers precede
    streaming mice. Exclude guns, their companion devices, virtual keyboard
    aggregators and touchscreen/tablet devices."""
    import evdev
    import pyudev

    context = pyudev.Context()
    gun_nodes = {gun.node for gun in guns}
    gun_paths = set()
    for node in gun_nodes:
        try:
            gun_paths.add(pyudev.Devices.from_device_file(context, node).properties.get('ID_PATH'))
        except Exception:
            pass
    gun_paths.discard(None)

    found: list[tuple[bool, int, str, str, set[int]]] = []
    for dev in context.list_devices(subsystem='input'):
        node = dev.device_node
        match = _EVENT_RE.match(node) if node else None
        props = dev.properties
        if match is None or node in gun_nodes or props.get('ID_INPUT_GUN') == '1':
            continue
        if props.get('ID_INPUT_MOUSE') != '1' and props.get('ID_INPUT_TOUCHPAD') != '1':
            continue
        if props.get('ID_PATH') in gun_paths:
            continue
        virtual = (props.get('DEVPATH') or '').startswith('/devices/virtual/input/')
        if virtual and any(props.get(prop) == '1' for prop in
                           ('ID_INPUT_KEYBOARD', 'ID_INPUT_TOUCHSCREEN', 'ID_INPUT_TABLET')):
            continue
        try:
            caps = evdev.InputDevice(node).capabilities()
        except OSError:
            continue
        rel = set(caps.get(ecodes.EV_REL, []))
        abs_codes = {code if isinstance(code, int) else code[0] for code in caps.get(ecodes.EV_ABS, [])}
        if {ecodes.REL_X, ecodes.REL_Y} <= rel:
            axis = 'REL'
        elif {ecodes.ABS_X, ecodes.ABS_Y} <= abs_codes:
            axis = 'ABS'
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
    """Police Trainer 2's pt2snd: a symlink to pt2snd.f7, executable."""
    link = game_dir / 'pt2snd'
    if not (game_dir / 'pt2s_g11').is_file() or not link.exists():
        return
    try:
        # A flattened symlink: a small file holding its target's name.
        if not link.is_symlink() and link.stat().st_size < 64:
            target = link.read_text(errors='replace').strip()
            if target and '/' not in target and (game_dir / target).is_file():
                link.unlink()
                link.symlink_to(target)
                _logger.info('linuxloader: %s -> %s restored', link, target)
        daemon = link.resolve()
        if not os.access(daemon, os.X_OK):
            daemon.chmod(daemon.stat().st_mode | 0o111)
            _logger.info('linuxloader: %s made executable', daemon)
    except OSError as e:
        _logger.warning('linuxloader: cannot repair %s (%s), the game will have no sound', link, e)


def _is_nerf(rom: Path, /) -> bool:
    return 'nerf' in rom.name.lower()


def _game_kind(rom: Path, /) -> str:
    name = rom.name.lower()
    flat = re.sub(r'[^a-z]', '', name)
    if 'halo' in name:
        return 'halo'
    if 'theact' in flat:
        return 'theact'
    if 'goldcaptain' in flat:
        return 'goldcaptain'
    if 'piraterevenge' in flat:
        return 'piraterevenge'
    # IGS's drum, guitar, piano and fish games: linuxloader's own input.
    if any(k in flat for k in ('percussionmaster', 'rockfever', 'muzibox', 'fishhunter',
                               'oceanparty', 'demonhunter', 'heroofrobots', 'wedancing', 'pandafamily', 'eztouch',
                               'iqparadise', 'iqnet', 'vibraphone')) or flat.startswith('scratch'):
        return 'igsown'
    if re.search(r'speeddriver[234]', re.sub(r'[^a-z0-9]', '', name)):
        return 'speeddriver234'
    if 'powertruck' in flat:
        return 'speeddriver234'
    if 'speedrider' in flat:
        return 'speedrider'
    if 'speeddriver' in flat:
        return 'speeddriver'
    if 'bowlorama' in flat:
        return 'bowl'
    if 'gogostrike' in flat:
        return 'gogostrike'
    if 'orangecountychoppers' in flat or 'occpinball' in flat:
        return 'occpinball'
    if 'skycurser' in flat:
        return 'skycurser'
    if 'templerun' in flat:
        return 'templerun'
    if 'seawolf' in flat:
        return 'seawolf'
    if 'tokyocop' in flat or 'ringriders' in flat or 'ringraiders' in flat or 'tuningrace' in flat:
        return 'gaelco'
    if 'teenage mutant ninja turtles' in name or 'tmnt' in name:
        return 'tmnt'
    if 'contestofchampions' in flat or 'mcoc' in flat:
        return 'mcoc'
    if 'ghostbusters' in re.sub(r'[^a-z]', '', name):
        return 'ghostbusters'
    if 'spaceinvadersfrenzy' in flat:
        return 'gun'
    if 'worldslargestpacman' in flat:
        return 'joystick'
    if 'centipede' in name:
        return 'centipede'
    # Minecraft Dungeons Arcade (g7): linuxloader reads the keyboard (MAME's
    # layout, four players) and the pads (one station each) itself.
    if 'minecraft' in name:
        return 'minecraft'
    # Nitro Trucks (g7): linuxloader reads the keyboard and the first pad or
    # wheel itself (left stick or wheel steers, R2 gas, L2 brake, A / X / R1
    # START, which rams in a race) and gives a wheel its force feedback.
    if 'nitrotrucks' in flat:
        return 'nitrotrucks'
    if 'cruis' in name:
        return 'driving'
    # Superbikes 3: a handlebar, a throttle and a brake, as the driving games.
    if 'superbikes' in re.sub(r'[^a-z]', '', name):
        return 'driving'
    # MotoGP (Raw Thrills): a bike steered, accelerated and braked as the
    # driving games; up/down are its volume buttons.
    if 'motogp' in re.sub(r'[^a-z]', '', name):
        return 'motogp'
    # Gundam: Bonds of the Battlefield (Namco ES1): linuxloader reads the
    # pad itself (twin levers on the sticks, pedals on the triggers); no
    # gun or pointer on its lever buttons.
    if 'senjonokizuna' in flat or ('gundam' in flat and ('bonds' in flat or 'kizuna' in flat)):
        return 'gundam'
    # Wangan Midnight Maximum Tune 4 and 5DX+ (Namco ES1): their own buttons
    # and gears.
    if re.search(r'(maximumtune|wmmt|wmn)[45]', re.sub(r'[^a-z0-9]', '', name)):
        return 'wmmt4'
    # Wangan Midnight Maximum Tune 3 (Namco N2): the same switches, gears
    # and buttons as 4 (linuxloader runs the same panel for it).
    if 'wangan' in name or 'maximum tune' in name:
        return 'wmmt4'
    if 'nirin' in name:
        return 'bike'
    if 'deadheatriders' in flat or 'dhriders' in flat:
        return 'dhriders'
    # Maximum Heat 3D is Dead Heat's later build: the same cabinet and controls.
    if 'deadheat' in flat or 'maximumheat' in flat:
        return 'deadheat'
    if 'tanktanktank' in flat:
        return 'tank'
    if 'counterstrike' in flat or 'csneo' in flat:
        return 'csneo'
    if 'doodlejump' in flat:
        return 'doodlejump'
    if 'dealornodeal' in flat or 'dealornotdeal' in flat:
        return 'dond'
    if 'galaga' in name or 'pac' in name or 'panther' in name:
        return 'joystick'
    if 'fortune' in name:
        return 'wof'
    return 'gun'


def _pad_input(pad: Controller, name: str, /, *, digital: bool) -> str | None:
    """linuxloader evdev source for an es input: a key, or an axis (hats are
    ABS_HAT0X/Y...), analog or, if digital, pressed at one end."""
    inp = pad.inputs.get(name)
    if inp is None:
        return None
    dev = pad.device_path
    if inp.type == 'button' and inp.code is not None:
        return f'{dev}:KEY:{inp.code}'
    if inp.type == 'hat':
        vertical = inp.value in ('1', '4')
        axis = ecodes.ABS_HAT0X + int(inp.id) * 2 + (1 if vertical else 0)
        return f'{dev}:ABS:{axis}:{"MIN" if inp.value in ("1", "8") else "MAX"}'
    if inp.type == 'axis' and inp.code is not None:
        if digital:
            return f'{dev}:ABS:{inp.code}:{"MIN" if int(inp.value) < 0 else "MAX"}'
        relaxed = pad.get_mapping_axis_relaxed_values().get(name)
        return f'{dev}:{"ABS_NEG" if relaxed and relaxed["reversed"] else "ABS"}:{inp.code}'
    return None


def _stick_direction(pad: Controller, direction: str, /) -> str | None:
    """The left stick pushed in a direction: es records its up and left
    ends (joystick1up, joystick1left), down and right are the other ends."""
    source = _pad_input(pad, 'joystick1up' if direction in ('up', 'down') else 'joystick1left', digital=True)
    if source is None or ':ABS:' not in source or direction in ('up', 'left'):
        return source
    return source[:-3] + ('MAX' if source.endswith('MIN') else 'MIN')


def _set(evdev: dict[str, str], key: str, value: str | None, /) -> None:
    if value is not None and key not in evdev:
        evdev[key] = value


def _setup_pad(evdev: dict[str, str], kind: str, nplayer: int, pad: Controller, /, *, wheel: bool = False) -> None:
    player = f'PLAYER_{nplayer}_'
    for name, action in _PAD_COMMON.items():
        key = action if action.startswith('TEST') else player + action
        if nplayer == 1 or not action.startswith('TEST'):
            _set(evdev, key, _pad_input(pad, name, digital=True))

    if kind in ('driving', 'motogp', 'bike', 'deadheat', 'dhriders', 'tank', 'wmmt4'):
        if nplayer != 1:
            return
        _set(evdev, 'ANALOGUE_1', _pad_input(pad, 'joystick1left', digital=False))
        _set(evdev, 'ANALOGUE_2', _pad_input(pad, 'r2', digital=False))
        if kind == 'dhriders':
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
        if kind == 'motogp':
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
        if kind == 'bike':
            for name, action in _PAD_BIKE.items():
                _set(evdev, player + action, _pad_input(pad, name, digital=True))
            return
        if kind == 'wmmt4':
            for name, action in _PAD_WMMT4.items():
                _set(evdev, player + action, _pad_input(pad, name, digital=True))
            return
        for name, action in (_WHEEL_DRIVING if wheel else _PAD_DRIVING).items():
            _set(evdev, player + action, _pad_input(pad, name, digital=True))
    elif kind == 'ghostbusters':
        _set(evdev, f'ANALOGUE_{nplayer * 2 - 1}', _pad_input(pad, 'joystick1left', digital=False))
        _set(evdev, f'ANALOGUE_{nplayer * 2}', _pad_input(pad, 'joystick1up', digital=False))
        for name, action in _PAD_GHOSTBUSTERS.items():
            _set(evdev, player + action, _pad_input(pad, name, digital=True))
    elif kind == 'theact':
        if nplayer != 1:
            return
        _set(evdev, 'ANALOGUE_1', _pad_input(pad, 'joystick1left', digital=False))
        for name, action in _PAD_THEACT.items():
            _set(evdev, player + action, _pad_input(pad, name, digital=True))
    elif kind == 'goldcaptain':
        if nplayer != 1:
            return
        _set(evdev, 'ANALOGUE_1', _pad_input(pad, 'joystick1left', digital=False))
        for name, action in _PAD_GOLDCAPTAIN.items():
            _set(evdev, player + action, _pad_input(pad, name, digital=True))
    elif kind == 'speeddriver':
        # A seat per player, three analogue channels each.
        if nplayer > 2:
            return
        first = (nplayer - 1) * 3
        _set(evdev, f'ANALOGUE_{first + 1}', _pad_input(pad, 'joystick1left', digital=False))
        _set(evdev, f'ANALOGUE_{first + 2}', _pad_input(pad, 'r2', digital=False))
        _set(evdev, f'ANALOGUE_{first + 3}', _pad_input(pad, 'l2', digital=False))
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
    elif kind == 'gaelco':
        if nplayer != 1:
            return
        _set(evdev, 'ANALOGUE_1', _pad_input(pad, 'joystick1left', digital=False))
        _set(evdev, 'ANALOGUE_2', _pad_input(pad, 'r2', digital=False))
        _set(evdev, 'ANALOGUE_3', _pad_input(pad, 'l2', digital=False))
        for name, action in _PAD_GAELCO.items():
            key = action if action.startswith('PLAYER_') else player + action
            _set(evdev, key, _pad_input(pad, name, digital=True))
    elif kind == 'piraterevenge':
        if nplayer != 1:
            return
        _set(evdev, 'ANALOGUE_1', _pad_input(pad, 'joystick1left', digital=False))
        for name, action in _PAD_PIRATEREVENGE.items():
            _set(evdev, player + action, _pad_input(pad, name, digital=True))
    elif kind == 'doodlejump':
        # The control bar: the d-pad's and the left stick's left/right push
        # it as the arrow keys do (a step per tap, the operator menu's items,
        # then faster while held); released, it stays where it is.
        if nplayer != 1:
            return
        for direction in ('left', 'right'):
            sources = (_pad_input(pad, direction, digital=True), _stick_direction(pad, direction))
            _set(evdev, player + 'BUTTON_' + direction.upper(), ','.join(dict.fromkeys(s for s in sources if s)) or None)
    elif kind == 'dond':
        # The crosshair: the left stick moves it at a speed (ANALOGUE_5/6),
        # beside the gun or the mouse aiming it (ANALOGUE_1/2), whose buttons
        # the pad's join.
        if nplayer != 1:
            return
        _set(evdev, 'ANALOGUE_5', _pad_input(pad, 'joystick1left', digital=False))
        _set(evdev, 'ANALOGUE_6', _pad_input(pad, 'joystick1up', digital=False))
        for name, action in _PAD_DOND.items():
            source = _pad_input(pad, name, digital=True)
            key = player + action
            if source is not None:
                evdev[key] = f'{evdev[key]},{source}' if key in evdev else source
    elif kind == 'wof':
        if nplayer != 1:
            return
        _set(evdev, 'ANALOGUE_3', _pad_input(pad, 'joystick1left', digital=False))
        for name, action in _PAD_WOF.items():
            _set(evdev, player + action, _pad_input(pad, name, digital=True))
    elif kind == 'joystick':
        for name, action in _PAD_JOYSTICK.items():
            _set(evdev, player + action, _pad_input(pad, name, digital=True))
        # The d-pad and the left stick together (linuxloader takes a list).
        for direction in _DIRECTIONS:
            sources = (_pad_input(pad, direction, digital=True), _stick_direction(pad, direction))
            _set(evdev, player + 'BUTTON_' + direction.upper(), ','.join(dict.fromkeys(s for s in sources if s)) or None)
    elif kind == 'skycurser':
        for name, action in _PAD_SKYCURSER.items():
            _set(evdev, player + action, _pad_input(pad, name, digital=True))
        for direction in _DIRECTIONS:
            sources = (_pad_input(pad, direction, digital=True), _stick_direction(pad, direction))
            _set(evdev, player + 'BUTTON_' + direction.upper(), ','.join(dict.fromkeys(s for s in sources if s)) or None)
    elif kind == 'tmnt':
        for name, action in _PAD_TMNT.items():
            _set(evdev, player + action, _pad_input(pad, name, digital=True))
        for direction in _DIRECTIONS:
            sources = (_pad_input(pad, direction, digital=True), _stick_direction(pad, direction))
            _set(evdev, player + 'BUTTON_' + direction.upper(), ','.join(dict.fromkeys(s for s in sources if s)) or None)
        if nplayer == 1:
            _set(evdev, 'VOLUME_UP', _pad_input(pad, 'pageup', digital=True))
            _set(evdev, 'VOLUME_DOWN', _pad_input(pad, 'pagedown', digital=True))
    elif kind == 'mcoc':
        # A stick (the d-pad and the left stick) and four attack buttons
        # each, two players; P1's shoulders the volume.
        for name, action in _PAD_MCOC.items():
            _set(evdev, player + action, _pad_input(pad, name, digital=True))
        for direction in _DIRECTIONS:
            sources = (_pad_input(pad, direction, digital=True), _stick_direction(pad, direction))
            _set(evdev, player + 'BUTTON_' + direction.upper(), ','.join(dict.fromkeys(s for s in sources if s)) or None)
        if nplayer == 1:
            _set(evdev, 'VOLUME_UP', _pad_input(pad, 'pageup', digital=True))
            _set(evdev, 'VOLUME_DOWN', _pad_input(pad, 'pagedown', digital=True))


class LinuxloaderGenerator(Generator):

    def getHotkeysContext(self) -> HotkeysContext:
        # Exit (hotkey + start, a gun's three buttons held for 2s: see
        # rawthrills.keys): Esc, which linuxloader quits on in every game.
        return {
            'name': 'linuxloader',
            'keys': {'exit': 'KEY_ESC', 'coin': 'KEY_5'},
        }

    def writesToRom(self, config) -> bool:
        return True

    # linuxloader draws the gun border inside the game frame
    # ([Display] BORDER_ENABLED): configgen must not add its own on top.
    def supportsInternalBezels(self) -> bool:
        return True

    def getInGameRatio(self, config, gameResolution, rom):
        return 16 / 9

    @staticmethod
    def _as_drawn(system, gameResolution, /) -> bool:
        """The vertical games as drawn, for a monitor on its side: by the
        rotate option, or on a vertical screen (taller than wide), which
        they fill."""
        return (system.config.get_bool('linuxloader_rotate')
                or int(gameResolution['height']) > int(gameResolution['width']))

    @staticmethod
    def _bezel_off(system, gameResolution, /) -> bool:
        """No bezel when turned off, or on a vertical screen (taller than
        wide: the vertical games fill it, nothing around them)."""
        return (system.config.get('linuxloader_bezel') == '0'
                or int(gameResolution['height']) > int(gameResolution['width']))

    def _gamescope_command(
        self,
        config,
        command: list[str],
        gameResolution,
        /,
        *,
        default_nested: tuple[str, str] | None = None,
        fullscreen: bool = False,
        default_scaler: bool = False,
        default_filter: bool = False,
    ) -> list[str]:
        args = gamescope_args(config, gameResolution)
        backend = str(config.get('gamescope_backend') or '').lower()
        if backend in ('sdl', 'drm'):
            args[:0] = ['--backend', backend]

        if default_nested and not config.get('gamescope_nested_resolution'):
            args.extend(['-w', default_nested[0], '-h', default_nested[1]])
        if fullscreen and not config.get('gamescope_windows_mode'):
            args.append('-f')
        if default_scaler and not config.get('gamescope_scaler'):
            args.extend(['-S', 'fit'])
        if default_filter and not config.get('gamescope_filter'):
            args.extend(['-F', 'linear'])

        gamescope_binary = _GAMESCOPE_BINARY
        if not gamescope_binary.is_file():
            system_binary = shutil.which('gamescope')
            if system_binary:
                gamescope_binary = Path(system_binary)
            else:
                raise FileNotFoundError(
                    f'Gamescope executable not found at {_GAMESCOPE_BINARY} or on PATH'
                )
        return [str(gamescope_binary), *args, '--', *command]

    def _gamescope_options_set(self, config) -> bool:
        return any(
            str(config.get(key) or '') != ''
            and not (key in _GAMESCOPE_SWITCHES and config.get(key) == '0')
            and not (key == 'gamescope_backend' and config.get(key) == 'auto')
            for key in config.keys()
            if key.startswith('gamescope_')
        )

    def _temple_run(self, system, game_dir: Path, playersControllers, gameResolution, /) -> Command.Command:
        """Temple Run: linuxloader_freebsd runs tr from its directory."""
        os.chdir(game_dir)
        return Command.Command(
            array=[str(LINUXLOADER_DIR / 'linuxloader_freebsd'), './tr'],
            env={
                # Its lib/ (OpenAL) first, sdl12-compat beside linuxloader.
                'LD_LIBRARY_PATH': ':'.join(
                    [str(game_dir / 'lib'), '/lib32/pulseaudio', '/lib32', '/lib32/extralibs', str(LINUXLOADER_DIR)]
                ),
                'LIBGL_DRIVERS_PATH': '/lib32/dri:/usr/lib/dri',
                'SPA_PLUGIN_DIR': '/lib32/spa-0.2:/usr/lib/spa-0.2',
                'PIPEWIRE_MODULE_DIR': '/lib32/pipewire-0.3:/usr/lib/pipewire-0.3',
                # Upright on a landscape screen; as drawn on a monitor on its side.
                'FBSD_ROTATE': '' if self._as_drawn(system, gameResolution) else 'ccw',
                # Its bezel.png around the turned picture, unless turned off
                # or on a vertical screen.
                'FBSD_BEZEL': '0' if self._bezel_off(system, gameResolution) else 'bezel.png',
                'SDL_GAMECONTROLLERCONFIG': generate_sdl_game_controller_config(playersControllers),
                'SDL_JOYSTICK_HIDAPI': '0',
            },
        )

    def _seawolf(self, system, game_dir: Path, playersControllers, /) -> Command.Command:
        """Sea Wolf: The Next Mission: linuxloader_freebsd runs seawolf from
        its directory (its settings in rw/, the board's NV in cio.nv)."""
        os.chdir(game_dir)
        return Command.Command(
            array=[str(LINUXLOADER_DIR / 'linuxloader_freebsd'), './seawolf'],
            env={
                'LD_LIBRARY_PATH': ':'.join(
                    [str(game_dir / 'lib'), '/lib32/pulseaudio', '/lib32', '/lib32/extralibs', str(LINUXLOADER_DIR)]
                ),
                'LIBGL_DRIVERS_PATH': '/lib32/dri:/usr/lib/dri',
                'SPA_PLUGIN_DIR': '/lib32/spa-0.2:/usr/lib/spa-0.2',
                'PIPEWIRE_MODULE_DIR': '/lib32/pipewire-0.3:/usr/lib/pipewire-0.3',
                'SDL_GAMECONTROLLERCONFIG': generate_sdl_game_controller_config(playersControllers),
                'SDL_JOYSTICK_HIDAPI': '0',
            },
        )

    def _csneo(self, system, rom: Path, game_dir: Path, gameResolution, /) -> Command.Command:
        """Counter Strike NEO (Namco N2): GoldSrc's hlds_amd started directly,
        without linuxloader (docs/csneo.md). The engine embeds the cabinet's
        NVIDIA GL driver; csneo2/shim/libcsneo_display.so binds its gl* to the
        system libGL and serves its adm* calls over GLX, beside the SDL-1.2
        wrapper (5-bit visuals), NVIDIA's Cg 3.1 runtime and a real GLU.
        The dump's own loader (glibc 2.44, as its csneo2/linux/lib) runs it,
        so the engine's RPATH glibc and the loader match; that glibc must be
        at least as new as the one /lib32 was built with (v44: 2.43). Its fixed 1024x768
        mode is opened full screen by the shim and scaled to the screen by
        sdl12-compat (no gamescope, which the Wayland build cannot run)."""
        linux = game_dir / 'csneo2' / 'linux'
        lib = game_dir / 'csneo2' / 'lib'
        # The shim and Cg 3.1, in the image (csneo2/shim/).
        runtime = game_dir / 'csneo2' / 'shim'
        # Axis C++ (the cabinet DB client) reads $AXISCPP_DEPLOY/etc/axiscpp.conf;
        # the dump's own names /app/mnt/contents2 paths, and without a parser
        # and transport its DB thread calls a NULL factory.
        axis = Path('/tmp/csneo-axis')
        mkdir_if_not_exists(axis / 'etc')
        mkdir_if_not_exists(axis / 'lib')
        for name in ('libaxis_xercesc.so.0', 'libaxis2_transport.so.0'):
            link = axis / 'lib' / name
            link.unlink(missing_ok=True)
            link.symlink_to(lib / name)
        (axis / 'etc' / 'axiscpp.conf').write_text(
            f'XMLParser:{axis}/lib/libaxis_xercesc.so.0\nTransport_http:{axis}/lib/libaxis2_transport.so.0\n'
        )
        # The shim first: it and the wrapper both define SDL_PollEvent and
        # SDL_SetEventFilter, and the shim's (coins, test, key codes) must win.
        preload = [runtime / 'libcsneo_display.so', lib / 'libSDL-1.2.so.0', runtime / 'libCg.so',
                   runtime / 'libCgGL.so', Path('/lib32/libGLU.so.1')]
        # Sound: the engine embeds Loki's OpenAL (OSS /dev/dsp, which the
        # shim hides: ALSA's OSS emulation crashes it); its al*/alc* calls go
        # through the PLT, so the system's OpenAL Soft takes them over.
        if Path('/lib32/libopenal.so.1').exists():
            preload.append(Path('/lib32/libopenal.so.1'))
        # The loader's own options, not LD_PRELOAD/LD_LIBRARY_PATH: gamescope
        # (64-bit) stays out of them.
        command = [
            str(lib / 'ld-linux.so.2'),
            '--preload', ':'.join(str(p) for p in preload),
            '--library-path', ':'.join(['/lib32', '/lib32/pulseaudio', str(lib), str(linux)]),
            './hlds_amd', '-game', 'czero', '-console', '-norestart',
        ]
        if not system.config.get_bool('gamescope'):
            command = self._gamescope_command(
                system.config,
                command,
                gameResolution,
                default_nested=('1024', '768'),
                fullscreen=True,
                default_scaler=True,
                default_filter=True,
            )
        # The shim's store server keeps the players (member card, name,
        # saved settings and stats) here.
        saves = Path('/userdata/saves') / system.name / rom.stem / 'players'
        mkdir_if_not_exists(saves)
        os.chdir(linux)
        return Command.Command(
            array=command,
            env={
                'AXISCPP_DEPLOY': str(axis),
                'CSNEO_SAVE_DIR': str(saves),
                'LIBGL_DRIVERS_PATH': '/lib32/dri:/usr/lib/dri',
                'SPA_PLUGIN_DIR': '/lib32/spa-0.2:/usr/lib/spa-0.2',
                'PIPEWIRE_MODULE_DIR': '/lib32/pipewire-0.3:/usr/lib/pipewire-0.3',
            },
        )

    def generate(self, system, rom, playersControllers, metadata, guns, wheels, gameResolution):
        game_dir = rom if rom.is_dir() else rom.parent
        # A .squashfs rom arrives as its overlay mount, named after the image.
        kind = _game_kind(rom)
        ensure_gamescope_links()
        if kind == 'csneo' and (game_dir / 'csneo2' / 'linux' / 'hlds_amd').is_file():
            return self._csneo(system, rom, game_dir, gameResolution)
        mkdir_if_not_exists(LINUXLOADER_CONFIG)
        config_file = LINUXLOADER_CONFIG / 'linuxloader.ini'

        conf: dict[str, dict[str, str]] = {
            'Display': {
                'WIDTH': str(gameResolution['width']),
                'HEIGHT': str(gameResolution['height']),
                'FULLSCREEN': '0',
                'BORDER_ENABLED': 'false',
                'ROTATE_VERTICAL': '1' if self._as_drawn(system, gameResolution) else '0',
                # The game directory's bezel.png, when there is one (none on
                # a vertical screen).
                'BEZEL_ENABLED': '0' if self._bezel_off(system, gameResolution) else '-1',
                # Off: the games made for a 4:3 monitor (Big Buck World)
                # stretched to the screen instead of black bars.
                'KEEP_ASPECT_RATIO': '0' if system.config.get('keep_aspect_ratio') == 'off' else '1',
            },
            'Input': {'INPUT_MODE': '2'},
            'CrossHairs': {'ENABLE_CROSSHAIRS': '1' if system.config.get_bool('linuxloader_crosshair') else '0'},
            'EVDEV': {},
        }
        evdev = conf['EVDEV']
        # Nitro Trucks: the linked cabinet's number (each machine on the LAN
        # its own one, 1..8); left out, the game's saved one.
        cabinet = str(system.config.get('linuxloader_cabinet') or '0')
        if kind == 'nitrotrucks' and cabinet in [str(i) for i in range(1, 9)]:
            conf['Network'] = {'CABINET_NUMBER': cabinet}
        # Rockin' Bowl-O-Rama: its own 640x480, scaled to the screen.
        if kind == 'bowl':
            conf['Display'].update({'WIDTH': '640', 'HEIGHT': '480', 'FULLSCREEN': '1'})
        # EZ Touch, IQ Paradise Part 4 and 2008, IQnet, Percussion Master
        # Kids: their Geode's picture (IQnet's 800x600), SDL 1.2's full screen
        # scaling it (a window would stay at its size).
        if any(k in re.sub(r'[^a-z]', '', rom.name.lower()) for k in ('eztouch', 'iqparadise', 'iqnet', 'percussionmasterkids')):
            conf['Display']['FULLSCREEN'] = '1'
        # Go Go Strike: Allegro's 640x480 screen (scaled to the full screen
        # by the liballeg in its lib/).
        if kind == 'gogostrike':
            conf['Display'].update({'WIDTH': '640', 'HEIGHT': '480'})
        # Orange County Choppers Pinball: its portrait picture turned upright
        # into the full screen.
        if kind == 'occpinball':
            conf['Display']['FULLSCREEN'] = '1'
        # Big Buck Pro uses a GLUT window in place of its cabinet game mode.
        if _is_nerf(rom) or 'bigbuckhunterpro' in re.sub(r'[^a-z]', '', rom.name.lower()):
            conf['Display']['FULLSCREEN'] = '1'
        # Marvel Contest of Champions: Unity's full screen window, at the
        # screen's size (linuxloader asks it over the game's 1920x1080).
        if kind == 'mcoc':
            conf['Display']['FULLSCREEN'] = '1'

        # DEBUG: état de départ
        print("linuxloader kind :", kind, file=sys.stderr)
        print("linuxloader rom :", rom, file=sys.stderr)
        print("linuxloader use_guns :", system.config.use_guns, file=sys.stderr)
        print("linuxloader guns count :", len(guns), file=sys.stderr)
        for g in guns:
            print("linuxloader gun :", g.node, "buttons:", g.buttons, "needs_borders:", g.needs_borders, file=sys.stderr)
        print("linuxloader pads :", [(p.index, p.device_path, p.real_name) for p in playersControllers], file=sys.stderr)

        # Guns (gun games): P1 on ANALOGUE_1/2, P2 on ANALOGUE_3/4, and so on;
        # then mice and touchpads for the players left, in their order.
        # Halo runs as its 4 player cabinet; the other games have 2 players.
        # Deal or No Deal has one.
        max_players = 4 if kind in ('halo', 'tmnt') else 1 if kind == 'dond' else 2
        gun_players = 0
        if kind in ('gun', 'halo', 'ghostbusters', 'dond') and system.config.use_guns and guns:
            if any(gun.needs_borders for gun in guns):
                inner, outer = bezelsUtil.gunBordersSize(system.guns_borders_size_name(guns))
                conf['Display']['BORDER_ENABLED'] = 'true'
                conf['Display']['WHITE_BORDER_PERCENTAGE'] = str(inner)
                conf['Display']['BLACK_BORDER_PERCENTAGE'] = str(outer)
            for nplayer, gun in enumerate(guns[:max_players], start=1):
                evdev[f'ANALOGUE_{nplayer * 2 - 1}'] = f'{gun.node}:ABS:0'
                evdev[f'ANALOGUE_{nplayer * 2}'] = f'{gun.node}:ABS:1'
                print("evdev after guns :", evdev, file=sys.stderr)
                print("gun_players :", gun_players, file=sys.stderr)                
                if kind == 'halo':
                    buttons = _HALO_GUN_BUTTONS
                elif '1' in gun.buttons:
                    buttons = _GUN_BUTTONS_WITH_START
                else:
                    buttons = _GUN_BUTTONS
                for button, (action, code) in buttons.items():
                    key = f'PLAYER_{nplayer}_{action}'
                    if button in gun.buttons and key not in evdev:
                        evdev[key] = f'{gun.node}:KEY:{code}'
                gun_players = nplayer

        if kind in ('gun', 'halo', 'ghostbusters', 'wof', 'dond'):
            pointers = _pointers(guns if system.config.use_guns and guns else [])
            # Wheel of Fortune: one mouse spins (its moves, ANALOGUE_1); its
            # buttons leave the pad's to PUSH, and a touchpad (a position, not
            # a move) would hold ANALOGUE_3, the stick's spin, off centre.
            if kind == 'wof':
                pointers = [p for p in pointers if p[1] == 'REL'][:1]
            for nplayer, (node, axis, keys) in enumerate(pointers[: max_players - gun_players], start=gun_players + 1):
                evdev[f'ANALOGUE_{nplayer * 2 - 1}'] = f'{node}:{axis}:{ecodes.ABS_X if axis == "ABS" else ecodes.REL_X}'
                evdev[f'ANALOGUE_{nplayer * 2}'] = f'{node}:{axis}:{ecodes.ABS_Y if axis == "ABS" else ecodes.REL_Y}'
                if kind == 'wof':
                    continue
                for action, code in _POINTER_BUTTONS.items():
                    if code in keys:
                        evdev.setdefault(f'PLAYER_{nplayer}_{action}', f'{node}:KEY:{code}')
                _logger.debug('linuxloader: player %s aims with %s (%s)', nplayer, node, axis)

        # Pads (and wheels, driving the same way): the players without a gun.
        # Rockin' Bowl-O-Rama and Go Go Strike read them themselves (their
        # trackball is the left stick, which evdev mode does not turn into a
        # trackball), Orange County Choppers Pinball too (shoulders, triggers
        # and face buttons of its own), and the IGS games of kind igsown.
        for nplayer, pad in enumerate(playersControllers[:max_players] if kind not in ('bowl', 'gogostrike', 'occpinball', 'igsown') else [], start=1):
            # Deal or No Deal: the first pad joins P1's gun or mouse.
            if nplayer > gun_players or kind == 'dond':
                wheel = system.config.use_wheels and pad.device_path in wheels
                _setup_pad(evdev, kind, nplayer, pad, wheel=wheel)

        # No controller, gun or pointer mapped: linuxloader's own input, the
        # keyboard (evdev mode reads nothing but the [EVDEV] devices).
        if not evdev:
            conf['Input']['INPUT_MODE'] = '1'

        lines: list[str] = []
        for section, values in conf.items():
            lines.append(f'[{section}]')
            lines.extend(f'{key} = {value}' for key, value in values.items())
            lines.append('')
            print("evdev final :", evdev, file=sys.stderr)
            print("conf Display :", conf['Display'], file=sys.stderr)            
        config_file.write_text('\n'.join(lines))
        _logger.debug('linuxloader config (%s) %s:\n%s', kind, config_file, '\n'.join(lines))

        # Games kept in the cabinet's layout (Pink Panther, Ghostbusters) have
        # the binary, its hasp/ and bezel.png in pm/, the cabinet's /pm.
        if not (game_dir / 'game').is_file() and (game_dir / 'pm' / 'game').is_file():
            game_dir = game_dir / 'pm'
        # America's Army (Global VR) runs from its System/ directory.
        if (game_dir / 'System' / 'armyops-bin').is_file():
            game_dir = game_dir / 'System'
        # The Act (Cecropia) keeps the cabinet's ~/dist/decaf: it starts in
        # bin/, its libraries (uClibc's names, FFmpeg 2006's, sqlite,
        # sdl12-compat) in bin/lib.
        if (game_dir / 'decaf' / 'bin' / 'decaf_Linux').is_file():
            game_dir = game_dir / 'decaf' / 'bin'
        # Speed Driver: TeknoRaven's game/ (sdlinux and its lib_extra/).
        if (game_dir / 'game' / 'sdlinux').is_file():
            game_dir = game_dir / 'game'
        # Speed Driver 3/4, Speed Rider, Power Truck: their game/ (sd3;
        # olympus, the cabinet's /SD4/readwrite beside ../data; SR; pt).
        elif any((game_dir / 'game' / exe).is_file() for exe in ('sd3', 'olympus', 'SR', 'pt')):
            game_dir = game_dir / 'game'
        # Speed Rider's disk dump: the cabinet's bin_linux/ beside data/,
        # rewrite/ and lib/.
        elif (game_dir / 'bin_linux' / 'SR').is_file():
            game_dir = game_dir / 'bin_linux'
        # Percussion Master 2008, Rock Fever 5, MuziBox, Fish Hunter SKL 2:
        # TeknoRaven's game/; Percussion Master 3: game/exe.
        # Ocean Party, Demon Hunter, Scratch: game/; Hero of Robots: game/exe.
        elif any((game_dir / 'game' / exe).is_file() for exe in ('PM2008v2', 'RF5v2', 'mb', 'FHSKLv2-8p',
                                                                  'OceanParty', 'zombie', 'SWIN')):
            game_dir = game_dir / 'game'
        elif any((game_dir / 'game' / 'exe' / exe).is_file() for exe in ('pm3', 'child_linux')):
            game_dir = game_dir / 'game' / 'exe'
        # Speed Rider 2: game/bin_linux beside ../data.
        elif (game_dir / 'game' / 'bin_linux' / 'speedrider2').is_file():
            game_dir = game_dir / 'game' / 'bin_linux'
        # Gaelco: Ring Riders' and Tuning Race's salidas on the cabinet's disk.
        for salidas in ('home/joc2001/joc2003/salidas', 'home/joc2001/joc2004/salidas'):
            if any((game_dir / salidas / exe).is_file() for exe in ('gameport', 'car')):
                game_dir = game_dir / salidas
                break
        _fix_pt2_sound_daemon(game_dir)
        if kind == 'templerun' and (game_dir / 'tr').is_file():
            return self._temple_run(system, game_dir, playersControllers, gameResolution)
        if kind == 'seawolf' and (game_dir / 'seawolf').is_file():
            return self._seawolf(system, game_dir, playersControllers)
        command = [str(LINUXLOADER_DIR / 'linuxloader'), '-g', str(game_dir), '-c', str(config_file)]
        if system.config.get_bool('linuxloader_test'):
            command.append('-t')

        os.chdir(LINUXLOADER_DIR)
        version = _detect_batocera_version()
        print("Batocera Version :", version, file=sys.stderr)
        print("Debug command :", command, file=sys.stderr)        

        library_dirs = ['/lib32/pulseaudio', '/lib32', '/lib32/extralibs', str(game_dir / 'lib')]
        if kind == 'speeddriver':
            library_dirs.append(str(game_dir / 'lib_extra'))
        if kind in ('speeddriver234', 'speedrider'):
            # lib/ before Batocera's: its libpcsclite.so.1 is a stub without
            # the SCardCancelTransaction/SCardSetTimeout libcasmcard links.
            library_dirs.remove(str(game_dir / 'lib'))
            library_dirs.insert(0, str(game_dir / 'lib'))
            # Speed Rider's disk dump: the cabinet's legacy libraries
            # (libstdc++.so.5, X11R6's, libpcsclite.so.0) in ../lib.
            if game_dir.name == 'bin_linux' and (game_dir / 'SR').is_file():
                library_dirs.insert(0, str(game_dir.parent / 'lib'))
            # Their libraries beside the ELF (Ogre, Scaleform, Cg...), in
            # libso/ and lib_extra/, their flattened links first.
            dirs = [game_dir] + [game_dir / d for d in ('libso', 'lib_extra') if (game_dir / d).is_dir()]
            links = _flattened_links(kind, dirs)
            if links:
                library_dirs.insert(0, str(links))
            library_dirs.extend(str(d) for d in dirs)
        if kind == 'igsown':
            # Their own libraries first, as their run scripts have them:
            # libso/ (libcasmcard.so), lib/ and the ELF's directory, PM3's
            # ../lib, libso/ and ../data/so, Rock Fever 4's runtime/, Panda
            # Family's runtime/lib (libIGS_API.so), after lib/. Not a runtime/
            # lib that is the cabinet's uClibc root (EZ Touch's: its old
            # libgcc_s, libpthread and libz would replace the host's, the
            # host's libstdc++ then failing; its uClibc stand-ins in lib/).
            library_dirs.remove(str(game_dir / 'lib'))
            runtime_lib = game_dir / 'runtime' / 'lib'
            if (runtime_lib / 'ld-uClibc.so.0').exists():
                runtime_lib = None
            dirs = [game_dir / 'lib', runtime_lib, game_dir / 'libso', game_dir / 'runtime', game_dir,
                    game_dir.parent / 'lib', game_dir.parent / 'data' / 'so']
            library_dirs[:0] = [str(d) for d in dirs if d is not None and d.is_dir()]
        if kind == 'occpinball':
            # Its lib/ is the cabinet's /game/dynamic/lib, with its glibc.
            library_dirs.remove(str(game_dir / 'lib'))
        if kind == 'wmmt4':
            # lib/ before Batocera's: /lib32/extralibs has an older
            # libcrypto.so.0.9.8, without the CRYPTO_memcmp its libssl needs.
            library_dirs.remove(str(game_dir / 'lib'))
            library_dirs.insert(0, str(game_dir / 'lib'))
        if (game_dir / 'n_gun_station_rel_opt_es1').is_file():
            # Gundam: Bonds of the Battlefield: lib/ (OpenSSL 0.9.8, libcrypt
            # 2.7, the libcurl shim) before Batocera's: its libssl needs its
            # own libcrypto (EVP_idea_cbc), not /lib32/extralibs' one.
            library_dirs.remove(str(game_dir / 'lib'))
            library_dirs.insert(0, str(game_dir / 'lib'))

        # Libs supplémentaires uniquement pour Batocera 42
        if version == 42:
            library_dirs.append(str(LINUXLOADER_DIR / 'lib'))           
        library_dirs.extend(['/lib', '/usr/lib', str(LINUXLOADER_DIR)])
        print("Chargement des libs : ", library_dirs, file=sys.stderr)
        # Go Go Strike's 640x480 window scaled to the screen by gamescope
        # (unless the gamescope option already wraps the command).
        if kind == 'gogostrike' and not system.config.get_bool('gamescope'):
            command = self._gamescope_command(
                system.config,
                command,
                gameResolution,
                default_nested=('640', '480'),
                fullscreen=True,
                default_scaler=True,
                default_filter=True,
            )
        elif (
            system.config.get('gamescope') != '0'
            and not system.config.get_bool('gamescope')
            and self._gamescope_options_set(system.config)
        ):
            command = self._gamescope_command(system.config, command, gameResolution)

        os.chdir(LINUXLOADER_DIR)
        return Command.Command(
            array=command,
            env={
                # /lib32/libpulsecommon-17.0.so links to the 64-bit library:
                # the 32-bit one is in /lib32/pulseaudio (The Walking Dead
                # links libpulse).
                # Per-game dependencies (e.g. Ghostbusters' libcsv/libesd)
                # live in lib/ beside game, for flat and cabinet layouts.
                'LD_LIBRARY_PATH': ':'.join(library_dirs),
                'LIBGL_DRIVERS_PATH': '/lib32/dri:/usr/lib/dri',
                'SPA_PLUGIN_DIR': '/lib32/spa-0.2:/usr/lib/spa-0.2',
                'PIPEWIRE_MODULE_DIR': '/lib32/pipewire-0.3:/usr/lib/pipewire-0.3',
                'SDL_GAMECONTROLLERCONFIG': generate_sdl_game_controller_config(playersControllers),
                'SDL_JOYSTICK_HIDAPI': '0',
            },
        )
