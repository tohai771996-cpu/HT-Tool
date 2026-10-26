# -*- coding: utf-8 -*-

__title__ = "Batch Sheet\nCreator"
__doc__ = "Automatically creates sheets, duplicates views, and places them at the same location."

import os
import sys
import importlib

from Autodesk.Revit.UI import TaskDialog
from Autodesk.Revit.DB import Document

# Since this is a pyRevit script, __revit__ is available
doc = __revit__.ActiveUIDocument.Document

TOOL_ROOT = os.path.dirname(os.path.abspath(__file__))
VIEW_DIR = os.path.join(TOOL_ROOT, "view")
VIEW_MODEL_DIR = os.path.join(TOOL_ROOT, "view_model")
SERVICE_DIR = os.path.join(TOOL_ROOT, "services")

for path in [VIEW_DIR, VIEW_MODEL_DIR, SERVICE_DIR]:
    if os.path.exists(path) and path not in sys.path:
        sys.path.insert(0, path)

try:
    # Try to use htools_bootstrap if available, else just run
    try:
        import htools_bootstrap
        htools_bootstrap.clear_repo_modules()
    except ImportError:
        pass

    # Force clear our custom modules from sys.modules so they reload
    for mod_name in ['batch_sheet_creator_view', 'batch_sheet_creator_vm', 'sheet_view_service', 'excel_service']:
        if mod_name in sys.modules:
            del sys.modules[mod_name]

    view_module = importlib.import_module("batch_sheet_creator_view")
        
    # Since the window is modeless, we just initialize it and let it run.
    # The actual execution happens via ExternalEvent inside the view module.
    v = view_module.BatchSheetCreatorView(doc)
    
except Exception as ex:
    import traceback
    TaskDialog.Show("Batch Sheet Creator Error", traceback.format_exc())
