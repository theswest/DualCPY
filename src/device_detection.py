# DualCPY - Dual-screen scrcpy docking and control UI for Windows
# Copyright (C) 2026 the_swest
# Contact: Github issues
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

# src/device_detection.py

import re
import os
import sys
import time
import shutil
import win32api
import win32con
import pywintypes
import win32process
import logging
import subprocess

logger = logging.getLogger(__name__)

ADB_INFO_TIMEOUT = 5
ADB_DISPLAY_TIMEOUT = 10

ADB_SERVER_TIMEOUT = 30

# How long to wait for a device to become ready on launch
DEVICE_WAIT_TIMEOUT = 6
DEVICE_POLL_INTERVAL = 0.5

# State used for devices that are ready but only have one display
SINGLE_SCREEN = "single screen"

# Access needed to read a process path and close it
ADB_PROCESS_ACCESS = (
    win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ | win32con.PROCESS_TERMINATE
)

CREATE_NO_WINDOW = 0x08000000

# Map key names to Android prop keys
DEVICE_PROPS = {
    "model":        "ro.product.model",
    "manufacturer": "ro.product.manufacturer",
    "android":      "ro.build.version.release",
    "api_level":    "ro.build.version.sdk",
    "cpu_abi":      "ro.product.cpu.abi",
    "device":       "ro.product.device",
}


def resolve_adb(name):
    """
    Locate a bundled binary (scrcpy / adb)

    Search order:
      1. PyInstaller bundle (sys._MEIPASS/bin/) when running as a frozen exe
      2. ./bin next to the running script or exe
      3. The current working directory's bin/
      4. System PATH
    """
    logger.debug(f"Resolving binary: {name}")

    candidates = []

    # PyInstaller _MEIPASS unpacked bundle
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(os.path.join(meipass, "bin", f"{name}.exe"))

    # ./bin next to the script/exe
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(sys.executable)
    else:
        exe_dir = os.path.dirname(os.path.abspath(__file__))
        # src/ -> project root
        exe_dir = os.path.dirname(exe_dir)
    candidates.append(os.path.join(exe_dir, "bin", f"{name}.exe"))

    # cwd
    candidates.append(os.path.join(os.getcwd(), "bin", f"{name}.exe"))

    for path in candidates:
        if os.path.exists(path):
            logger.info(f"Found {name} at: {path}")
            return path

    # System PATH
    found = shutil.which(name)
    if found:
        logger.info(f"Found {name} in system PATH: {found}")
        return found

    logger.warning(f"Binary '{name}' not found (checked: {candidates})")
    return None

def start_adb_server(adb_bin):
    """Start the ADB server if it is not running. Returns False if that failed."""
    try:
        subprocess.run(
            [adb_bin, "start-server"],
            capture_output=True,
            text=True,
            timeout=ADB_SERVER_TIMEOUT,
            creationflags=CREATE_NO_WINDOW,
        )
        return True
    except Exception as e:
        logger.error(f"Failed to start ADB server: {e}")
        return False


def get_device_states(adb_bin):
    """
    Returns every device ADB knows about as {serial: state}.
    The state is "device" when it is ready, or e.g. "unauthorized" / "offline".
    """
    try:
        result = subprocess.run(
            [adb_bin, "devices"],
            capture_output=True,
            text=True,
            timeout=ADB_SERVER_TIMEOUT,
            creationflags=CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        logger.error("'adb devices' timed out")
        return {}
    except Exception as e:
        logger.error(f"Device detection failed: {e}")
        return {}

    if result.returncode != 0:
        logger.error(f"'adb devices' failed with code {result.returncode}")
        return {}

    return parse_device_states(result.stdout)


def parse_device_states(output):
    """Parse the output of 'adb devices' into {serial: state}"""
    states = {}
    for line in output.splitlines():
        # Device lines are "serial<TAB>state", everything else is a header or notice
        serial, tab, state = line.strip().partition("\t")
        if tab:
            states[serial] = state.strip()
    return states


def detect_devices(adb_bin):
    """
    Returns the serials of all authorized devices connected over ADB
    """
    if not adb_bin:
        logger.error("Cannot detect device: ADB binary not found")
        return []

    if not start_adb_server(adb_bin):
        return []

    return [serial for serial, state in get_device_states(adb_bin).items() if state == "device"]


def find_dual_screen_device(adb_bin, timeout=DEVICE_WAIT_TIMEOUT):
    """
    Wait for a device with two displays and return (serial, states).

    ADB often needs a few seconds after it starts before a USB device shows up
    or stops being "offline", so asking only once can miss a connected device.

    serial is None if nothing usable was found. states then explains why, with
    devices that are ready but have one display listed as SINGLE_SCREEN.
    """
    logger.info("Starting device detection with ADB")

    if not adb_bin:
        logger.error("Cannot detect device: ADB binary not found")
        return None, {}

    if not start_adb_server(adb_bin):
        return None, {}

    reconnected = False
    deadline = time.monotonic() + timeout

    while True:
        states = get_device_states(adb_bin)

        for serial, state in states.items():
            if state != "device":
                continue
            if len(get_display_list(adb_bin, serial)) >= 2:
                logger.info(f"Dual-screen device detected: {serial}")
                return serial, states
            states[serial] = SINGLE_SCREEN

        if "offline" in states.values() and not reconnected:
            logger.info("Device is offline, asking ADB to reconnect it")
            reconnect_offline_devices(adb_bin)
            reconnected = True

        if time.monotonic() >= deadline:
            logger.warning(f"No usable dual-screen device found: {states}")
            return None, states

        time.sleep(DEVICE_POLL_INTERVAL)


def reconnect_offline_devices(adb_bin):
    """Ask ADB to reset the connection to devices stuck in the "offline" state"""
    try:
        subprocess.run(
            [adb_bin, "reconnect", "offline"],
            capture_output=True,
            timeout=ADB_INFO_TIMEOUT,
            creationflags=CREATE_NO_WINDOW,
        )
    except Exception as e:
        logger.warning(f"Could not reconnect offline devices: {e}")


def reconnect_wireless_device(adb_bin, serial):
    """Reconnect to the wireless device that was used last time"""
    logger.info(f"Reconnecting to {serial}")
    try:
        subprocess.run(
            [adb_bin, "connect", serial],
            capture_output=True,
            timeout=ADB_INFO_TIMEOUT,
            creationflags=CREATE_NO_WINDOW,
        )
    except Exception as e:
        logger.warning(f"Could not reconnect to {serial}: {e}")


def stop_bundled_adb(adb_bin):
    """
    Close the adb.exe processes that belong to DualCPY.

    They are matched by their full path, so an ADB server started by another
    program (such as Android Studio) is left alone.
    """
    if not adb_bin:
        return

    own_path = os.path.normcase(os.path.abspath(adb_bin))

    for pid in win32process.EnumProcesses():
        try:
            handle = win32api.OpenProcess(ADB_PROCESS_ACCESS, False, pid)
        except pywintypes.error:
            continue  # System process, or it already exited

        try:
            path = win32process.GetModuleFileNameEx(handle, 0)
            if os.path.normcase(path) == own_path:
                win32api.TerminateProcess(handle, 0)
                logger.info(f"Stopped adb.exe (PID: {pid})")
        except pywintypes.error as e:
            logger.debug(f"Could not check process {pid}: {e}")
        finally:
            win32api.CloseHandle(handle)


def is_device_ready(adb_bin, serial):
    """Check that a device is connected and has finished starting up"""
    if get_device_states(adb_bin).get(serial) != "device":
        return False

    try:
        result = subprocess.run(
            [adb_bin, "-s", serial, "shell", "getprop", "sys.boot_completed"],
            capture_output=True,
            text=True,
            timeout=ADB_INFO_TIMEOUT,
            creationflags=CREATE_NO_WINDOW,
        )
    except Exception as e:
        logger.debug(f"Could not check if {serial} has started up: {e}")
        return False

    return result.stdout.strip() == "1"


def get_device_info(adb_bin, serial):
    """
    Get device properties with adb shell and getprop
    """
    info = {}

    for key, prop in DEVICE_PROPS.items():
        try:
            result = subprocess.run(
                [adb_bin, "-s", serial, "shell", "getprop", prop],
                capture_output=True,
                text=True,
                timeout=ADB_INFO_TIMEOUT,
                creationflags=CREATE_NO_WINDOW,
            )
            if result.returncode == 0:
                info[key] = result.stdout.strip()
            else:
                logger.warning(f"getprop {prop} returned code {result.returncode}")
                info[key] = None
        except subprocess.TimeoutExpired:
            logger.warning(f"Timeout fetching {prop}")
            info[key] = None
        except Exception as e:
            logger.error(f"Error fetching {prop}: {e}")
            info[key] = None

    logger.debug(f"Device info: {info}")
    return info

def get_display_list(adb_bin, serial):
    """
    Gets display IDs and resolutions from the mViewports line in dumpsys display
    """
    try:
        result = subprocess.run(
            [adb_bin, "-s", serial, "shell",
             "dumpsys display | grep mViewports"],
            capture_output=True,
            text=True,
            timeout=ADB_DISPLAY_TIMEOUT,
            creationflags=CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        logger.warning("Timeout fetching display list")
        return []
    except Exception as e:
        logger.error(f"Error fetching display list: {e}")
        return []

    displays = []

    # Each display appears as: displayId=N, ..., deviceWidth=W, deviceHeight=H
    matches = re.findall(r'displayId=(\d+).*?deviceWidth=(\d+),\s*deviceHeight=(\d+)', result.stdout)

    for display_id, width, height in matches:
        displays.append({
            "id": display_id,
            "width": int(width),
            "height": int(height),
        })

    logger.info(f"Displays found: {displays}")
    return displays