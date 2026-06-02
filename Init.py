# -*- coding: utf-8 -*-
# Infrastructure Workbench - Init.py

import os
import sys
import FreeCAD as App

INFRASTRUCTURE_VERSION = "0.1.0"

# Safe path detection
try:
    INFRASTRUCTURE_PATH = os.path.dirname(os.path.abspath(__file__))
except NameError:
    INFRASTRUCTURE_PATH = None
    for p in sys.path:
        if os.path.exists(os.path.join(p, "InfraAlignment")):
            INFRASTRUCTURE_PATH = p
            break

if INFRASTRUCTURE_PATH and INFRASTRUCTURE_PATH not in sys.path:
    sys.path.insert(0, INFRASTRUCTURE_PATH)

App.Console.PrintLog(
    "[Infrastructure] Init.py v%s path=%s\n"
    % (INFRASTRUCTURE_VERSION, INFRASTRUCTURE_PATH)
)
