# -*- coding: utf-8 -*-
"""Auto-dimension Precast Assembly elements in Active View.

Hunter Precast / Toyo Construction Standards.
Supports Assembly Detail/Elevation/Section Views:
- Dynamic scanning of families present in the active view/assembly.
- WPF UI selection dialog with remember-choice config.
- Precise reference binding to avoid cross-referencing between families:
  * Void Tubes (HPCE - Void Tube) -> CenterFrontBack (:4:SURFACE)
  * Grout Tubes (HPCE - Grout Tube - Dowel as built) -> CenterFrontBack (:4:SURFACE)
  * Bracing Ferrules (HPCE_FERRULE-PROP W BRACING_V2) -> CenterFrontBack and Height
  * Lifters (HPCE - Lifter - 10T / HPCE - Face Lifter) -> Top Lifters and Side Lifters
  * Wall Overall Dimensions (Width and Height)
- Layered auto-offset placement.

100% English UI and author metadata standard: author = "TK Tools".
"""

__title__  = "Auto Dim\nPro"
__author__ = "Hai To"
__persistentengine__ = True

import os
import clr
clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")
clr.AddReference("PresentationCore")
clr.AddReference("PresentationFramework")

from System.Collections.Generic import List
from Autodesk.Revit.DB import (
    BuiltInCategory, BuiltInParameter, ElementId, FilteredElementCollector,
    DimensionType, DimensionStyleType, Line, XYZ, Reference, ReferenceArray,
    FamilyInstance, FamilyInstanceReferenceType, Wall, Solid, PlanarFace,
    GeometryInstance, Options, GraphicsStyleType
)
from pyrevit import forms, revit, script
import System
from System.Windows import Point, Thickness, CornerRadius, RoutedEventHandler
import System.Windows.Media as WpfMedia
import System.Windows.Shapes as WpfShapes
import System.Windows.Controls as WpfControls
from System.Windows.Controls.Primitives import ButtonBase

PALETTE_HEX = [
    "#0284C7", # Sky Blue
    "#10B981", # Emerald Green
    "#F59E0B", # Amber
    "#8B5CF6", # Purple
    "#EF4444", # Red
    "#EC4899", # Pink
    "#06B6D4", # Cyan
    "#EAB308", # Yellow
    "#14B8A6", # Teal
    "#6366F1", # Indigo
]

def hex_to_brush(hex_str):
    hex_str = hex_str.lstrip('#')
    r = int(hex_str[0:2], 16)
    g = int(hex_str[2:4], 16)
    b = int(hex_str[4:6], 16)
    return WpfMedia.SolidColorBrush(WpfMedia.Color.FromRgb(r, g, b))

def extract_wall_2d_loops(wall, view):
    view_dir = view.ViewDirection
    view_right = view.RightDirection
    view_up = view.UpDirection

    opt = Options()
    opt.View = view
    opt.ComputeReferences = False
    opt.IncludeNonVisibleObjects = False

    geom = wall.get_Geometry(opt)
    if not geom:
        return None, []

    front_face = None
    max_area = 0.0
    for obj in geom:
        if isinstance(obj, Solid) and obj.Faces.Size > 0:
            for face in obj.Faces:
                if isinstance(face, PlanarFace):
                    dot = abs(face.FaceNormal.DotProduct(view_dir))
                    if dot > 0.8:
                        if face.Area > max_area:
                            max_area = face.Area
                            front_face = face

    if not front_face or front_face.EdgeLoops.Size == 0:
        return None, []

    outer_loop = front_face.EdgeLoops.get_Item(0)
    outer_pts = []
    for e in outer_loop:
        c = e.AsCurve()
        tess = c.Tessellate()
        for pt in tess:
            u = pt.DotProduct(view_right)
            v = pt.DotProduct(view_up)
            outer_pts.append((u, v))

    openings_pts = []
    if front_face.EdgeLoops.Size > 1:
        for i in range(1, front_face.EdgeLoops.Size):
            loop = front_face.EdgeLoops.get_Item(i)
            hole_pts = []
            for e in loop:
                c = e.AsCurve()
                tess = c.Tessellate()
                for pt in tess:
                    u = pt.DotProduct(view_right)
                    v = pt.DotProduct(view_up)
                    hole_pts.append((u, v))
            if hole_pts:
                openings_pts.append(hole_pts)

    return outer_pts, openings_pts


doc   = revit.doc
uidoc = revit.uidoc

MM_TO_FEET = 1.0 / 304.8
FEET_TO_MM = 304.8


class FamilyItemViewModel(object):
    def __init__(self, family_name, elements, is_checked=True):
        self.FamilyName = family_name
        self.Elements = elements
        self.Count = len(elements)
        self.DisplayName = "{} ({} instances)".format(family_name, self.Count)
        self.IsChecked = is_checked


class AutoDimAssemblyWindow(forms.WPFWindow):
    def __init__(self, xaml_path, view_name, assembly_name, family_items, dim_types, spot_types, config):
        forms.WPFWindow.__init__(self, xaml_path)
        self.confirmed = False
        self.family_items = family_items
        self.dim_types = dim_types
        self.spot_types = spot_types
        self.selected_dim_type = None
        self.selected_spot_type = None
        self.include_overall = True
        self.auto_spot_elev = True

        self.lblSubTitle.Text = "Assembly: {} | View: {}".format(assembly_name, view_name)
        
        # Apply saved checked state if available
        saved_checked = config.get_option("family_checked", {})
        if saved_checked and isinstance(saved_checked, dict):
            for item in self.family_items:
                if item.FamilyName in saved_checked:
                    item.IsChecked = bool(saved_checked[item.FamilyName])

        # Apply saved offsets
        saved_offsets = config.get_option("dim_offsets", {})
        self.txtTopOffset.Text = str(saved_offsets.get("top", 450.0))
        self.txtBottomOffset.Text = str(saved_offsets.get("bottom", 450.0))
        self.txtLeftOffset.Text = str(saved_offsets.get("left", 600.0))
        self.txtLayerSpacing.Text = str(saved_offsets.get("spacing", 250.0))

        self.lstFamilies.ItemsSource = self.family_items

        # Populate Dim Types
        type_names = [name for name, dt in self.dim_types]
        self.cboDimType.ItemsSource = type_names
        default_idx = 0
        for i, name in enumerate(type_names):
            if "2.5 MS ARIAL NARROW" in name:
                default_idx = i
                break
        self.cboDimType.SelectedIndex = default_idx

        # Populate Spot Elevation Types (Default: Top -> "1. TOP - SD", Bottom -> "1. BOP - SD")
        spot_names = [name for name, dt in self.spot_types]
        self.cboSpotTypeTop.ItemsSource = spot_names
        self.cboSpotTypeBottom.ItemsSource = spot_names

        saved_top_name = ""
        saved_bot_name = ""
        try:
            saved_top_name = config.get_option("spot_type_top_name", "")
        except Exception:
            saved_top_name = ""
        try:
            saved_bot_name = config.get_option("spot_type_bottom_name", "")
        except Exception:
            saved_bot_name = ""

        def_top_idx = -1
        def_bot_idx = -1

        if saved_top_name and saved_top_name in spot_names:
            def_top_idx = spot_names.index(saved_top_name)
        else:
            for i, n in enumerate(spot_names):
                if "1. TOP - SD" in n:
                    def_top_idx = i
                    break
            if def_top_idx == -1:
                for i, n in enumerate(spot_names):
                    if "TOP - SD" in n or "TOP" in n.upper():
                        def_top_idx = i
                        break

        if saved_bot_name and saved_bot_name in spot_names:
            def_bot_idx = spot_names.index(saved_bot_name)
        else:
            for i, n in enumerate(spot_names):
                if "1. BOP - SD" in n:
                    def_bot_idx = i
                    break
            if def_bot_idx == -1:
                for i, n in enumerate(spot_names):
                    if "BOP - SD" in n or "BOP" in n.upper() or "BOT" in n.upper():
                        def_bot_idx = i
                        break

        if spot_names:
            self.cboSpotTypeTop.SelectedIndex = def_top_idx if def_top_idx != -1 else 0
            self.cboSpotTypeBottom.SelectedIndex = def_bot_idx if def_bot_idx != -1 else 0
            
        self.chkSpotElevTop.IsChecked = config.get_option("spot_elev_top", True)
        self.chkSpotElevBottom.IsChecked = config.get_option("spot_elev_bottom", True)
        if hasattr(self, 'chkDiagonalDim'):
            self.chkDiagonalDim.IsChecked = config.get_option("include_diagonal", True)

        # Event wiring
        self.btnScan.Click += self._on_scan
        self.btnSelectAll.Click += self._on_select_all
        self.btnSelectNone.Click += self._on_select_none
        self.btnClose.Click += self._on_close
        self.btnRun.Click += self._on_run

        # 2D Live Preview caching & event wiring
        self.preview_wall_outer = []
        self.preview_wall_openings = []
        self.preview_elements = []
        self.preview_colors = {}

        self.txtTopOffset.TextChanged += self._on_param_changed
        self.txtBottomOffset.TextChanged += self._on_param_changed
        self.txtLeftOffset.TextChanged += self._on_param_changed
        self.txtLayerSpacing.TextChanged += self._on_param_changed
        self.chkOverallDims.Click += self._on_param_changed
        self.chkSpotElevTop.Click += self._on_param_changed
        self.chkSpotElevBottom.Click += self._on_param_changed
        if hasattr(self, 'chkDiagonalDim'):
            self.chkDiagonalDim.Click += self._on_param_changed
        self.canvasPreview.SizeChanged += self._on_canvas_size_changed

        self.lstFamilies.AddHandler(ButtonBase.ClickEvent, RoutedEventHandler(self._on_list_item_clicked))

    def _on_select_all(self, sender, e):
        for item in self.family_items:
            item.IsChecked = True
        self.lstFamilies.Items.Refresh()
        self.redraw_preview()

    def _on_select_none(self, sender, e):
        for item in self.family_items:
            item.IsChecked = False
        self.lstFamilies.Items.Refresh()
        self.redraw_preview()

    def _on_param_changed(self, sender, e):
        self.redraw_preview()

    def _on_canvas_size_changed(self, sender, e):
        self.redraw_preview()

    def _on_list_item_clicked(self, sender, e):
        self.redraw_preview()

    def _save_current_settings(self):
        try:
            config = script.get_config()
            sel_t = self.cboSpotTypeTop.SelectedItem
            sel_b = self.cboSpotTypeBottom.SelectedItem
            if sel_t:
                config.set_option("spot_type_top_name", str(sel_t))
            if sel_b:
                config.set_option("spot_type_bottom_name", str(sel_b))
            config.set_option("spot_elev_top", bool(self.chkSpotElevTop.IsChecked))
            config.set_option("spot_elev_bottom", bool(self.chkSpotElevBottom.IsChecked))
            if hasattr(self, 'chkDiagonalDim'):
                config.set_option("include_diagonal", bool(self.chkDiagonalDim.IsChecked))
            script.save_config()
        except Exception:
            pass

    def _on_close(self, sender, e):
        self._save_current_settings()
        self.Close()

    def _on_scan(self, sender, e):
        from Autodesk.Revit.DB import BuiltInParameter, ElementId, FilteredElementCollector, BuiltInCategory, FamilyInstance, Wall
        from pyrevit import HOST_APP

        uiapp = HOST_APP.uiapp
        doc = uiapp.ActiveUIDocument.Document
        active_view = doc.ActiveView

        if not active_view or active_view.IsTemplate:
            self.lblSubTitle.Text = "Please activate a valid Project View."
            return

        assembly_name = "None"
        assembly_inst = None
        param_a = active_view.get_Parameter(BuiltInParameter.VIEW_ASSOCIATED_ASSEMBLY_INSTANCE_ID)
        if param_a and param_a.AsElementId() != ElementId.InvalidElementId:
            assembly_inst = doc.GetElement(param_a.AsElementId())
            if assembly_inst:
                assembly_name = getattr(assembly_inst, 'AssemblyTypeName', 'Assembly')

        all_elements = []
        if assembly_inst:
            for mid in assembly_inst.GetMemberIds():
                e_inst = doc.GetElement(mid)
                if e_inst: all_elements.append(e_inst)
        else:
            walls_col = FilteredElementCollector(doc, active_view.Id).OfCategory(BuiltInCategory.OST_Walls).WhereElementIsNotElementType().ToElements()
            fams_col = FilteredElementCollector(doc, active_view.Id).OfClass(FamilyInstance).ToElements()
            all_elements = list(walls_col) + list(fams_col)

        walls = [e_inst for e_inst in all_elements if isinstance(e_inst, Wall)]
        if not walls:
            self.lblSubTitle.Text = "No Wall found in current view/assembly."
            self.family_items = []
            self.lstFamilies.ItemsSource = None
            return
            
        fam_dict = {}
        for e_inst in all_elements:
            if isinstance(e_inst, FamilyInstance):
                sym = e_inst.Symbol
                fname = sym.FamilyName if sym else "Unknown"
                if fname not in fam_dict: fam_dict[fname] = []
                fam_dict[fname].append(e_inst)

        config = script.get_config()
        saved_checked = config.get_option("family_checked", {})
        fam_view_models = []
        for fname in sorted(fam_dict.keys()):
            vm = FamilyItemViewModel(fname, fam_dict[fname])
            if fname in saved_checked:
                vm.IsChecked = bool(saved_checked[fname])
            fam_view_models.append(vm)

        self.family_items = fam_view_models
        self.lstFamilies.ItemsSource = self.family_items
        self.lblSubTitle.Text = "Assembly: {} | View: {}".format(assembly_name, active_view.Name)
        self.lblSubTitle.Foreground = System.Windows.Media.Brushes.Green
        
        # Save elements for RUN
        global ext_handler
        ext_handler.all_elements = all_elements

        # Extract 2D Wall profile & Openings for Simulation Canvas
        wall_outer, wall_openings = extract_wall_2d_loops(walls[0], active_view)
        if not wall_outer:
            bb = walls[0].get_BoundingBox(active_view)
            if bb:
                min_u = bb.Min.DotProduct(active_view.RightDirection)
                max_u = bb.Max.DotProduct(active_view.RightDirection)
                min_v = bb.Min.DotProduct(active_view.UpDirection)
                max_v = bb.Max.DotProduct(active_view.UpDirection)
                wall_outer = [(min_u, min_v), (max_u, min_v), (max_u, max_v), (min_u, max_v)]

        self.preview_wall_outer = wall_outer or []
        self.preview_wall_openings = wall_openings or []

        # Color mapping for families
        self.preview_colors = {}
        for idx, fname in enumerate(sorted(fam_dict.keys())):
            c_hex = PALETTE_HEX[idx % len(PALETTE_HEX)]
            self.preview_colors[fname] = c_hex

        # Element center coordinates and exact plate / tube boundaries
        wall_v_min = min(pt[1] for pt in self.preview_wall_outer) if self.preview_wall_outer else 0.0
        wall_v_max = max(pt[1] for pt in self.preview_wall_outer) if self.preview_wall_outer else 10.0
        view_right = active_view.RightDirection
        view_up = active_view.UpDirection
        elem_pts = []
        for e_inst in all_elements:
            if isinstance(e_inst, FamilyInstance):
                sym = e_inst.Symbol
                fname = sym.FamilyName if sym else "Unknown"
                fname_lower = fname.lower()

                # Extract exact boundaries for Plate families
                p_info = None
                if "cast in plate" in fname_lower or "plate" in fname_lower:
                    try:
                        p_info = get_plate_boundary_refs(e_inst, active_view)
                    except Exception:
                        p_info = None

                if p_info:
                    elem_pts.append({
                        'fname': fname,
                        'u': p_info['u_mid'],
                        'v': p_info['v_mid'],
                        'u_min': p_info['u_min'],
                        'u_max': p_info['u_max'],
                        'v_min': p_info['v_min'],
                        'v_max': p_info['v_max'],
                        'w_ft': p_info['w_ft'],
                        'h_ft': p_info['h_ft']
                    })
                elif "void tube" in fname_lower or "grout tube" in fname_lower:
                    is_void = "void tube" in fname_lower
                    loc_pt = None
                    if hasattr(e_inst, 'Location') and e_inst.Location and hasattr(e_inst.Location, 'Point'):
                        loc_pt = e_inst.Location.Point
                    
                    w_ft = 65.0 * MM_TO_FEET
                    u_mid = loc_pt.DotProduct(view_right) if loc_pt else None

                    if is_void:
                        t_info = get_void_tube_info(e_inst, active_view, wall_v_min, wall_v_max)
                        h_ft = t_info['h_ft']
                        v_center = wall_v_max - h_ft * 0.5
                    else:
                        t_info = get_grout_tube_info(e_inst, active_view, wall_v_min, wall_v_max)
                        h_ft = t_info['h_ft']
                        v_center = wall_v_min + h_ft * 0.5

                    if u_mid is not None:
                        elem_pts.append({
                            'fname': fname,
                            'u': u_mid,
                            'v': v_center,
                            'is_tube': True,
                            'tube_type': 'void' if is_void else 'grout',
                            'w_ft': w_ft,
                            'h_ft': h_ft
                        })
                else:
                    pt = None
                    if hasattr(e_inst, 'Location') and e_inst.Location:
                        if hasattr(e_inst.Location, 'Point') and e_inst.Location.Point:
                            pt = e_inst.Location.Point
                        elif hasattr(e_inst.Location, 'Curve') and e_inst.Location.Curve:
                            c = e_inst.Location.Curve
                            pt = (c.GetEndPoint(0) + c.GetEndPoint(1)) * 0.5
                    if not pt:
                        bbox = e_inst.get_BoundingBox(None) # None = Model WCS
                        if bbox:
                            pt = (bbox.Min + bbox.Max) * 0.5
                    if pt:
                        u = pt.DotProduct(view_right)
                        v = pt.DotProduct(view_up)
                        elem_pts.append({'fname': fname, 'u': u, 'v': v})
        self.preview_elements = elem_pts

        self.update_legend()
        self.redraw_preview()

    def update_legend(self):
        if not hasattr(self, 'pnlLegend') or not self.pnlLegend:
            return
        self.pnlLegend.Children.Clear()
        for fname, color_hex in sorted(self.preview_colors.items()):
            border = WpfControls.Border()
            border.Background = hex_to_brush("#F8FAFC")
            border.BorderBrush = hex_to_brush("#CBD5E1")
            border.BorderThickness = Thickness(1)
            border.CornerRadius = CornerRadius(3)
            border.Padding = Thickness(5, 2, 6, 2)
            border.Margin = Thickness(0, 0, 8, 4)

            sp = WpfControls.StackPanel()
            sp.Orientation = WpfControls.Orientation.Horizontal

            fname_l = fname.lower()
            is_tube = ("void tube" in fname_l) or ("grout tube" in fname_l)
            if is_tube:
                tube_icon = WpfShapes.Rectangle()
                tube_icon.Width = 6
                tube_icon.Height = 12
                tube_icon.Stroke = hex_to_brush(color_hex)
                tube_icon.StrokeThickness = 1.2
                dashes = WpfMedia.DoubleCollection()
                dashes.Add(2.5)
                dashes.Add(1.5)
                tube_icon.StrokeDashArray = dashes
                fill_b = hex_to_brush(color_hex)
                if hasattr(fill_b, 'Clone'):
                    cloned_b = fill_b.Clone()
                    cloned_b.Opacity = 0.25
                    tube_icon.Fill = cloned_b
                tube_icon.VerticalAlignment = System.Windows.VerticalAlignment.Center
                tube_icon.Margin = Thickness(0, 0, 5, 0)
                sp.Children.Add(tube_icon)
            else:
                dot = WpfShapes.Ellipse()
                dot.Width = 8
                dot.Height = 8
                dot.Fill = hex_to_brush(color_hex)
                dot.VerticalAlignment = System.Windows.VerticalAlignment.Center
                dot.Margin = Thickness(0, 0, 4, 0)
                sp.Children.Add(dot)

            lbl = WpfControls.TextBlock()
            lbl.Text = fname
            lbl.FontSize = 10
            lbl.Foreground = hex_to_brush("#334155")
            lbl.VerticalAlignment = System.Windows.VerticalAlignment.Center
            sp.Children.Add(lbl)

            border.Child = sp
            self.pnlLegend.Children.Add(border)

    def redraw_preview(self):
        if not hasattr(self, 'canvasPreview') or not self.canvasPreview:
            return
        if not hasattr(self, 'preview_wall_outer') or not self.preview_wall_outer:
            self.canvasPreview.Children.Clear()
            tb = WpfControls.TextBlock()
            tb.Text = "Click 'Scan View' to load 2D assembly geometry."
            tb.Foreground = hex_to_brush("#64748B")
            tb.FontSize = 12
            tb.Margin = Thickness(20)
            self.canvasPreview.Children.Add(tb)
            return

        cw = self.canvasPreview.ActualWidth
        ch = self.canvasPreview.ActualHeight
        if cw < 60 or ch < 60:
            return

        self.canvasPreview.Children.Clear()

        # Parse offsets safely (in mm and ft)
        try:
            top_off_mm = float(self.txtTopOffset.Text)
        except Exception:
            top_off_mm = 300.0
        try:
            bot_off_mm = float(self.txtBottomOffset.Text)
        except Exception:
            bot_off_mm = 450.0
        try:
            left_off_mm = float(self.txtLeftOffset.Text)
        except Exception:
            left_off_mm = 600.0
        try:
            layer_sp_mm = float(self.txtLayerSpacing.Text)
        except Exception:
            layer_sp_mm = 250.0

        top_off_ft = top_off_mm * MM_TO_FEET
        bot_off_ft = bot_off_mm * MM_TO_FEET
        left_off_ft = left_off_mm * MM_TO_FEET
        layer_sp_ft = layer_sp_mm * MM_TO_FEET

        wall_u_min = min(pt[0] for pt in self.preview_wall_outer)
        wall_u_max = max(pt[0] for pt in self.preview_wall_outer)
        wall_v_min = min(pt[1] for pt in self.preview_wall_outer)
        wall_v_max = max(pt[1] for pt in self.preview_wall_outer)

        checked_names = set(item.FamilyName for item in self.family_items if item.IsChecked)

        # Classify elements into family groups
        fam_groups = {}
        for elem in self.preview_elements:
            fname = elem['fname']
            if fname in checked_names:
                if fname not in fam_groups:
                    fam_groups[fname] = []
                fam_groups[fname].append(elem)

        # Plan Dimension Chains matching strictly what Revit do_run configures
        top_chains = []
        bot_chains = []
        tube_left_chains = []
        plate_left_chains = []
        plate_right_chains = []
        ferrule_left_chains = []
        lifter_left_chains = []
        lifter_right_chains = []
        internal_chains = []

        for fname in sorted(fam_groups.keys()):
            items = fam_groups[fname]
            fname_lower = fname.lower()
            c_hex = self.preview_colors.get(fname, "#38BDF8")

            # 1. Void Tubes: Top horizontal chain + Left vertical height chain (Layer 2)
            if "void tube" in fname_lower:
                u_pts = sorted(list(set([it['u'] for it in items])))
                all_u = [wall_u_min] + [u for u in u_pts if wall_u_min + 0.05 < u < wall_u_max - 0.05] + [wall_u_max]
                top_chains.append({'name': fname, 'coords': all_u, 'color': c_hex})
                if items:
                    h_val = max([it.get('h_ft', 1150.0 * MM_TO_FEET) for it in items])
                    tube_left_chains.append({'name': "Void Tube Height", 'coords': [wall_v_max, wall_v_max - h_val], 'color': c_hex, 'layer_idx': 1})

            # 2. Grout Tubes: Bottom horizontal chain + Left vertical height chain (Layer 2)
            elif "grout tube" in fname_lower:
                u_pts = sorted(list(set([it['u'] for it in items])))
                all_u = [wall_u_min] + [u for u in u_pts if wall_u_min + 0.05 < u < wall_u_max - 0.05] + [wall_u_max]
                bot_chains.append({'name': fname, 'coords': all_u, 'color': c_hex})
                if items:
                    h_val = max([it.get('h_ft', 1250.0 * MM_TO_FEET) for it in items])
                    tube_left_chains.append({'name': "Grout Tube Height", 'coords': [wall_v_min, wall_v_min + h_val], 'color': c_hex, 'layer_idx': 1})

            # 3. Lifters: Top lifters horizontal at top; Side lifters vertical at left (Layer 3) & right (Layer 2)
            elif "lifter" in fname_lower:
                top_l = [it for it in items if (wall_v_max - it['v']) < 550.0 * MM_TO_FEET]
                side_l = [it for it in items if (wall_v_max - it['v']) >= 550.0 * MM_TO_FEET]
                if top_l:
                    u_pts = sorted(list(set([it['u'] for it in top_l])))
                    all_u = [wall_u_min] + [u for u in u_pts if wall_u_min + 0.05 < u < wall_u_max - 0.05] + [wall_u_max]
                    top_chains.append({'name': "Top Lifters", 'coords': all_u, 'color': c_hex})
                if side_l:
                    wall_mid_u = (wall_u_min + wall_u_max) * 0.5
                    side_l_left = [it for it in side_l if it['u'] < wall_mid_u]
                    side_l_right = [it for it in side_l if it['u'] >= wall_mid_u]

                    if side_l_left:
                        v_pts = sorted(list(set([it['v'] for it in side_l_left])))
                        v_filtered = [v for v in v_pts if wall_v_min + 0.05 < v < wall_v_max - 0.05]
                        all_v = sorted([wall_v_min] + v_filtered + [wall_v_max])
                        lifter_left_chains.append({'name': "Side Lifters Left", 'coords': all_v, 'color': c_hex, 'layer_idx': 2})

                    if side_l_right:
                        v_pts = sorted(list(set([it['v'] for it in side_l_right])))
                        v_filtered = [v for v in v_pts if wall_v_min + 0.05 < v < wall_v_max - 0.05]
                        all_v = sorted([wall_v_min] + v_filtered + [wall_v_max])
                        lifter_right_chains.append({'name': "Side Lifters Right", 'coords': all_v, 'color': c_hex, 'layer_idx': 1})

            # 4. Bracing Ferrule: Internal horizontal chain + Height from bottom (Layer 4)
            elif "ferrule" in fname_lower and "bracing" in fname_lower:
                u_pts = sorted(list(set([it['u'] for it in items])))
                v_pts = sorted(list(set([it['v'] for it in items])))
                all_u = [wall_u_min] + [u for u in u_pts if wall_u_min + 0.05 < u < wall_u_max - 0.05] + [wall_u_max]
                if v_pts:
                    avg_v = sum(v_pts) / float(len(v_pts))
                    internal_chains.append({'name': fname, 'coords': all_u, 'v_pos': avg_v - (350.0 * MM_TO_FEET), 'color': c_hex})
                    ferrule_left_chains.append({'name': "Bracing Ferrule Height", 'coords': [wall_v_min, avg_v], 'color': c_hex, 'layer_idx': 3})

            # 5. Standard Ferrule (e.g. M20): ONLY Internal horizontal chain (no left vertical chain)
            elif "ferrule" in fname_lower:
                u_pts = sorted(list(set([it['u'] for it in items])))
                v_pts = sorted(list(set([it['v'] for it in items])))
                all_u = [wall_u_min] + [u for u in u_pts if wall_u_min + 0.05 < u < wall_u_max - 0.05] + [wall_u_max]
                if v_pts:
                    avg_v = sum(v_pts) / float(len(v_pts))
                    internal_chains.append({'name': fname, 'coords': all_u, 'v_pos': avg_v, 'color': c_hex})

            # 6. Cast In Plate: Continuous vertical chains (Layer 1 Left & Right) + Top plate horizontal dims
            elif "cast in plate" in fname_lower or "plate" in fname_lower:
                plates_data = list(items)
                if plates_data:
                    wall_mid_u = (wall_u_min + wall_u_max) * 0.5
                    left_plates = [it for it in plates_data if it['u'] < wall_mid_u]
                    right_plates = [it for it in plates_data if it['u'] >= wall_mid_u]

                    # Left Plates
                    if left_plates:
                        left_plates.sort(key=lambda x: x['v'], reverse=True)
                        v_coords_l = [wall_v_max]
                        for it in left_plates:
                            v_top = it.get('v_max')
                            v_bot = it.get('v_min')
                            if v_top is None or v_bot is None:
                                h_val = it.get('h_ft', 200.0 * MM_TO_FEET)
                                v_top = it['v'] + h_val * 0.5
                                v_bot = it['v'] - h_val * 0.5
                            v_coords_l.append(v_top)
                            v_coords_l.append(v_bot)
                        v_coords_l.append(wall_v_min)
                        plate_left_chains.append({'name': fname + " Left Vertical", 'coords': v_coords_l, 'color': c_hex, 'layer_idx': 0})

                        # Top-left plate horizontal dimension (Cụm trên)
                        top_l = left_plates[0]
                        plate_left = top_l.get('u_min')
                        plate_right = top_l.get('u_max')
                        if plate_left is None or plate_right is None:
                            w_val = top_l.get('w_ft', 200.0 * MM_TO_FEET)
                            plate_left = top_l['u'] - w_val * 0.5
                            plate_right = top_l['u'] + w_val * 0.5
                        h_coords_l = [wall_u_min, plate_left, plate_right]
                        internal_chains.append({'name': fname + " Left Horizontal", 'coords': h_coords_l, 'v_pos': top_l['v'], 'color': c_hex, 'is_plate_h': True})

                    # Right Plates
                    if right_plates:
                        right_plates.sort(key=lambda x: x['v'], reverse=True)
                        v_coords_r = [wall_v_max]
                        for it in right_plates:
                            v_top = it.get('v_max')
                            v_bot = it.get('v_min')
                            if v_top is None or v_bot is None:
                                h_val = it.get('h_ft', 200.0 * MM_TO_FEET)
                                v_top = it['v'] + h_val * 0.5
                                v_bot = it['v'] - h_val * 0.5
                            v_coords_r.append(v_top)
                            v_coords_r.append(v_bot)
                        v_coords_r.append(wall_v_min)
                        plate_right_chains.append({'name': fname + " Right Vertical", 'coords': v_coords_r, 'color': c_hex, 'layer_idx': 0})

                        # Top-right plate horizontal dimension (Cụm trên)
                        top_r = right_plates[0]
                        plate_left = top_r.get('u_min')
                        plate_right = top_r.get('u_max')
                        if plate_left is None or plate_right is None:
                            w_val = top_r.get('w_ft', 200.0 * MM_TO_FEET)
                            plate_left = top_r['u'] - w_val * 0.5
                            plate_right = top_r['u'] + w_val * 0.5
                        h_coords_r = [plate_left, plate_right, wall_u_max]
                        internal_chains.append({'name': fname + " Right Horizontal", 'coords': h_coords_r, 'v_pos': top_r['v'], 'color': c_hex, 'is_plate_h': True})

        # Assemble left_chains in standard layer order:
        # Layer 1: Cast In Plate (idx 0)
        # Layer 2: Tube Heights (Void Tube & Grout Tube) (idx 1)
        # Layer 3: Side Lifters Left (idx 2)
        # Layer 4: Bracing Ferrule Height (idx 3)
        left_chains = []
        if plate_left_chains:
            left_chains.extend(plate_left_chains)
        if tube_left_chains:
            left_chains.extend(tube_left_chains)
        if lifter_left_chains:
            left_chains.extend(lifter_left_chains)
        if ferrule_left_chains:
            left_chains.extend(ferrule_left_chains)

        # Assemble right_chains in standard layer order:
        # Layer 1: Cast In Plate Right (idx 0)
        # Layer 2: Side Lifters Right (idx 1)
        right_chains = []
        if plate_right_chains:
            right_chains.extend(plate_right_chains)
        if lifter_right_chains:
            right_chains.extend(lifter_right_chains)

        has_overall = bool(self.chkOverallDims.IsChecked)

        num_top_layers = len(top_chains) + (1 if has_overall else 0)
        num_bot_layers = len(bot_chains)
        num_left_layers = 6 if has_overall or (self.chkSpotElevTop.IsChecked or self.chkSpotElevBottom.IsChecked) else 4
        num_right_layers = max([c.get('layer_idx', 0) + 1 for c in right_chains]) if right_chains else 0

        eff_layer_sp_ft = max(layer_sp_ft, 380.0 * MM_TO_FEET)
        min_u = wall_u_min - left_off_ft - (eff_layer_sp_ft * (num_left_layers + 1))
        max_u = wall_u_max + (left_off_ft + layer_sp_ft * max(1, num_right_layers) if num_right_layers > 0 else layer_sp_ft * 1.5)
        min_v = wall_v_min - bot_off_ft - (layer_sp_ft * max(1, num_bot_layers))
        max_v = wall_v_max + top_off_ft + (layer_sp_ft * max(1, num_top_layers))

        range_u = max(0.1, max_u - min_u)
        range_v = max(0.1, max_v - min_v)

        pad = 32.0
        scale_x = (cw - 2 * pad) / range_u
        scale_y = (ch - 2 * pad) / range_v
        scale = min(scale_x, scale_y)

        draw_w = range_u * scale
        draw_h = range_v * scale
        offset_x = (cw - draw_w) * 0.5
        offset_y = (ch - draw_h) * 0.5

        def to_c(u, v):
            cx = offset_x + (u - min_u) * scale
            cy = ch - (offset_y + (v - min_v) * scale)
            return (cx, cy)

        # 1. Draw Wall Outer Polygon
        wall_poly = WpfShapes.Polygon()
        pts_col = WpfMedia.PointCollection()
        for u, v in self.preview_wall_outer:
            cx, cy = to_c(u, v)
            pts_col.Add(Point(cx, cy))
        wall_poly.Points = pts_col
        wall_poly.Fill = hex_to_brush("#1E293B")
        wall_poly.Stroke = hex_to_brush("#64748B")
        wall_poly.StrokeThickness = 2.0
        self.canvasPreview.Children.Add(wall_poly)

        # 2. Draw Wall Openings (Inner loops)
        for hole in self.preview_wall_openings:
            hole_poly = WpfShapes.Polygon()
            h_pts_col = WpfMedia.PointCollection()
            for u, v in hole:
                cx, cy = to_c(u, v)
                h_pts_col.Add(Point(cx, cy))
            hole_poly.Points = h_pts_col
            hole_poly.Fill = hex_to_brush("#0F172A")
            hole_poly.Stroke = hex_to_brush("#94A3B8")
            hole_poly.StrokeThickness = 1.5
            dashes = WpfMedia.DoubleCollection()
            dashes.Add(4.0)
            dashes.Add(2.0)
            hole_poly.StrokeDashArray = dashes
            self.canvasPreview.Children.Add(hole_poly)

        # 3. Draw Active Elements (Dashed Tube Slots for Tubes, Dots for other families)
        for fname, items in fam_groups.items():
            c_hex = self.preview_colors.get(fname, "#38BDF8")
            for elem in items:
                if elem.get('is_tube'):
                    tube_type = elem.get('tube_type', 'void')
                    h_ft = elem.get('h_ft', 1150.0 * MM_TO_FEET if tube_type == 'void' else 450.0 * MM_TO_FEET)
                    w_ft = elem.get('w_ft', 65.0 * MM_TO_FEET)

                    if tube_type == 'void':
                        v_top = wall_v_max
                        v_bot = wall_v_max - h_ft
                    else:
                        v_bot = wall_v_min
                        v_top = wall_v_min + h_ft

                    cx_center, cy_top = to_c(elem['u'], v_top)
                    _, cy_bot = to_c(elem['u'], v_bot)

                    slot_h = max(10.0, abs(cy_bot - cy_top))
                    slot_w = max(7.0, w_ft * scale)

                    rect = WpfShapes.Rectangle()
                    rect.Width = slot_w
                    rect.Height = slot_h
                    rect.Stroke = hex_to_brush(c_hex)
                    rect.StrokeThickness = 1.5

                    dashes = WpfMedia.DoubleCollection()
                    dashes.Add(4.0)
                    dashes.Add(2.5)
                    rect.StrokeDashArray = dashes

                    fill_b = hex_to_brush(c_hex)
                    if hasattr(fill_b, 'Clone'):
                        cloned = fill_b.Clone()
                        cloned.Opacity = 0.2
                        rect.Fill = cloned
                    else:
                        rect.Fill = hex_to_brush("#1E293B")

                    top_y = min(cy_top, cy_bot)
                    rect.Margin = Thickness(cx_center - slot_w * 0.5, top_y, 0, 0)
                    self.canvasPreview.Children.Add(rect)
                else:
                    cx, cy = to_c(elem['u'], elem['v'])
                    dot = WpfShapes.Ellipse()
                    dot.Width = 8
                    dot.Height = 8
                    dot.Fill = hex_to_brush(c_hex)
                    dot.Stroke = WpfMedia.Brushes.White
                    dot.StrokeThickness = 1.0
                    dot.Margin = Thickness(cx - 4.0, cy - 4.0, 0, 0)
                    self.canvasPreview.Children.Add(dot)

        # Helper Drawing Functions
        def draw_dim_line(x1, y1, x2, y2, c_hex):
            line = WpfShapes.Line()
            line.X1 = x1
            line.Y1 = y1
            line.X2 = x2
            line.Y2 = y2
            line.Stroke = hex_to_brush(c_hex)
            line.StrokeThickness = 1.5
            self.canvasPreview.Children.Add(line)

        def draw_tick_h(x, y, c_hex):
            tick = WpfShapes.Line()
            tick.X1 = x - 3.5
            tick.Y1 = y + 3.5
            tick.X2 = x + 3.5
            tick.Y2 = y - 3.5
            tick.Stroke = hex_to_brush(c_hex)
            tick.StrokeThickness = 1.5
            self.canvasPreview.Children.Add(tick)

        def draw_tick_v(x, y, c_hex):
            tick = WpfShapes.Line()
            tick.X1 = x - 3.5
            tick.Y1 = y + 3.5
            tick.X2 = x + 3.5
            tick.Y2 = y - 3.5
            tick.Stroke = hex_to_brush(c_hex)
            tick.StrokeThickness = 1.5
            self.canvasPreview.Children.Add(tick)

        def draw_ext_line(x1, y1, x2, y2):
            ext = WpfShapes.Line()
            ext.X1 = x1
            ext.Y1 = y1
            ext.X2 = x2
            ext.Y2 = y2
            ext.Stroke = hex_to_brush("#475569")
            ext.StrokeThickness = 1.0
            self.canvasPreview.Children.Add(ext)

        def draw_text(text, x, y, c_hex, font_size=9, is_bold=False):
            tb = WpfControls.TextBlock()
            tb.Text = text
            tb.FontSize = font_size
            if is_bold:
                tb.FontWeight = System.Windows.FontWeights.Bold
            tb.Foreground = hex_to_brush(c_hex)
            tb.Margin = Thickness(x, y, 0, 0)
            self.canvasPreview.Children.Add(tb)

        # 4. RENDER TOP DIMENSION CHAINS (Outside Wall)
        cur_top_v = wall_v_max + top_off_ft
        for chain in top_chains:
            coords = chain['coords']
            c_hex = chain['color']
            _, cy_line = to_c(0, cur_top_v)
            cx_start, _ = to_c(coords[0], 0)
            cx_end, _ = to_c(coords[-1], 0)

            draw_dim_line(cx_start - 6, cy_line, cx_end + 6, cy_line, c_hex)

            for i in range(len(coords) - 1):
                u_a = coords[i]
                u_b = coords[i + 1]
                cx_a, _ = to_c(u_a, 0)
                cx_b, _ = to_c(u_b, 0)

                draw_tick_h(cx_a, cy_line, c_hex)
                _, cy_wall_top = to_c(0, wall_v_max)
                draw_ext_line(cx_a, cy_line, cx_a, cy_wall_top)

                seg_len = round((u_b - u_a) * FEET_TO_MM)
                seg_w = abs(cx_b - cx_a)
                if seg_w > 12:
                    txt = "{:.0f}".format(seg_len)
                    x_mid = (cx_a + cx_b) * 0.5 - (len(txt) * 2.8)
                    y_txt = cy_line - 13 if (i % 2 == 0) else cy_line + 3
                    draw_text(txt, x_mid, y_txt, c_hex)

            draw_tick_h(cx_end, cy_line, c_hex)
            _, cy_wall_top = to_c(0, wall_v_max)
            draw_ext_line(cx_end, cy_line, cx_end, cy_wall_top)

            cur_top_v += layer_sp_ft

        # Overall Width (Top Outer Layer)
        if has_overall:
            _, cy_ow = to_c(0, cur_top_v)
            cx_start, _ = to_c(wall_u_min, 0)
            cx_end, _ = to_c(wall_u_max, 0)
            draw_dim_line(cx_start - 8, cy_ow, cx_end + 8, cy_ow, "#F59E0B")
            draw_tick_h(cx_start, cy_ow, "#F59E0B")
            draw_tick_h(cx_end, cy_ow, "#F59E0B")
            _, cy_wall_top = to_c(0, wall_v_max)
            draw_ext_line(cx_start, cy_ow, cx_start, cy_wall_top)
            draw_ext_line(cx_end, cy_ow, cx_end, cy_wall_top)

            ow_mm = round((wall_u_max - wall_u_min) * FEET_TO_MM)
            txt_ow = "Overall W: {:.0f}".format(ow_mm)
            draw_text(txt_ow, (cx_start + cx_end) * 0.5 - (len(txt_ow) * 3.2), cy_ow - 15, "#F59E0B", font_size=10, is_bold=True)

        # 5. RENDER INTERNAL CHAINS (e.g. Ferrules inside wall, Cast In Plate Horizontal)
        for chain in internal_chains:
            coords = chain['coords']
            c_hex = chain['color']
            v_pos = chain['v_pos']
            is_plate_h = chain.get('is_plate_h', False)
            _, cy_line = to_c(0, v_pos)
            cx_start, _ = to_c(coords[0], 0)
            cx_end, _ = to_c(coords[-1], 0)

            draw_dim_line(cx_start, cy_line, cx_end, cy_line, c_hex)

            for i in range(len(coords) - 1):
                u_a = coords[i]
                u_b = coords[i + 1]
                cx_a, _ = to_c(u_a, 0)
                cx_b, _ = to_c(u_b, 0)

                draw_tick_h(cx_a, cy_line, c_hex)
                seg_len = round(abs(u_b - u_a) * FEET_TO_MM)
                if seg_len < 1:
                    continue
                seg_w = abs(cx_b - cx_a)
                txt = "{:.0f}".format(seg_len)

                if seg_w >= 12:
                    x_mid = (cx_a + cx_b) * 0.5 - (len(txt) * 2.8)
                    y_txt = cy_line - 12 if (i % 2 == 0) else cy_line + 2
                    draw_text(txt, x_mid, y_txt, c_hex, font_size=8.5)
                else:
                    # Narrow segment (< 12px, e.g. 15mm gap between plate edge and wall edge)
                    if is_plate_h and i == len(coords) - 2 and abs(coords[-1] - wall_u_max) < 0.05:
                        # Plate on right: shift text outside wall right edge
                        x_txt = cx_end + 6
                        y_txt = cy_line - 5
                        draw_dim_line((cx_a + cx_b) * 0.5, cy_line, cx_end + 4, cy_line, c_hex)
                        draw_text(txt, x_txt, y_txt, c_hex, font_size=8.0, is_bold=True)
                    elif is_plate_h and i == 0 and abs(coords[0] - wall_u_min) < 0.05:
                        # Plate on left: shift text outside wall left edge
                        x_txt = cx_start - (len(txt) * 5.6 + 6)
                        y_txt = cy_line - 5
                        draw_dim_line(cx_start - 4, cy_line, (cx_a + cx_b) * 0.5, cy_line, c_hex)
                        draw_text(txt, x_txt, y_txt, c_hex, font_size=8.0, is_bold=True)
                    else:
                        y_txt = cy_line - 18 if (i % 2 == 0) else cy_line + 8
                        x_mid = (cx_a + cx_b) * 0.5 - (len(txt) * 2.8)
                        draw_text(txt, x_mid, y_txt, c_hex, font_size=8.0)

            draw_tick_h(cx_end, cy_line, c_hex)

        # 6. RENDER BOTTOM DIMENSION CHAINS
        cur_bot_v = wall_v_min - bot_off_ft
        for chain in bot_chains:
            coords = chain['coords']
            c_hex = chain['color']
            _, cy_line = to_c(0, cur_bot_v)
            cx_start, _ = to_c(coords[0], 0)
            cx_end, _ = to_c(coords[-1], 0)

            draw_dim_line(cx_start - 6, cy_line, cx_end + 6, cy_line, c_hex)

            for i in range(len(coords) - 1):
                u_a = coords[i]
                u_b = coords[i + 1]
                cx_a, _ = to_c(u_a, 0)
                cx_b, _ = to_c(u_b, 0)

                draw_tick_h(cx_a, cy_line, c_hex)
                _, cy_wall_bot = to_c(0, wall_v_min)
                draw_ext_line(cx_a, cy_line, cx_a, cy_wall_bot)

                seg_len = round((u_b - u_a) * FEET_TO_MM)
                seg_w = abs(cx_b - cx_a)
                if seg_w > 12:
                    txt = "{:.0f}".format(seg_len)
                    x_mid = (cx_a + cx_b) * 0.5 - (len(txt) * 2.8)
                    y_txt = cy_line + 4 if (i % 2 == 0) else cy_line - 13
                    draw_text(txt, x_mid, y_txt, c_hex)

            draw_tick_h(cx_end, cy_line, c_hex)
            _, cy_wall_bot = to_c(0, wall_v_min)
            draw_ext_line(cx_end, cy_line, cx_end, cy_wall_bot)

            cur_bot_v -= layer_sp_ft

        # 8. RENDER RIGHT DIMENSION CHAINS (Layer 1: Plate, Layer 2: Side Lifters)
        for chain in right_chains:
            coords = chain['coords']
            c_hex = chain['color']
            l_idx = chain.get('layer_idx', 0)
            u_pos_r = wall_u_max + left_off_ft + (l_idx * layer_sp_ft)
            cx_line, _ = to_c(u_pos_r, 0)
            
            v_top_bound = max(coords)
            v_bot_bound = min(coords)
            _, cy_top = to_c(0, v_top_bound)
            _, cy_bot = to_c(0, v_bot_bound)

            # Overshoot dim line by 8px at each end
            draw_dim_line(cx_line, cy_top - 8, cx_line, cy_bot + 8, c_hex)

            for i in range(len(coords) - 1):
                v_a = coords[i]
                v_b = coords[i + 1]
                _, cy_a = to_c(0, v_a)
                _, cy_b = to_c(0, v_b)

                draw_tick_v(cx_line, cy_a, c_hex)
                cx_wall_r, _ = to_c(wall_u_max, 0)
                draw_ext_line(cx_wall_r, cy_a, cx_line + 4, cy_a)

                seg_len = round(abs(v_b - v_a) * FEET_TO_MM)
                if seg_len < 1:
                    continue
                seg_h = abs(cy_b - cy_a)
                txt = "{:.0f}".format(seg_len)
                y_mid = (cy_a + cy_b) * 0.5 - 5

                if seg_h >= 12:
                    # Normal segment: place outside to the right
                    x_txt = cx_line + 6
                    draw_text(txt, x_txt, y_mid, c_hex, font_size=8.5)
                else:
                    # Narrow segment (e.g. 50mm): smart stagger to the right with leader line
                    x_txt = cx_line + 20
                    draw_dim_line(cx_line + 2, y_mid + 5, cx_line + 18, y_mid + 5, c_hex)
                    draw_text(txt, x_txt, y_mid, c_hex, font_size=8.0, is_bold=True)

            _, cy_end = to_c(0, coords[-1])
            draw_tick_v(cx_line, cy_end, c_hex)
            cx_wall_r, _ = to_c(wall_u_max, 0)
            draw_ext_line(cx_wall_r, cy_end, cx_line + 4, cy_end)

        # 7. RENDER LEFT DIMENSION CHAINS (Layer 1: Plate, Layer 2: Tubes, Layer 3: Lifter, Layer 4: Ferrule)
        for chain in left_chains:
            coords = chain['coords']
            c_hex = chain['color']
            l_idx = chain.get('layer_idx', 0)
            u_pos_l = wall_u_min - left_off_ft - (l_idx * eff_layer_sp_ft)
            cx_line, _ = to_c(u_pos_l, 0)
            
            v_top_bound = max(coords)
            v_bot_bound = min(coords)
            _, cy_top = to_c(0, v_top_bound)
            _, cy_bot = to_c(0, v_bot_bound)

            draw_dim_line(cx_line, cy_top - 8, cx_line, cy_bot + 8, c_hex)

            for i in range(len(coords) - 1):
                v_a = coords[i]
                v_b = coords[i + 1]
                _, cy_a = to_c(0, v_a)
                _, cy_b = to_c(0, v_b)

                draw_tick_v(cx_line, cy_a, c_hex)
                cx_wall_l, _ = to_c(wall_u_min, 0)
                draw_ext_line(cx_line - 4, cy_a, cx_wall_l, cy_a)

                seg_len = round(abs(v_b - v_a) * FEET_TO_MM)
                if seg_len < 1:
                    continue
                seg_h = abs(cy_b - cy_a)
                txt = "{:.0f}".format(seg_len)
                y_mid = (cy_a + cy_b) * 0.5 - 5

                if seg_h >= 12:
                    # Normal segment: place outside to the left
                    x_txt = cx_line - (len(txt) * 5.8 + 6)
                    draw_text(txt, x_txt, y_mid, c_hex, font_size=8.5)
                else:
                    # Narrow segment (e.g. 50mm): smart stagger to the left with leader line
                    x_txt = cx_line - (len(txt) * 5.8 + 20)
                    draw_dim_line(cx_line - 18, y_mid + 5, cx_line - 2, y_mid + 5, c_hex)
                    draw_text(txt, x_txt, y_mid, c_hex, font_size=8.0, is_bold=True)

            _, cy_end = to_c(0, coords[-1])
            draw_tick_v(cx_line, cy_end, c_hex)
            cx_wall_l, _ = to_c(wall_u_min, 0)
            draw_ext_line(cx_line - 4, cy_end, cx_wall_l, cy_end)

        # Overall Height (Left Layer 5)
        if has_overall:
            u_pos_oh = wall_u_min - left_off_ft - (4 * eff_layer_sp_ft)
            cx_oh, _ = to_c(u_pos_oh, 0)
            _, cy_start = to_c(0, wall_v_min)
            _, cy_end = to_c(0, wall_v_max)

            draw_dim_line(cx_oh, cy_start + 8, cx_oh, cy_end - 8, "#F59E0B")
            draw_tick_v(cx_oh, cy_start, "#F59E0B")
            draw_tick_v(cx_oh, cy_end, "#F59E0B")
            cx_wall_l, _ = to_c(wall_u_min, 0)
            draw_ext_line(cx_oh, cy_start, cx_wall_l, cy_start)
            draw_ext_line(cx_oh, cy_end, cx_wall_l, cy_end)

            oh_mm = round((wall_v_max - wall_v_min) * FEET_TO_MM)
            txt_oh = "H: {:.0f}".format(oh_mm)
            draw_text(txt_oh, cx_oh - (len(txt_oh) * 5.8 + 6), (cy_start + cy_end) * 0.5 - 20, "#F59E0B", font_size=10, is_bold=True)

        # 8. Spot Elevations (Outside Left Layer 6)
        u_pos_spot = wall_u_min - left_off_ft - (5.5 * eff_layer_sp_ft)
        if self.chkSpotElevTop.IsChecked:
            cx_lead, _ = to_c(u_pos_spot, 0)
            cx_corner, cy_corner = to_c(wall_u_min, wall_v_max)
            draw_ext_line(cx_lead, cy_corner, cx_corner, cy_corner)
            draw_text("▲ Top EL", cx_lead - 48, cy_corner - 6, "#10B981", font_size=9, is_bold=True)

        if self.chkSpotElevBottom.IsChecked:
            cx_lead, _ = to_c(u_pos_spot, 0)
            cx_corner, cy_corner = to_c(wall_u_min, wall_v_min)
            draw_ext_line(cx_lead, cy_corner, cx_corner, cy_corner)
            draw_text("▼ Bot EL", cx_lead - 48, cy_corner - 6, "#10B981", font_size=9, is_bold=True)

        # 9. Diagonal Dimension (Bottom-Left to Top-Right)
        if hasattr(self, 'chkDiagonalDim') and self.chkDiagonalDim.IsChecked:
            cx_bl, cy_bl = to_c(wall_u_min, wall_v_min)
            cx_tr, cy_tr = to_c(wall_u_max, wall_v_max)

            diag_line = WpfShapes.Line()
            diag_line.X1 = cx_bl
            diag_line.Y1 = cy_bl
            diag_line.X2 = cx_tr
            diag_line.Y2 = cy_tr
            diag_line.Stroke = hex_to_brush("#EC4899")
            diag_line.StrokeThickness = 1.2
            dash_col = WpfMedia.DoubleCollection()
            dash_col.Add(4.0)
            dash_col.Add(2.0)
            diag_line.StrokeDashArray = dash_col
            self.canvasPreview.Children.Add(diag_line)

            draw_tick_h(cx_bl, cy_bl, "#EC4899")
            draw_tick_h(cx_tr, cy_tr, "#EC4899")

            w_ft = wall_u_max - wall_u_min
            h_ft = wall_v_max - wall_v_min
            diag_mm = round((w_ft * w_ft + h_ft * h_ft) ** 0.5 * FEET_TO_MM)
            txt_diag = "Diag: {:.0f}".format(diag_mm)

            cx_mid = (cx_bl + cx_tr) * 0.5
            cy_mid = (cy_bl + cy_tr) * 0.5
            draw_text(txt_diag, cx_mid - 25, cy_mid - 12, "#EC4899", font_size=9.0, is_bold=True)

    def _on_run(self, sender, e):
        sel_name = self.cboDimType.SelectedItem
        for name, dt in self.dim_types:
            if name == sel_name:
                self.selected_dim_type = dt
                break
                
        self.selected_spot_type_top = None
        sel_spot_top = self.cboSpotTypeTop.SelectedItem
        for name, st in self.spot_types:
            if name == sel_spot_top:
                self.selected_spot_type_top = st
                break

        self.selected_spot_type_bottom = None
        sel_spot_bottom = self.cboSpotTypeBottom.SelectedItem
        for name, st in self.spot_types:
            if name == sel_spot_bottom:
                self.selected_spot_type_bottom = st
                break

        try:
            self.top_offset = float(self.txtTopOffset.Text)
        except ValueError:
            self.top_offset = 450.0
            
        try:
            self.bottom_offset = float(self.txtBottomOffset.Text)
        except ValueError:
            self.bottom_offset = 450.0

        try:
            self.left_offset = float(self.txtLeftOffset.Text)
        except ValueError:
            self.left_offset = 600.0

        try:
            self.layer_spacing = float(self.txtLayerSpacing.Text)
        except ValueError:
            self.layer_spacing = 250.0

        self.include_overall = bool(self.chkOverallDims.IsChecked)
        self.spot_elev_top = bool(self.chkSpotElevTop.IsChecked)
        self.spot_elev_bottom = bool(self.chkSpotElevBottom.IsChecked)
        self.include_diagonal = bool(self.chkDiagonalDim.IsChecked) if hasattr(self, 'chkDiagonalDim') else False
        
        self.lblStatus.Text = "Running Auto Dim..."
        self.lblStatus.Foreground = System.Windows.Media.Brushes.Orange
        self._save_current_settings()
        global ext_handler, ext_event
        ext_handler.action = 'RUN'
        ext_event.Raise()



def get_wall_boundary_edges(wall, view):
    """Extract front-facing boundary vertical and horizontal edges of Wall."""
    view_dir = view.ViewDirection
    view_right = view.RightDirection
    view_up = view.UpDirection

    opt = Options()
    opt.View = view
    opt.ComputeReferences = True
    opt.IncludeNonVisibleObjects = False

    geom = wall.get_Geometry(opt)
    if not geom:
        return None

    front_vert_edges = []
    front_horiz_edges = []

    # Get wall center point
    w_bb = wall.get_BoundingBox(view)
    w_mid = (w_bb.Min + w_bb.Max) * 0.5 if w_bb else XYZ.Zero

    for obj in geom:
        if isinstance(obj, Solid) and obj.Faces.Size > 0:
            for e in obj.Edges:
                if not (hasattr(e, 'Reference') and e.Reference):
                    continue
                c = e.AsCurve()
                p0, p1 = c.GetEndPoint(0), c.GetEndPoint(1)
                vec = (p1 - p0).Normalize()
                mid_pt = (p0 + p1) * 0.5

                # Check if facing towards camera/front (positive along view_dir or closest to front)
                dot_front = (mid_pt - w_mid).DotProduct(view_dir)
                if dot_front < -0.01:
                    continue

                # Check vertical (along view_up)
                if abs(abs(vec.DotProduct(view_up)) - 1.0) < 0.02:
                    h_pos = mid_pt.DotProduct(view_right)
                    front_vert_edges.append((c, e.Reference, h_pos, mid_pt))

                # Check horizontal (along view_right)
                elif abs(abs(vec.DotProduct(view_right)) - 1.0) < 0.02:
                    v_pos = mid_pt.DotProduct(view_up)
                    front_horiz_edges.append((c, e.Reference, v_pos, mid_pt))

    if not front_vert_edges or not front_horiz_edges:
        return None

    front_vert_edges.sort(key=lambda item: item[2])
    front_horiz_edges.sort(key=lambda item: item[2])

    left_ref = front_vert_edges[0][1]
    right_ref = front_vert_edges[-1][1]
    min_h = front_vert_edges[0][2]
    max_h = front_vert_edges[-1][2]

    bottom_ref = front_horiz_edges[0][1]
    top_ref = front_horiz_edges[-1][1]
    min_v = front_horiz_edges[0][2]
    max_v = front_horiz_edges[-1][2]

    # Reference point on wall front plane
    front_pt = front_vert_edges[0][3]

    return {
        "left_ref": left_ref,
        "right_ref": right_ref,
        "min_h": min_h,
        "max_h": max_h,
        "bottom_ref": bottom_ref,
        "top_ref": top_ref,
        "min_v": min_v,
        "max_v": max_v,
        "front_pt": front_pt
    }


def get_side_lifter_reference(instance, view):
    """Extract a horizontal reference (for vertical dimensioning) from side lifter."""
    doc = instance.Document
    view_up = view.UpDirection
    view_right = view.RightDirection

    # 1. Try CenterElevation plane
    refs = instance.GetReferences(FamilyInstanceReferenceType.CenterElevation)
    if refs and len(refs) > 0:
        return refs[0]

    # 2. Extract from geometry: search for horizontal lines and horizontal planar faces
    opt = Options()
    opt.View = view
    opt.ComputeReferences = True
    opt.IncludeNonVisibleObjects = True

    geom = instance.get_Geometry(opt)
    if not geom:
        return None

    candidates = [] # (dist_from_center, ref)
    loc_pt = instance.Location.Point if hasattr(instance.Location, 'Point') else XYZ.Zero
    loc_v = loc_pt.DotProduct(view_up)

    for g in geom:
        if isinstance(g, GeometryInstance):
            for obj in g.GetInstanceGeometry():
                # Check horizontal line
                if isinstance(obj, Line) and hasattr(obj, 'Reference') and obj.Reference:
                    vec = obj.Direction
                    if abs(vec.DotProduct(view_up)) < 0.05:
                        p = obj.GetEndPoint(0)
                        v_pos = p.DotProduct(view_up)
                        candidates.append((abs(v_pos - loc_v), obj.Reference))
                # Check horizontal planar face
                elif isinstance(obj, Solid) and obj.Faces.Size > 0:
                    for face in obj.Faces:
                        if isinstance(face, PlanarFace) and hasattr(face, 'Reference') and face.Reference:
                            if abs(abs(face.FaceNormal.DotProduct(view_up)) - 1.0) < 0.05:
                                p = face.Origin
                                v_pos = p.DotProduct(view_up)
                                candidates.append((abs(v_pos - loc_v), face.Reference))

    if candidates:
        candidates.sort(key=lambda x: x[0])
        ref = candidates[0][1]
        rep = ref.ConvertToStableRepresentation(doc)
        if ":INSTANCE:" not in rep:
            inst_rep = "{}:0:INSTANCE:{}".format(instance.UniqueId, rep)
            try:
                return Reference.ParseFromStableRepresentation(doc, inst_rep)
            except Exception:
                return ref
        return ref

    # 3. Fallback: try other family references
    for ref_type in [FamilyInstanceReferenceType.CenterFrontBack,
                     FamilyInstanceReferenceType.CenterLeftRight]:
        refs = instance.GetReferences(ref_type)
        if refs and len(refs) > 0:
            return refs[0]

    return None


def get_horizontal_reference(instance, view, prefer_top=True):
    """Extract top or bottom horizontal reference from symbol geometry."""
    view_up = view.UpDirection
    opt = Options()
    opt.View = view
    opt.ComputeReferences = True
    opt.IncludeNonVisibleObjects = True

    geom = instance.get_Geometry(opt)
    if not geom: return None
    
    candidates = []
    for g in geom:
        if isinstance(g, GeometryInstance):
            for obj in g.GetInstanceGeometry():
                if isinstance(obj, Line) and hasattr(obj, 'Reference') and obj.Reference:
                    vec = obj.Direction
                    if abs(vec.DotProduct(view_up)) < 0.05:
                        p = obj.GetEndPoint(0)
                        v_pos = p.DotProduct(view_up)
                        candidates.append((v_pos, obj.Reference))
                elif isinstance(obj, Solid) and obj.Faces.Size > 0:
                    for face in obj.Faces:
                        if isinstance(face, PlanarFace) and hasattr(face, 'Reference') and face.Reference:
                            if abs(abs(face.FaceNormal.DotProduct(view_up)) - 1.0) < 0.05:
                                p = face.Origin
                                v_pos = p.DotProduct(view_up)
                                candidates.append((v_pos, face.Reference))

    if candidates:
        candidates.sort(key=lambda x: x[0])
        ref = candidates[-1][1] if prefer_top else candidates[0][1]
        rep = ref.ConvertToStableRepresentation(doc)
        if ":INSTANCE:" not in rep:
            inst_rep = "{}:0:INSTANCE:{}".format(instance.UniqueId, rep)
            try:
                return Reference.ParseFromStableRepresentation(doc, inst_rep)
            except Exception:
                return ref
        return ref
    return None


def get_symbol_name(sym):
    if not sym:
        return ""
    try:
        p = sym.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
        if p and p.HasValue:
            val = p.AsString()
            if val: return val
    except Exception:
        pass
    try:
        return getattr(sym, 'Name', '')
    except Exception:
        pass
    return ""


def get_grout_tube_info(instance, view, wall_v_min, wall_v_max):
    """
    Finds the exact top elevation (v_coord) and Revit Reference of the Grout Tube sleeve.
    Prevents picking the tall dowel rebar that extends much higher into the wall.
    """
    doc = instance.Document
    view_up = view.UpDirection
    sym = getattr(instance, 'Symbol', None)
    sname = get_symbol_name(sym)
    
    nominal_h_ft = None
    import re
    # Extract nominal height from type name (e.g. "HPCE - 200D - Ø70 - 1100 - NF" or "950")
    matches = re.findall(r'(?<!\d)(?:Ø70\s*-\s*)?([4-9]\d{2}|1[0-4]\d{2})(?!\d)', sname)
    if matches:
        try:
            val_mm = float(matches[-1])
            if 350.0 <= val_mm <= 1400.0:
                nominal_h_ft = val_mm * MM_TO_FEET
        except Exception:
            pass

    # Check Parameters for tube length
    if nominal_h_ft is None:
        for p_name in ["Tube Length", "Grout Tube Length", "Tube Height", "Height", "Length", "L"]:
            p = instance.LookupParameter(p_name)
            if not p or not p.HasValue:
                if sym: p = sym.LookupParameter(p_name)
            if p and p.HasValue:
                v = p.AsDouble()
                v_mm = v * FEET_TO_MM
                if 350.0 <= v_mm <= 1400.0:
                    nominal_h_ft = v
                    break

    # Inspect 3D Geometry to find the physical top face of the tube sleeve and its Reference
    opt = Options()
    opt.View = view
    opt.ComputeReferences = True
    opt.IncludeNonVisibleObjects = True

    geom = instance.get_Geometry(opt)
    up_faces = [] # (v_pos, ref, area)
    if geom:
        for g in geom:
            if isinstance(g, GeometryInstance):
                for obj in g.GetInstanceGeometry():
                    if isinstance(obj, Solid) and obj.Faces.Size > 0:
                        for face in obj.Faces:
                            if isinstance(face, PlanarFace) and hasattr(face, 'Reference') and face.Reference:
                                n = face.FaceNormal
                                if n.DotProduct(view_up) > 0.95:
                                    v_pos = face.Origin.DotProduct(view_up)
                                    up_faces.append((v_pos, face.Reference, face.Area))

    up_faces.sort(key=lambda x: x[0])

    top_ref = None
    top_v = None

    if up_faces:
        if len(up_faces) >= 2:
            # Candidate faces strictly below the top dowel face and above wall bottom
            tube_candidates = [f for f in up_faces[:-1] if f[0] > (wall_v_min + 0.3)]
            if tube_candidates:
                if nominal_h_ft is not None:
                    target_v = wall_v_min + nominal_h_ft
                    best = min(tube_candidates, key=lambda x: abs(x[0] - target_v))
                    top_v = best[0]
                    top_ref = best[1]
                else:
                    best = max(tube_candidates, key=lambda x: x[2])
                    top_v = best[0]
                    top_ref = best[1]
        
        if top_ref is None:
            if nominal_h_ft is not None:
                top_v = wall_v_min + nominal_h_ft
                top_ref = up_faces[0][1]
            else:
                top_v = up_faces[0][0]
                top_ref = up_faces[0][1]

    if top_v is None:
        if nominal_h_ft is not None:
            top_v = wall_v_min + nominal_h_ft
        else:
            top_v = wall_v_min + (1100.0 * MM_TO_FEET)

    h_ft = top_v - wall_v_min
    if h_ft < 0.5:
        h_ft = 1100.0 * MM_TO_FEET
        top_v = wall_v_min + h_ft

    if top_ref:
        rep = top_ref.ConvertToStableRepresentation(doc)
        if ":INSTANCE:" not in rep:
            inst_rep = "{}:0:INSTANCE:{}".format(instance.UniqueId, rep)
            try:
                top_ref = Reference.ParseFromStableRepresentation(doc, inst_rep)
            except Exception:
                pass

    return {
        'top_v': top_v,
        'h_ft': h_ft,
        'top_ref': top_ref
    }


def get_void_tube_info(instance, view, wall_v_min, wall_v_max):
    """
    Finds the exact bottom elevation and Revit Reference of the Void Tube.
    """
    doc = instance.Document
    view_up = view.UpDirection
    sym = getattr(instance, 'Symbol', None)
    sname = get_symbol_name(sym)
    
    nominal_h_ft = None
    import re
    matches = re.findall(r'(?<!\d)(?:Ø70\s*-\s*)?([4-9]\d{2}|1[0-4]\d{2})(?!\d)', sname)
    if matches:
        try:
            val_mm = float(matches[-1])
            if 350.0 <= val_mm <= 1400.0:
                nominal_h_ft = val_mm * MM_TO_FEET
        except Exception:
            pass

    if nominal_h_ft is None:
        for p_name in ["Tube Length", "Void Tube Length", "Tube Height", "Height", "Length", "L"]:
            p = instance.LookupParameter(p_name)
            if not p or not p.HasValue:
                if sym: p = sym.LookupParameter(p_name)
            if p and p.HasValue:
                v = p.AsDouble()
                v_mm = v * FEET_TO_MM
                if 350.0 <= v_mm <= 1400.0:
                    nominal_h_ft = v
                    break

    bot_ref = get_horizontal_reference(instance, view, prefer_top=False)
    
    bbox = instance.get_BoundingBox(None)
    h_ft = nominal_h_ft or (1150.0 * MM_TO_FEET)
    if bbox:
        v_min_bb = min(XYZ(bbox.Min.X, bbox.Min.Y, bbox.Min.Z).DotProduct(view_up), XYZ(bbox.Max.X, bbox.Max.Y, bbox.Min.Z).DotProduct(view_up))
        v_max_bb = max(XYZ(bbox.Min.X, bbox.Min.Y, bbox.Max.Z).DotProduct(view_up), XYZ(bbox.Max.X, bbox.Max.Y, bbox.Max.Z).DotProduct(view_up))
        calc_h = min(v_max_bb, wall_v_max) - v_min_bb
        if 0.5 < calc_h < (wall_v_max - wall_v_min):
            h_ft = calc_h

    if nominal_h_ft is not None:
        h_ft = nominal_h_ft

    return {
        'bot_v': wall_v_max - h_ft,
        'h_ft': h_ft,
        'bot_ref': bot_ref
    }


def get_vertical_reference(instance, view):
    """Extract a vertical reference (Left/Right) from symbol geometry."""
    view_right = view.RightDirection
    opt = Options()
    opt.View = view
    opt.ComputeReferences = True
    opt.IncludeNonVisibleObjects = True

    geom = instance.get_Geometry(opt)
    if not geom: return None
    
    candidates = []
    loc_pt = instance.Location.Point if hasattr(instance.Location, 'Point') else XYZ.Zero
    loc_h = loc_pt.DotProduct(view_right)

    for g in geom:
        if isinstance(g, GeometryInstance):
            for obj in g.GetInstanceGeometry():
                if isinstance(obj, Line) and hasattr(obj, 'Reference') and obj.Reference:
                    vec = obj.Direction
                    if abs(vec.DotProduct(view_right)) < 0.05:
                        p = obj.GetEndPoint(0)
                        h_pos = p.DotProduct(view_right)
                        candidates.append((h_pos, obj.Reference))
                elif isinstance(obj, Solid) and obj.Faces.Size > 0:
                    for face in obj.Faces:
                        if isinstance(face, PlanarFace) and hasattr(face, 'Reference') and face.Reference:
                            if abs(abs(face.FaceNormal.DotProduct(view_right)) - 1.0) < 0.05:
                                p = face.Origin
                                h_pos = p.DotProduct(view_right)
                                candidates.append((h_pos, face.Reference))

    if candidates:
        candidates.sort(key=lambda x: abs(x[0] - loc_h))
        ref = candidates[0][1]
        rep = ref.ConvertToStableRepresentation(doc)
        if ":INSTANCE:" not in rep:
            inst_rep = "{}:0:INSTANCE:{}".format(instance.UniqueId, rep)
            try:
                return Reference.ParseFromStableRepresentation(doc, inst_rep)
            except Exception:
                return ref
        return ref
    return None



def get_plate_boundary_refs(instance, view):
    """Extract top, bottom, left, right references and bounding coordinates of a plate."""
    doc = instance.Document
    view_right = view.RightDirection
    view_up = view.UpDirection
    opt = Options()
    opt.View = view
    opt.ComputeReferences = True
    opt.IncludeNonVisibleObjects = True

    geom = instance.get_Geometry(opt)
    if not geom: return None

    h_candidates = [] # (v_pos, ref)
    v_candidates = [] # (u_pos, ref)

    for g in geom:
        if isinstance(g, GeometryInstance):
            for obj in g.GetInstanceGeometry():
                if isinstance(obj, Line) and hasattr(obj, 'Reference') and obj.Reference:
                    vec = obj.Direction
                    p = obj.GetEndPoint(0)
                    if abs(vec.DotProduct(view_up)) < 0.05:
                        h_candidates.append((p.DotProduct(view_up), obj.Reference))
                    elif abs(vec.DotProduct(view_right)) < 0.05:
                        v_candidates.append((p.DotProduct(view_right), obj.Reference))
                elif isinstance(obj, Solid) and obj.Faces.Size > 0:
                    for face in obj.Faces:
                        if isinstance(face, PlanarFace) and hasattr(face, 'Reference') and face.Reference:
                            n = face.FaceNormal
                            if abs(abs(n.DotProduct(view_up)) - 1.0) < 0.05:
                                h_candidates.append((face.Origin.DotProduct(view_up), face.Reference))
                            elif abs(abs(n.DotProduct(view_right)) - 1.0) < 0.05:
                                v_candidates.append((face.Origin.DotProduct(view_right), face.Reference))

    v_min_face, v_max_face = None, None
    u_min_face, u_max_face = None, None

    if not h_candidates or not v_candidates:
        ref_t = instance.GetReferences(FamilyInstanceReferenceType.Top)
        ref_b = instance.GetReferences(FamilyInstanceReferenceType.Bottom)
        ref_l = instance.GetReferences(FamilyInstanceReferenceType.Left)
        ref_r = instance.GetReferences(FamilyInstanceReferenceType.Right)
        top_ref = ref_t[0] if ref_t else None
        bot_ref = ref_b[0] if ref_b else None
        left_ref = ref_l[0] if ref_l else None
        right_ref = ref_r[0] if ref_r else None
    else:
        h_candidates.sort(key=lambda x: x[0])
        v_candidates.sort(key=lambda x: x[0])
        bot_ref = h_candidates[0][1]
        top_ref = h_candidates[-1][1]
        left_ref = v_candidates[0][1]
        right_ref = v_candidates[-1][1]
        v_min_face = h_candidates[0][0]
        v_max_face = h_candidates[-1][0]
        u_min_face = v_candidates[0][0]
        u_max_face = v_candidates[-1][0]

    bbox = instance.get_BoundingBox(None)
    if bbox:
        min_pt = bbox.Min
        max_pt = bbox.Max
        pts = [
            XYZ(min_pt.X, min_pt.Y, min_pt.Z),
            XYZ(max_pt.X, min_pt.Y, min_pt.Z),
            XYZ(min_pt.X, max_pt.Y, min_pt.Z),
            XYZ(max_pt.X, max_pt.Y, min_pt.Z),
            XYZ(min_pt.X, min_pt.Y, max_pt.Z),
            XYZ(max_pt.X, min_pt.Y, max_pt.Z),
            XYZ(min_pt.X, max_pt.Y, max_pt.Z),
            XYZ(max_pt.X, max_pt.Y, max_pt.Z)
        ]
        u_vals = [p.DotProduct(view_right) for p in pts]
        v_vals = [p.DotProduct(view_up) for p in pts]
        u_min, u_max = min(u_vals), max(u_vals)
        v_min, v_max = min(v_vals), max(v_vals)
    else:
        loc = instance.Location.Point if hasattr(instance.Location, 'Point') else XYZ.Zero
        u_min = loc.DotProduct(view_right) - 0.33
        u_max = loc.DotProduct(view_right) + 0.33
        v_min = loc.DotProduct(view_up) - 0.33
        v_max = loc.DotProduct(view_up) + 0.33

    if v_min_face is not None and v_max_face is not None and (v_max_face - v_min_face) > 0.05:
        v_min, v_max = v_min_face, v_max_face
    if u_min_face is not None and u_max_face is not None and (u_max_face - u_min_face) > 0.05:
        u_min, u_max = u_min_face, u_max_face

    def to_inst_ref(r):
        if not r: return None
        rep = r.ConvertToStableRepresentation(doc)
        if ":INSTANCE:" not in rep:
            inst_rep = "{}:0:INSTANCE:{}".format(instance.UniqueId, rep)
            try:
                return Reference.ParseFromStableRepresentation(doc, inst_rep)
            except Exception:
                return r
        return r

    return {
        'top_ref': to_inst_ref(top_ref),
        'bot_ref': to_inst_ref(bot_ref),
        'left_ref': to_inst_ref(left_ref),
        'right_ref': to_inst_ref(right_ref),
        'u_min': u_min,
        'u_max': u_max,
        'v_min': v_min,
        'v_max': v_max,
        'v_mid': (v_min + v_max) * 0.5,
        'u_mid': (u_min + u_max) * 0.5,
        'w_ft': abs(u_max - u_min),
        'h_ft': abs(v_max - v_min)
    }

def get_wall_openings_from_geometry(wall, view):
    view_dir = view.ViewDirection
    view_right = view.RightDirection
    view_up = view.UpDirection

    opt = Options()
    opt.View = view
    opt.ComputeReferences = True
    opt.IncludeNonVisibleObjects = False

    geom = wall.get_Geometry(opt)
    if not geom:
        return []

    front_face = None
    for obj in geom:
        if isinstance(obj, Solid) and obj.Faces.Size > 0:
            for face in obj.Faces:
                if isinstance(face, PlanarFace):
                    if face.FaceNormal.IsAlmostEqualTo(view_dir):
                        front_face = face
                        break
            if front_face:
                break

    if not front_face:
        return []

    openings = []
    # EdgeLoops[0] is outer loop, EdgeLoops[1:] are inner loops (holes)
    if front_face.EdgeLoops.Size > 1:
        for i in range(1, front_face.EdgeLoops.Size):
            loop = front_face.EdgeLoops.get_Item(i)
            left_ref = None
            right_ref = None
            bottom_ref = None
            top_ref = None
            min_h = float('inf')
            max_h = float('-inf')
            min_v = float('inf')
            max_v = float('-inf')
            
            for e in loop:
                if not (hasattr(e, 'Reference') and e.Reference):
                    continue
                c = e.AsCurve()
                p0, p1 = c.GetEndPoint(0), c.GetEndPoint(1)
                vec = (p1 - p0).Normalize()
                mid_pt = (p0 + p1) * 0.5
                
                # vertical edge check
                if abs(abs(vec.DotProduct(view_up)) - 1.0) < 0.02:
                    h_pos = mid_pt.DotProduct(view_right)
                    if h_pos < min_h:
                        min_h = h_pos
                        left_ref = e.Reference
                    if h_pos > max_h:
                        max_h = h_pos
                        right_ref = e.Reference
                        
                # horizontal edge check
                elif abs(abs(vec.DotProduct(view_right)) - 1.0) < 0.02:
                    v_pos = mid_pt.DotProduct(view_up)
                    if v_pos < min_v:
                        min_v = v_pos
                        bottom_ref = e.Reference
                    if v_pos > max_v:
                        max_v = v_pos
                        top_ref = e.Reference
            
            if left_ref and right_ref and top_ref and bottom_ref:
                openings.append({
                    "left_ref": left_ref,
                    "right_ref": right_ref,
                    "bottom_ref": bottom_ref,
                    "top_ref": top_ref,
                    "center_h": (min_h + max_h) * 0.5,
                    "center_v": (min_v + max_v) * 0.5
                })
    return openings


def safe_create_dim(doc, view, line, ref_arr, dim_type, is_overall=False):
    try:
        d = doc.Create.NewDimension(view, line, ref_arr, dim_type)
        if not is_overall and d.References.Size <= 2:
            doc.Delete(d.Id)
            return None
        return d
    except Exception:
        return None


from Autodesk.Revit.UI import IExternalEventHandler, ExternalEvent

class AutoDimLiveHandler(IExternalEventHandler):
    def __init__(self):
        self.ui = None
        self.action = None
        self.config = script.get_config()
        self.dim_types = []
        self.overall_dim_type = None
        self.all_elements = []

    def update_status(self, text, color_str):
        if not self.ui: return
        import System
        from System import Action
        def set_status():
            self.ui.lblStatus.Text = text
            if color_str == 'Red':
                self.ui.lblStatus.Foreground = System.Windows.Media.Brushes.Red
            elif color_str == 'OrangeRed':
                self.ui.lblStatus.Foreground = System.Windows.Media.Brushes.OrangeRed
            elif color_str == 'Green':
                self.ui.lblStatus.Foreground = System.Windows.Media.Brushes.Green
        self.ui.Dispatcher.Invoke(Action(set_status))

    def Execute(self, app):
        try:
            uiapp = app
            uidoc = uiapp.ActiveUIDocument
            doc = uidoc.Document
            if self.action == 'RUN':
                self.do_run(doc, uidoc)
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.update_status("ERROR: {}".format(str(e)), 'Red')

    def do_run(self, doc, uidoc):
        import Autodesk.Revit.DB as DB
        from pyrevit import forms, revit
        active_view = doc.ActiveView
        win = self.ui
        config = self.config
        all_elements = getattr(self, 'all_elements', [])
        walls = [e for e in all_elements if isinstance(e, Wall)]
        if not walls:
            self.update_status("No Wall found. Please SCAN first.", 'OrangeRed')
            return
        target_wall = walls[0]

        fam_dict = {}
        for e in all_elements:
            if isinstance(e, FamilyInstance):
                sym = e.Symbol
                fname = sym.FamilyName if sym else "Unknown"
                if fname not in fam_dict: fam_dict[fname] = []
                fam_dict[fname].append(e)

        fam_view_models = win.family_items

        # Save selection state and offsets
        new_saved = {}
        for vm in fam_view_models:
            new_saved[vm.FamilyName] = vm.IsChecked
        config.set_option("family_checked", new_saved)
        config.set_option("spot_elev_top", win.spot_elev_top)
        config.set_option("spot_elev_bottom", win.spot_elev_bottom)
        config.set_option("include_diagonal", getattr(win, 'include_diagonal', False))
        
        new_offsets = {
            "top": win.top_offset,
            "bottom": win.bottom_offset,
            "left": win.left_offset,
            "spacing": win.layer_spacing
        }
        config.set_option("dim_offsets", new_offsets)
        script.save_config()

        # Extract wall boundaries
        boundary_info = get_wall_boundary_edges(target_wall, active_view)
        if not boundary_info:
            self.update_status("Failed to extract Wall boundary edges.", 'OrangeRed')
            return

        left_ref = boundary_info["left_ref"]
        right_ref = boundary_info["right_ref"]
        bottom_ref = boundary_info["bottom_ref"]
        top_ref = boundary_info["top_ref"]
        min_h = boundary_info["min_h"]
        max_h = boundary_info["max_h"]
        min_v = boundary_info["min_v"]
        max_v = boundary_info["max_v"]
        front_pt = boundary_info["front_pt"]

        view_right = active_view.RightDirection
        view_up = active_view.UpDirection
        view_dir = active_view.ViewDirection

        origin_proj = front_pt

        dim_types = self.dim_types
        overall_dim_type = self.overall_dim_type
        sel_dim_type = win.selected_dim_type or (dim_types[0][1] if dim_types else None)
        if not overall_dim_type:
            overall_dim_type = sel_dim_type

        # Offset layers (in mm)
        top_offset_mm = win.top_offset
        bottom_offset_mm = win.bottom_offset
        left_offset_mm = win.left_offset
        layer_spacing_mm = win.layer_spacing

        created_dims = []

        with revit.Transaction("Auto Dim Assembly Elements"):
            # Auto-dimension Wall Topology Openings
            wall_openings = get_wall_openings_from_geometry(target_wall, active_view)
            for op in wall_openings:
                # Horizontal dim through center of opening
                ref_arr_h = ReferenceArray()
                ref_arr_h.Append(left_ref)
                ref_arr_h.Append(op["left_ref"])
                ref_arr_h.Append(op["right_ref"])
                ref_arr_h.Append(right_ref)
                
                p1_h = origin_proj + view_right * (min_h - 1.0) + view_up * (op["center_v"] - origin_proj.DotProduct(view_up))
                p2_h = origin_proj + view_right * (max_h + 1.0) + view_up * (op["center_v"] - origin_proj.DotProduct(view_up))
                dim_line_h = Line.CreateBound(p1_h, p2_h)
                try:
                    d = doc.Create.NewDimension(active_view, dim_line_h, ref_arr_h, sel_dim_type)
                    created_dims.append(d)
                except Exception:
                    pass
                    
                # Vertical dim through center of opening
                ref_arr_v = ReferenceArray()
                ref_arr_v.Append(bottom_ref)
                ref_arr_v.Append(op["bottom_ref"])
                ref_arr_v.Append(op["top_ref"])
                ref_arr_v.Append(top_ref)
                
                p1_v = origin_proj + view_right * (op["center_h"] - origin_proj.DotProduct(view_right)) + view_up * (min_v - 1.0)
                p2_v = origin_proj + view_right * (op["center_h"] - origin_proj.DotProduct(view_right)) + view_up * (max_v + 1.0)
                dim_line_v = Line.CreateBound(p1_v, p2_v)
                try:
                    d = doc.Create.NewDimension(active_view, dim_line_v, ref_arr_v, sel_dim_type)
                    created_dims.append(d)
                except Exception:
                    pass

            # Process each selected family
            for vm in fam_view_models:
                if not vm.IsChecked:
                    continue

                fname = vm.FamilyName
                instances = vm.Elements
                fname_lower = fname.lower()

                # 1. Void Tubes
                if "void tube" in fname_lower:
                    tubes = []
                    for inst in instances:
                        pt = inst.Location.Point if hasattr(inst.Location, 'Point') else None
                        if pt:
                            h_val = pt.DotProduct(view_right)
                            tubes.append((inst, h_val))
                    tubes.sort(key=lambda item: item[1])

                    ref_arr = ReferenceArray()
                    ref_arr.Append(left_ref)
                    has_tube_ref = False
                    for inst, h in tubes:
                        refs = inst.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
                        if not refs:
                            refs = inst.GetReferences(FamilyInstanceReferenceType.CenterLeftRight)
                        if refs and len(refs) > 0:
                            ref_arr.Append(refs[0])
                            has_tube_ref = True
                    ref_arr.Append(right_ref)

                    if has_tube_ref:
                        v_pos = max_v + win.top_offset * MM_TO_FEET
                        p1 = origin_proj + view_right * (min_h - 1.0) + view_up * (v_pos - origin_proj.DotProduct(view_up))
                        p2 = origin_proj + view_right * (max_h - 1.0) + view_up * (v_pos - origin_proj.DotProduct(view_up))
                        dim_line = Line.CreateBound(p1, p2)
                        try:
                            d = doc.Create.NewDimension(active_view, dim_line, ref_arr, sel_dim_type)
                            if d and d.References.Size > 2:
                                created_dims.append(d)
                            elif d:
                                doc.Delete(d.Id)
                        except Exception:
                            pass
                    
                    # --- DIM CHIá»€U CAO VOID TUBE ---
                    if tubes:
                        first_tube = tubes[0][0]
                        bottom_ref_tube = get_horizontal_reference(first_tube, active_view, prefer_top=False)
                        if not bottom_ref_tube:
                            refs = first_tube.GetReferences(FamilyInstanceReferenceType.Bottom)
                            if not refs: refs = first_tube.GetReferences(FamilyInstanceReferenceType.CenterElevation)
                            if not refs: refs = first_tube.GetReferences(FamilyInstanceReferenceType.Top)
                            if refs: bottom_ref_tube = refs[0]
                        if bottom_ref_tube:
                            ref_arr_v = ReferenceArray()
                            ref_arr_v.Append(top_ref)  # Äá»‰nh tÆ°á»ng
                            ref_arr_v.Append(bottom_ref_tube) # ÄÃ¡y á»‘ng Void
                            
                            h_pos = min_h - (win.left_offset + 1 * layer_spacing_mm) * MM_TO_FEET
                            p1 = origin_proj + view_right * (h_pos - origin_proj.DotProduct(view_right)) + view_up * (min_v - 1.0)
                            p2 = origin_proj + view_right * (h_pos - origin_proj.DotProduct(view_right)) + view_up * (max_v + 1.0)
                            dim_line_v = Line.CreateBound(p1, p2)
                            try:
                                d = doc.Create.NewDimension(active_view, dim_line_v, ref_arr_v, sel_dim_type)
                                created_dims.append(d)
                            except Exception:
                                pass

                # 2. Grout Tubes
                elif "grout tube" in fname_lower:
                    tubes = []
                    for inst in instances:
                        pt = inst.Location.Point if hasattr(inst.Location, 'Point') else None
                        if pt:
                            h_val = pt.DotProduct(view_right)
                            tubes.append((inst, h_val))
                    tubes.sort(key=lambda item: item[1])

                    ref_arr = ReferenceArray()
                    ref_arr.Append(left_ref)
                    has_tube_ref = False
                    for inst, h in tubes:
                        refs = inst.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
                        if not refs:
                            refs = inst.GetReferences(FamilyInstanceReferenceType.CenterLeftRight)
                        if refs and len(refs) > 0:
                            ref_arr.Append(refs[0])
                            has_tube_ref = True
                    ref_arr.Append(right_ref)

                    if has_tube_ref:
                        v_pos = min_v - bottom_offset_mm * MM_TO_FEET
                        p1 = origin_proj + view_right * (min_h - 1.0) + view_up * (v_pos - origin_proj.DotProduct(view_up))
                        p2 = origin_proj + view_right * (max_h + 1.0) + view_up * (v_pos - origin_proj.DotProduct(view_up))
                        dim_line = Line.CreateBound(p1, p2)
                        try:
                            d = doc.Create.NewDimension(active_view, dim_line, ref_arr, sel_dim_type)
                            if d and d.References.Size > 2:
                                created_dims.append(d)
                                bottom_offset_mm += layer_spacing_mm
                            elif d:
                                doc.Delete(d.Id)
                        except Exception:
                            pass
                    
                    # --- DIM CHIỀU CAO GROUT TUBE (Layer 2 Left) ---
                    if tubes:
                        first_tube = tubes[0][0]
                        g_info = get_grout_tube_info(first_tube, active_view, min_v, max_v)
                        top_ref_tube = g_info['top_ref']
                        if not top_ref_tube:
                            top_ref_tube = get_horizontal_reference(first_tube, active_view, prefer_top=True)
                        if not top_ref_tube:
                            refs = first_tube.GetReferences(FamilyInstanceReferenceType.Top)
                            if refs: top_ref_tube = refs[0]
                        if top_ref_tube:
                            ref_arr_v = ReferenceArray()
                            ref_arr_v.Append(bottom_ref)  # Đáy tường
                            ref_arr_v.Append(top_ref_tube) # Đỉnh ống Grout
                            
                            h_pos = min_h - (win.left_offset + 1 * layer_spacing_mm) * MM_TO_FEET
                            p1 = origin_proj + view_right * (h_pos - origin_proj.DotProduct(view_right)) + view_up * (min_v - 1.0)
                            p2 = origin_proj + view_right * (h_pos - origin_proj.DotProduct(view_right)) + view_up * (max_v + 1.0)
                            dim_line_v = Line.CreateBound(p1, p2)
                            try:
                                d = doc.Create.NewDimension(active_view, dim_line_v, ref_arr_v, sel_dim_type)
                                created_dims.append(d)
                            except Exception:
                                pass

                # 3. Ferrule with Bracing
                elif "ferrule" in fname_lower and "bracing" in fname_lower:
                    ferrules = []
                    for inst in instances:
                        pt = inst.Location.Point if hasattr(inst.Location, 'Point') else None
                        if pt:
                            h_val = pt.DotProduct(view_right)
                            v_val = pt.DotProduct(view_up)
                            ferrules.append((inst, h_val, v_val))
                    ferrules.sort(key=lambda item: item[1])

                    # A. Horizontal dim across ferrules
                    ref_arr_h = ReferenceArray()
                    ref_arr_h.Append(left_ref)
                    avg_v = sum([item[2] for item in ferrules]) / float(len(ferrules))
                    for inst, h, v in ferrules:
                        refs = inst.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
                        if refs and len(refs) > 0:
                            ref_arr_h.Append(refs[0])
                    ref_arr_h.Append(right_ref)

                    if ref_arr_h.Size >= 2:
                        dim_v = avg_v - 350.0 * MM_TO_FEET
                        p1 = origin_proj + view_right * (min_h - 1.0) + view_up * (dim_v - origin_proj.DotProduct(view_up))
                        p2 = origin_proj + view_right * (max_h + 1.0) + view_up * (dim_v - origin_proj.DotProduct(view_up))
                        dim_line_h = Line.CreateBound(p1, p2)
                        try:
                            d = doc.Create.NewDimension(active_view, dim_line_h, ref_arr_h, sel_dim_type)
                            created_dims.append(d)
                        except Exception:
                            pass

                    # B. Vertical height dim from bottom of wall to ferrule (Layer 4 Left)
                    if ferrules:
                        first_inst = ferrules[0][0]
                        fe_refs = first_inst.GetReferences(FamilyInstanceReferenceType.CenterLeftRight)
                        if not fe_refs:
                            fe_refs = first_inst.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
                        if fe_refs and len(fe_refs) > 0:
                            ref_arr_v = ReferenceArray()
                            ref_arr_v.Append(bottom_ref)
                            ref_arr_v.Append(fe_refs[0])

                            h_pos = min_h - (win.left_offset + 3 * layer_spacing_mm) * MM_TO_FEET
                            p1 = origin_proj + view_right * (h_pos - origin_proj.DotProduct(view_right)) + view_up * (min_v - 1.0)
                            p2 = origin_proj + view_right * (h_pos - origin_proj.DotProduct(view_right)) + view_up * (avg_v + 1.0)
                            dim_line_v = Line.CreateBound(p1, p2)
                            try:
                                d = doc.Create.NewDimension(active_view, dim_line_v, ref_arr_v, sel_dim_type)
                                created_dims.append(d)
                            except Exception:
                                pass

                # 4. Standard Ferrule (without bracing)
                elif "ferrule" in fname_lower:
                    ferrules = []
                    for inst in instances:
                        pt = inst.Location.Point if hasattr(inst.Location, 'Point') else None
                        if pt:
                            h_val = pt.DotProduct(view_right)
                            v_val = pt.DotProduct(view_up)
                            ferrules.append((inst, h_val, v_val))
                    ferrules.sort(key=lambda item: item[1])

                    if ferrules:
                        # Calculate average vertical position of ferrules for placing the dimension line
                        avg_v = sum([item[2] for item in ferrules]) / float(len(ferrules))
                        
                        # --- HORIZONTAL DIMENSION ---
                        dim_v = avg_v + (600.0 * MM_TO_FEET)
                        p1 = origin_proj + view_right * (min_h - 1.0) + view_up * (dim_v - origin_proj.DotProduct(view_up))
                        p2 = origin_proj + view_right * (max_h + 1.0) + view_up * (dim_v - origin_proj.DotProduct(view_up))
                        dim_line_h = Line.CreateBound(p1, p2)

                        ref_arr_h = ReferenceArray()
                        ref_arr_h.Append(left_ref)
                        has_ref = False
                        
                        for i, (inst, h, v) in enumerate(ferrules):
                            # Smart Geometric Reference extraction
                            ref = get_vertical_reference(inst, active_view)
                            if not ref:
                                # Fallback to predefined planes
                                refs = inst.GetReferences(FamilyInstanceReferenceType.CenterLeftRight)
                                if refs: ref = refs[0]
                                if not ref:
                                    refs = inst.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
                                    if refs: ref = refs[0]
                            if ref:
                                ref_arr_h.Append(ref)
                                has_ref = True
                                
                        ref_arr_h.Append(right_ref)

                        if has_ref and ref_arr_h.Size >= 3:
                            try:
                                d = doc.Create.NewDimension(active_view, dim_line_h, ref_arr_h, sel_dim_type)
                                created_dims.append(d)
                            except Exception:
                                pass

                # 4. Lifters (Top Lifters and Side Lifters)
                elif "lifter" in fname_lower:
                    top_lifters = []
                    side_lifters = []

                    for inst in instances:
                        pt = inst.Location.Point if hasattr(inst.Location, 'Point') else None
                        if pt:
                            v_val = pt.DotProduct(view_up)
                            h_val = pt.DotProduct(view_right)
                            # Check if within 550mm of wall top
                            if (max_v - v_val) < 550.0 * MM_TO_FEET:
                                top_lifters.append((inst, h_val))
                            else:
                                side_lifters.append((inst, h_val, v_val))

                    # Top Lifters Horizontal Dim (GIỮ NGUYÊN 100% CODE)
                    if top_lifters:
                        top_lifters.sort(key=lambda item: item[1])
                        ref_arr_tl = ReferenceArray()
                        ref_arr_tl.Append(left_ref)
                        has_tl_ref = False
                        for inst, h in top_lifters:
                            refs = inst.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
                            if not refs:
                                refs = inst.GetReferences(FamilyInstanceReferenceType.CenterLeftRight)
                            if refs and len(refs) > 0:
                                ref_arr_tl.Append(refs[0])
                                has_tl_ref = True
                        ref_arr_tl.Append(right_ref)

                        if has_tl_ref:
                            v_pos = max_v + (win.top_offset + layer_spacing_mm) * MM_TO_FEET
                            p1 = origin_proj + view_right * (min_h - 1.0) + view_up * (v_pos - origin_proj.DotProduct(view_up))
                            p2 = origin_proj + view_right * (max_h + 1.0) + view_up * (v_pos - origin_proj.DotProduct(view_up))
                            dim_line = Line.CreateBound(p1, p2)
                            d = safe_create_dim(doc, active_view, dim_line, ref_arr_tl, sel_dim_type, is_overall=False)
                            if d:
                                created_dims.append(d)

                    # Side Lifters Vertical Dim (Support Left Layer 3, Right Layer 2, or Both!)
                    if side_lifters:
                        wall_mid_u = (min_h + max_h) * 0.5
                        left_sl = [item for item in side_lifters if item[1] < wall_mid_u]
                        right_sl = [item for item in side_lifters if item[1] >= wall_mid_u]

                        # 1. Left Side Lifters: Layer 3 on the Left (offset index 2)
                        if left_sl:
                            left_sl.sort(key=lambda item: item[2])
                            ref_arr_sl = ReferenceArray()
                            ref_arr_sl.Append(bottom_ref)
                            has_sl_ref = False
                            for inst, h, v in left_sl:
                                sl_ref = get_side_lifter_reference(inst, active_view)
                                if sl_ref:
                                    ref_arr_sl.Append(sl_ref)
                                    has_sl_ref = True
                            ref_arr_sl.Append(top_ref)

                            if has_sl_ref and ref_arr_sl.Size >= 3:
                                h_pos_sl = min_h - (win.left_offset + 2 * layer_spacing_mm) * MM_TO_FEET
                                p1 = origin_proj + view_right * (h_pos_sl - origin_proj.DotProduct(view_right)) + view_up * (min_v - 1.0)
                                p2 = origin_proj + view_right * (h_pos_sl - origin_proj.DotProduct(view_right)) + view_up * (max_v + 1.0)
                                dim_line = Line.CreateBound(p1, p2)
                                try:
                                    d = doc.Create.NewDimension(active_view, dim_line, ref_arr_sl, sel_dim_type)
                                    if d:
                                        created_dims.append(d)
                                except Exception:
                                    pass

                        # 2. Right Side Lifters: Layer 2 on the Right (offset index 1)
                        if right_sl:
                            right_sl.sort(key=lambda item: item[2])
                            ref_arr_sr = ReferenceArray()
                            ref_arr_sr.Append(bottom_ref)
                            has_sr_ref = False
                            for inst, h, v in right_sl:
                                sl_ref = get_side_lifter_reference(inst, active_view)
                                if sl_ref:
                                    ref_arr_sr.Append(sl_ref)
                                    has_sr_ref = True
                            ref_arr_sr.Append(top_ref)

                            if has_sr_ref and ref_arr_sr.Size >= 3:
                                h_pos_sr = max_h + (win.left_offset + 1 * layer_spacing_mm) * MM_TO_FEET
                                p1 = origin_proj + view_right * (h_pos_sr - origin_proj.DotProduct(view_right)) + view_up * (min_v - 1.0)
                                p2 = origin_proj + view_right * (h_pos_sr - origin_proj.DotProduct(view_right)) + view_up * (max_v + 1.0)
                                dim_line = Line.CreateBound(p1, p2)
                                try:
                                    d = doc.Create.NewDimension(active_view, dim_line, ref_arr_sr, sel_dim_type)
                                    if d:
                                        created_dims.append(d)
                                except Exception:
                                    pass

                # 5. Cast In Plate (Continuous Vertical Chain + Single Middle Horizontal Dim)
                elif "cast in plate" in fname_lower or "plate" in fname_lower:
                    plates_data = []
                    for inst in instances:
                        p_info = get_plate_boundary_refs(inst, active_view)
                        if p_info:
                            plates_data.append((inst, p_info))

                    if plates_data:
                        wall_mid_u = (min_h + max_h) * 0.5
                        left_plates = [x for x in plates_data if x[1]['u_mid'] < wall_mid_u]
                        right_plates = [x for x in plates_data if x[1]['u_mid'] >= wall_mid_u]

                        # ==================== LEFT PLATES ====================
                        if left_plates:
                            # Sort left plates from top to bottom (descending v_mid)
                            left_plates.sort(key=lambda x: x[1]['v_mid'], reverse=True)

                            # --- A1. CONTINUOUS VERTICAL CHAIN LEFT (Top of wall -> Left Plates -> Bottom of wall) ---
                            ref_arr_v_l = ReferenceArray()
                            ref_arr_v_l.Append(top_ref)
                            has_plate_refs_l = False

                            for inst, p_info in left_plates:
                                if p_info['top_ref'] and p_info['bot_ref']:
                                    ref_arr_v_l.Append(p_info['top_ref'])
                                    ref_arr_v_l.Append(p_info['bot_ref'])
                                    has_plate_refs_l = True

                            ref_arr_v_l.Append(bottom_ref)

                            if has_plate_refs_l and ref_arr_v_l.Size >= 3:
                                h_pos_v = min_h - win.left_offset * MM_TO_FEET  # Layer 1 Left
                                p1_v = origin_proj + view_right * (h_pos_v - origin_proj.DotProduct(view_right)) + view_up * (min_v - 1.0)
                                p2_v = origin_proj + view_right * (h_pos_v - origin_proj.DotProduct(view_right)) + view_up * (max_v + 1.0)
                                dim_line_v = Line.CreateBound(p1_v, p2_v)
                                try:
                                    d = doc.Create.NewDimension(active_view, dim_line_v, ref_arr_v_l, sel_dim_type)
                                    if d:
                                        created_dims.append(d)
                                except Exception:
                                    pass

                            # --- B1. HORIZONTAL DIMENSION FOR TOP-LEFT PLATE (Cụm trên) ---
                            top_l_inst, top_l_info = left_plates[0]
                            if top_l_info['left_ref'] and top_l_info['right_ref']:
                                ref_arr_h_l = ReferenceArray()
                                ref_arr_h_l.Append(left_ref)
                                ref_arr_h_l.Append(top_l_info['left_ref'])
                                ref_arr_h_l.Append(top_l_info['right_ref'])

                                v_line_h = top_l_info['v_mid']
                                p1_h = origin_proj + view_right * (min_h - 1.0) + view_up * (v_line_h - origin_proj.DotProduct(view_up))
                                p2_h = origin_proj + view_right * (max_h + 1.0) + view_up * (v_line_h - origin_proj.DotProduct(view_up))
                                dim_line_h = Line.CreateBound(p1_h, p2_h)
                                try:
                                    d = doc.Create.NewDimension(active_view, dim_line_h, ref_arr_h_l, sel_dim_type)
                                    if d:
                                        created_dims.append(d)
                                except Exception:
                                    pass

                        # ==================== RIGHT PLATES ====================
                        if right_plates:
                            # Sort right plates from top to bottom (descending v_mid)
                            right_plates.sort(key=lambda x: x[1]['v_mid'], reverse=True)

                            # --- A2. CONTINUOUS VERTICAL CHAIN RIGHT (Top of wall -> Right Plates -> Bottom of wall) ---
                            ref_arr_v_r = ReferenceArray()
                            ref_arr_v_r.Append(top_ref)
                            has_plate_refs_r = False

                            for inst, p_info in right_plates:
                                if p_info['top_ref'] and p_info['bot_ref']:
                                    ref_arr_v_r.Append(p_info['top_ref'])
                                    ref_arr_v_r.Append(p_info['bot_ref'])
                                    has_plate_refs_r = True

                            ref_arr_v_r.Append(bottom_ref)

                            if has_plate_refs_r and ref_arr_v_r.Size >= 3:
                                h_pos_v = max_h + win.left_offset * MM_TO_FEET  # Layer 1 Right
                                p1_v = origin_proj + view_right * (h_pos_v - origin_proj.DotProduct(view_right)) + view_up * (min_v - 1.0)
                                p2_v = origin_proj + view_right * (h_pos_v - origin_proj.DotProduct(view_right)) + view_up * (max_v + 1.0)
                                dim_line_v = Line.CreateBound(p1_v, p2_v)
                                try:
                                    d = doc.Create.NewDimension(active_view, dim_line_v, ref_arr_v_r, sel_dim_type)
                                    if d:
                                        created_dims.append(d)
                                except Exception:
                                    pass

                            # --- B2. HORIZONTAL DIMENSION FOR TOP-RIGHT PLATE (Cụm trên) ---
                            top_r_inst, top_r_info = right_plates[0]
                            if top_r_info['left_ref'] and top_r_info['right_ref']:
                                ref_arr_h_r = ReferenceArray()
                                ref_arr_h_r.Append(top_r_info['left_ref'])
                                ref_arr_h_r.Append(top_r_info['right_ref'])
                                ref_arr_h_r.Append(right_ref)

                                v_line_h = top_r_info['v_mid']
                                p1_h = origin_proj + view_right * (min_h - 1.0) + view_up * (v_line_h - origin_proj.DotProduct(view_up))
                                p2_h = origin_proj + view_right * (max_h + 1.0) + view_up * (v_line_h - origin_proj.DotProduct(view_up))
                                dim_line_h = Line.CreateBound(p1_h, p2_h)
                                try:
                                    d = doc.Create.NewDimension(active_view, dim_line_h, ref_arr_h_r, sel_dim_type)
                                    if d:
                                        created_dims.append(d)
                                except Exception:
                                    pass

                # 6. Generic Family Fallback
                else:
                    gen_items = []
                    for inst in instances:
                        pt = inst.Location.Point if hasattr(inst.Location, 'Point') else None
                        if pt:
                            h_val = pt.DotProduct(view_right)
                            gen_items.append((inst, h_val))
                    gen_items.sort(key=lambda item: item[1])

                    ref_arr_gen = ReferenceArray()
                    ref_arr_gen.Append(left_ref)
                    has_gen_ref = False
                    for inst, h in gen_items:
                        refs = inst.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
                        if not refs:
                            refs = inst.GetReferences(FamilyInstanceReferenceType.CenterLeftRight)
                        if refs and len(refs) > 0:
                            ref_arr_gen.Append(refs[0])
                            has_gen_ref = True
                    ref_arr_gen.Append(right_ref)

                    if has_gen_ref:
                        v_pos = max_v + top_offset_mm * MM_TO_FEET
                        p1 = origin_proj + view_right * (min_h - 1.0) + view_up * (v_pos - origin_proj.DotProduct(view_up))
                        p2 = origin_proj + view_right * (max_h + 1.0) + view_up * (v_pos - origin_proj.DotProduct(view_up))
                        dim_line = Line.CreateBound(p1, p2)
                        d = safe_create_dim(doc, active_view, dim_line, ref_arr_gen, sel_dim_type, is_overall=False)
                        if d:
                            created_dims.append(d)
                            top_offset_mm += layer_spacing_mm

            # Overall Wall Dimensions (Width & Height)
            if win.include_overall:
                # Overall Width
                ref_arr_ow = ReferenceArray()
                ref_arr_ow.Append(left_ref)
                ref_arr_ow.Append(right_ref)
                v_pos = max_v + (win.top_offset + 2 * layer_spacing_mm) * MM_TO_FEET
                p1 = origin_proj + view_right * (min_h - 1.0) + view_up * (v_pos - origin_proj.DotProduct(view_up))
                p2 = origin_proj + view_right * (max_h + 1.0) + view_up * (v_pos - origin_proj.DotProduct(view_up))
                line_ow = Line.CreateBound(p1, p2)
                try:
                    d = doc.Create.NewDimension(active_view, line_ow, ref_arr_ow, overall_dim_type)
                    created_dims.append(d)
                except Exception:
                    pass

                # Overall Height (Layer 5 Left)
                ref_arr_oh = ReferenceArray()
                ref_arr_oh.Append(bottom_ref)
                ref_arr_oh.Append(top_ref)
                h_pos = min_h - (win.left_offset + 4 * layer_spacing_mm) * MM_TO_FEET
                p1 = origin_proj + view_right * (h_pos - origin_proj.DotProduct(view_right)) + view_up * (min_v - 1.0)
                p2 = origin_proj + view_right * (h_pos - origin_proj.DotProduct(view_right)) + view_up * (max_v + 1.0)
                line_oh = Line.CreateBound(p1, p2)
                try:
                    d = doc.Create.NewDimension(active_view, line_oh, ref_arr_oh, overall_dim_type)
                    created_dims.append(d)
                except Exception:
                    pass

            # Spot Elevations (Layer 6 Left)
            if win.spot_elev_top or win.spot_elev_bottom:
                # Move spot leader outside overall dim (6.0 * layer_spacing_mm)
                spot_x_offset_ft = (win.left_offset + 6.0 * layer_spacing_mm) * MM_TO_FEET
                leader_ext_ft = 0.5 * layer_spacing_mm * MM_TO_FEET
                
                spot_bend_h = min_h - spot_x_offset_ft
                spot_end_h = spot_bend_h - leader_ext_ft
                
                # Top Spot
                if win.spot_elev_top and win.selected_spot_type_top:
                    try:
                        pt_top = origin_proj + view_right * (min_h - origin_proj.DotProduct(view_right)) + view_up * (max_v - origin_proj.DotProduct(view_up))
                        bend_top = origin_proj + view_right * (spot_bend_h - origin_proj.DotProduct(view_right)) + view_up * (max_v - origin_proj.DotProduct(view_up))
                        end_top = origin_proj + view_right * (spot_end_h - origin_proj.DotProduct(view_right)) + view_up * (max_v - origin_proj.DotProduct(view_up))
                        
                        s1 = doc.Create.NewSpotElevation(active_view, top_ref, pt_top, bend_top, end_top, pt_top, True)
                        if s1:
                            s1.ChangeTypeId(win.selected_spot_type_top.Id)
                    except Exception:
                        pass
                    
                # Bottom Spot
                if win.spot_elev_bottom and win.selected_spot_type_bottom:
                    try:
                        pt_bot = origin_proj + view_right * (min_h - origin_proj.DotProduct(view_right)) + view_up * (min_v - origin_proj.DotProduct(view_up))
                        bend_bot = origin_proj + view_right * (spot_bend_h - origin_proj.DotProduct(view_right)) + view_up * (min_v - origin_proj.DotProduct(view_up))
                        end_bot = origin_proj + view_right * (spot_end_h - origin_proj.DotProduct(view_right)) + view_up * (min_v - origin_proj.DotProduct(view_up))
                        
                        s2 = doc.Create.NewSpotElevation(active_view, bottom_ref, pt_bot, bend_bot, end_bot, pt_bot, True)
                        if s2:
                            s2.ChangeTypeId(win.selected_spot_type_bottom.Id)
                    except Exception:
                        pass

            # Diagonal Dimension (Bottom-Left to Top-Right)
            if getattr(win, 'include_diagonal', False):
                try:
                    pt_bl = origin_proj + view_right * (min_h - origin_proj.DotProduct(view_right)) + view_up * (min_v - origin_proj.DotProduct(view_up))
                    pt_tr = origin_proj + view_right * (max_h - origin_proj.DotProduct(view_right)) + view_up * (max_v - origin_proj.DotProduct(view_up))
                    
                    if pt_bl.DistanceTo(pt_tr) > 0.01:
                        # Dimension line geometry
                        line_diag = Line.CreateBound(pt_bl, pt_tr)
                        
                        # Microscopic Detail Lines on the view plane
                        tiny_offset = view_right * 0.003
                        line1 = Line.CreateBound(pt_bl, pt_bl + tiny_offset)
                        line2 = Line.CreateBound(pt_tr, pt_tr + tiny_offset)
                        
                        dt1 = doc.Create.NewDetailCurve(active_view, line1)
                        dt2 = doc.Create.NewDetailCurve(active_view, line2)
                        
                        # Try to set <Invisible lines> style if available
                        try:
                            lines_cat = doc.Settings.Categories.get_Item(BuiltInCategory.OST_Lines)
                            if lines_cat:
                                for subcat in lines_cat.SubCategories:
                                    if subcat.Name in ["<Invisible lines>", "<Đường nét ẩn>"]:
                                        inv_style = subcat.GetGraphicsStyle(GraphicsStyleType.Projection)
                                        if inv_style:
                                            dt1.LineStyle = inv_style
                                            dt2.LineStyle = inv_style
                                        break
                        except Exception:
                            pass
                            
                        ref1 = dt1.GeometryCurve.GetEndPointReference(0)
                        ref2 = dt2.GeometryCurve.GetEndPointReference(0)
                        
                        ref_arr_diag = ReferenceArray()
                        ref_arr_diag.Append(ref1)
                        ref_arr_diag.Append(ref2)
                        
                        diag_dim_type = sel_dim_type or overall_dim_type
                        if diag_dim_type:
                            d_diag = doc.Create.NewDimension(active_view, line_diag, ref_arr_diag, diag_dim_type)
                        else:
                            d_diag = doc.Create.NewDimension(active_view, line_diag, ref_arr_diag)
                            
                        if d_diag:
                            created_dims.append(d_diag)
                except Exception:
                    pass

        if created_dims:
            self.update_status("SUCCESS: {} dims created.".format(len(created_dims)), 'Green')
        else:
            self.update_status("No dimensions created. Check view/selection.", 'OrangeRed')




    def GetName(self):
        return "AutoDimLiveHandler"

try:
    ext_handler
except NameError:
    ext_handler = AutoDimLiveHandler()
    ext_event = ExternalEvent.Create(ext_handler)

def main():
    try:
        doc = revit.doc
        config = script.get_config()
        
        # Collect Linear Dimension Types
        dt_collector = FilteredElementCollector(doc).OfClass(DimensionType).ToElements()
        dim_types = []
        overall_dim_type = None

        for dt in dt_collector:
            if dt.StyleType == DimensionStyleType.Linear:
                p = dt.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
                dt_name = p.AsString() if p else getattr(dt, 'Name', 'Linear Dim')
                if dt_name:
                    dim_types.append((dt_name, dt))
                    if "4.0 ARIAL NARROW" in dt_name:
                        overall_dim_type = dt

        dim_types.sort(key=lambda item: item[0])

        # Collect Spot Elevation Types
        spot_types = []
        try:
            from Autodesk.Revit.DB import SpotDimensionType
            spot_collector = FilteredElementCollector(doc).OfClass(SpotDimensionType).ToElements()
            for st in spot_collector:
                st_name = getattr(st, 'Name', '')
                if not st_name:
                    p = st.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
                    if p: st_name = p.AsString()
                if st_name:
                    spot_types.append((st_name, st))
        except Exception:
            pass

        try:
            for dt in dt_collector:
                if hasattr(dt, 'StyleType') and str(dt.StyleType) == 'SpotElevation':
                    dt_name = getattr(dt, 'Name', '')
                    if not dt_name:
                        p = dt.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
                        if p: dt_name = p.AsString()
                    if dt_name and not any(n == dt_name for n, _ in spot_types):
                        spot_types.append((dt_name, dt))
        except Exception:
            pass

        spot_types.sort(key=lambda item: item[0])

        xaml_path = os.path.join(os.path.dirname(__file__), "ui.xaml")
        # Provide empty family items initially
        import System
        win = AutoDimAssemblyWindow(xaml_path, "None", "None", [], dim_types, spot_types, config)
        ext_handler.ui = win
        ext_handler.dim_types = dim_types
        ext_handler.overall_dim_type = overall_dim_type
        
        try:
            win._on_scan(None, None)
        except Exception as scan_e:
            forms.alert("Error during initial scan: {}".format(scan_e))
            
        win.Show()
    except Exception as e:
        import traceback
        forms.alert(traceback.format_exc(), title="Debug Crash")

if __name__ == '__main__':
    main()
