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

# build.py

import os
import PyInstaller.__main__

# PyInstaller needs the folder to exist, and a fresh clone does not have it
os.makedirs("logs", exist_ok=True)

PyInstaller.__main__.run(
    [
        "main.py",
        "--onedir",
        "--noconsole",
        "--clean",
        "--name=DualCPY",
        "--add-data=config;config",
        "--add-data=bin;bin",
        "--add-data=logs;logs",
        "--add-data=assets/fonts;assets/fonts",
        "--add-data=assets/icon.png;assets",
        "--add-data=assets/icon.ico;assets",
        "--add-data=assets/icons;assets/icons",
        "--icon=assets/icon.ico",
        "-y",
    ]
)
