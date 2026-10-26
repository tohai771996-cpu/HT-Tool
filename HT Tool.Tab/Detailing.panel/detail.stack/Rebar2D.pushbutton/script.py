# -*- coding: utf-8 -*-

__title__ = "2D Rebar\nShape"
__doc__ = "Draw standard rebar shapes as grouped detail lines."

import os
import sys
import importlib

from Autodesk.Revit.UI import TaskDialog

# Get UIDocument since we need Selection.PickPoint
uidoc = __revit__.ActiveUIDocument

TOOL_ROOT = os.path.dirname(os.path.abspath(__file__))
VIEW_DIR = os.path.join(TOOL_ROOT, "view")
VIEW_MODEL_DIR = os.path.join(TOOL_ROOT, "view_model")
SERVICE_DIR = os.path.join(TOOL_ROOT, "services")

for path in [VIEW_DIR, VIEW_MODEL_DIR, SERVICE_DIR]:
    if os.path.exists(path) and path not in sys.path:
        sys.path.insert(0, path)

try:
    # Force clear our custom modules from sys.modules so they reload during development
    for mod_name in ['rebar2d_drawer_view', 'rebar2d_drawer_vm', 'rebar_draw_service']:
        if mod_name in sys.modules:
            del sys.modules[mod_name]

    view_module = importlib.import_module("rebar2d_drawer_view")
    from Autodesk.Revit.Exceptions import OperationCanceledException
    
    # We must remember the last input values to restore them when the window reopens
    last_shape_index = 0
    last_ls_index = 0
    
    # Try to find default Line Style containing "3"
    view_tmp = view_module.Rebar2DDrawerView(uidoc)
    if view_tmp.vm.LineStyles:
        for i, ls_wrap in enumerate(view_tmp.vm.LineStyles):
            if ls_wrap.Name == "Line 3" or ls_wrap.Name == "3":
                last_ls_index = i
                break
        else:
            # Fallback search if exact match not found
            for i, ls_wrap in enumerate(view_tmp.vm.LineStyles):
                if "3" in ls_wrap.Name:
                    last_ls_index = i
                    break
    view_tmp.Close()
                    
    last_a, last_b, last_c, last_r = 1000.0, 500.0, 500.0, 30.0
    
    while True:
        # Initialize UI inside the loop to create a fresh Window object each time
        v = view_module.Rebar2DDrawerView(uidoc)
        v.vm.SelectedShape = v.vm.Shapes[last_shape_index]
        if v.vm.LineStyles and len(v.vm.LineStyles) > last_ls_index:
            v.vm.SelectedLineStyle = v.vm.LineStyles[last_ls_index]
        v.vm.DimA, v.vm.DimB, v.vm.DimC, v.vm.DimR = last_a, last_b, last_c, last_r
        
        if not v.show_dialog_custom():
            break # User closed the window
            
        # Save last inputs
        last_shape_index = v.vm.Shapes.index(v.vm.SelectedShape)
        if v.vm.LineStyles and v.vm.SelectedLineStyle:
            last_ls_index = v.vm.LineStyles.index(v.vm.SelectedLineStyle)
        last_a, last_b, last_c, last_r = v.vm.DimA, v.vm.DimB, v.vm.DimC, v.vm.DimR
        
        shape_id = v.vm.SelectedShape.Id
        ls = v.vm.SelectedLineStyle.GraphicsStyle if v.vm.SelectedLineStyle else None
        
        try:
            pt = uidoc.Selection.PickPoint("Pick insertion point for rebar shape")
            v.service.draw_shape(shape_id, v.vm.DimA, v.vm.DimB, v.vm.DimC, v.vm.DimR, ls, pt)
        except OperationCanceledException:
            pass # User pressed ESC during PickPoint, we just loop back and show dialog
            
except Exception as ex:
    import traceback
    TaskDialog.Show("Rebar2D Tool Error", traceback.format_exc())
