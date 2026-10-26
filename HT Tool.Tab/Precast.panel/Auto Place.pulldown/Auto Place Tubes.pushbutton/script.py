# -*- coding: utf-8 -*-
import os
import sys
import clr
import codecs
import math

clr.AddReference('RevitAPI')
clr.AddReference('RevitAPIUI')

from Autodesk.Revit.DB import (
    FilteredElementCollector, FamilySymbol, BuiltInParameter, Wall,
    Transaction, TransactionGroup, HostObjectUtils, ShellLayerType,
    XYZ, Line, Options, Solid, Face, PlanarFace, Reference, BoundingBoxXYZ
)
from Autodesk.Revit.UI.Selection import ObjectType, ISelectionFilter
from Autodesk.Revit.Exceptions import OperationCanceledException

from pyrevit import revit, forms, script
from pyrevit.forms import WPFWindow

doc = revit.doc
uidoc = revit.uidoc

def mm_to_ft(mm):
    return mm / 304.8

class WallSelectionFilter(ISelectionFilter):
    def AllowElement(self, elem):
        return isinstance(elem, Wall)
    def AllowReference(self, ref, pos):
        return False

class GenericSelectionFilter(ISelectionFilter):
    def AllowElement(self, elem):
        return True
    def AllowReference(self, ref, pos):
        return False

class SymbolItem(object):
    def __init__(self, fs):
        self.fs = fs
        
    @property
    def Name(self):
        try:
            fname = self.fs.FamilyName
            sname = self.fs.Name
            if fname and sname:
                return "[{}] - {}".format(fname, sname)
        except:
            pass
        param = self.fs.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
        return param.AsString() if param else "Unknown"

def get_largest_face(solid, normal_match):
    best_face = None
    max_area = -1
    for face in solid.Faces:
        if isinstance(face, PlanarFace):
            if face.FaceNormal.IsAlmostEqualTo(normal_match):
                if face.Area > max_area:
                    max_area = face.Area
                    best_face = face
    return best_face

def get_centroid(solid):
    return solid.ComputeCentroid()

class AutoPlaceTubesWindow(WPFWindow):
    def __init__(self, xaml_source, literal_string=False):
        try:
            WPFWindow.__init__(self, xaml_source, literal_string=literal_string)
            self.config = script.get_config()
            self.load_symbols()
            self.load_config()
        except Exception as e:
            forms.alert("Error initializing Window: {}".format(e))
            self.Close()
        
    def load_config(self):
        try:
            self.TxtQuantity.Text = str(self.config.get_option('quantity', '5'))
            self.TxtSpacing.Text = str(self.config.get_option('spacing', '600'))
            self.TxtOffsetGrout.Text = str(self.config.get_option('offset_grout', '30'))
            self.TxtOffsetVoid.Text = str(self.config.get_option('offset_void', '-30'))
            self.TxtOffsetTopLifter.Text = str(self.config.get_option('offset_top_lifter', '-30'))
            self.TxtOffsetEdgeLifter.Text = str(self.config.get_option('offset_edge_lifter', '0'))
            
            self.CmbEdgePosition.SelectedIndex = int(self.config.get_option('edge_pos', 1))
            self.CmbHostFace.SelectedIndex = int(self.config.get_option('host_face', 0))
            
            self.ChkGrout.IsChecked = bool(self.config.get_option('chk_grout', True))
            self.ChkVoid.IsChecked = bool(self.config.get_option('chk_void', True))
            self.ChkTopLifter.IsChecked = bool(self.config.get_option('chk_top_lifter', True))
            self.ChkEdgeLifter.IsChecked = bool(self.config.get_option('chk_edge_lifter', True))

            if self.CmbGrout.ItemsSource:
                sel_grout = self.config.get_option('sel_grout', '')
                for i, item in enumerate(self.CmbGrout.ItemsSource):
                    if item.Name == sel_grout:
                        self.CmbGrout.SelectedIndex = i
                        break
                        
            if self.CmbVoid.ItemsSource:
                sel_void = self.config.get_option('sel_void', '')
                for i, item in enumerate(self.CmbVoid.ItemsSource):
                    if item.Name == sel_void:
                        self.CmbVoid.SelectedIndex = i
                        break
                        
            if self.CmbTopLifter.ItemsSource:
                sel_top = self.config.get_option('sel_top', '')
                for i, item in enumerate(self.CmbTopLifter.ItemsSource):
                    if item.Name == sel_top:
                        self.CmbTopLifter.SelectedIndex = i
                        break
                        
            if self.CmbEdgeLifter.ItemsSource:
                sel_edge = self.config.get_option('sel_edge', '')
                for i, item in enumerate(self.CmbEdgeLifter.ItemsSource):
                    if item.Name == sel_edge:
                        self.CmbEdgeLifter.SelectedIndex = i
                        break
        except:
            pass

    def save_config(self):
        try:
            self.config.quantity = self.TxtQuantity.Text
            self.config.spacing = self.TxtSpacing.Text
            self.config.offset_grout = self.TxtOffsetGrout.Text
            self.config.offset_void = self.TxtOffsetVoid.Text
            self.config.offset_top_lifter = self.TxtOffsetTopLifter.Text
            self.config.offset_edge_lifter = self.TxtOffsetEdgeLifter.Text
            
            self.config.edge_pos = self.CmbEdgePosition.SelectedIndex
            self.config.host_face = self.CmbHostFace.SelectedIndex
            
            self.config.chk_grout = self.ChkGrout.IsChecked
            self.config.chk_void = self.ChkVoid.IsChecked
            self.config.chk_top_lifter = self.ChkTopLifter.IsChecked
            self.config.chk_edge_lifter = self.ChkEdgeLifter.IsChecked
            
            if self.CmbGrout.SelectedItem: self.config.sel_grout = self.CmbGrout.SelectedItem.Name
            if self.CmbVoid.SelectedItem: self.config.sel_void = self.CmbVoid.SelectedItem.Name
            if self.CmbTopLifter.SelectedItem: self.config.sel_top = self.CmbTopLifter.SelectedItem.Name
            if self.CmbEdgeLifter.SelectedItem: self.config.sel_edge = self.CmbEdgeLifter.SelectedItem.Name
            
            script.save_config()
        except:
            pass
        
    def load_symbols(self):
        symbols_grout = []
        symbols_void = []
        symbols_lifter = []
        
        collector = FilteredElementCollector(doc).OfClass(FamilySymbol).ToElements()
        
        for s in collector:
            try:
                fname = s.FamilyName.lower()
                item = SymbolItem(s)
                if "grout tube" in fname:
                    symbols_grout.append(item)
                elif "void tube" in fname:
                    symbols_void.append(item)
                elif "lifter" in fname or "anchor" in fname or "cau" in fname:
                    symbols_lifter.append(item)
            except:
                pass
                
        symbols_grout.sort(key=lambda x: x.Name)
        symbols_void.sort(key=lambda x: x.Name)
        symbols_lifter.sort(key=lambda x: x.Name)
                
        self.CmbGrout.ItemsSource = symbols_grout
        self.CmbVoid.ItemsSource = symbols_void
        self.CmbTopLifter.ItemsSource = symbols_lifter
        self.CmbEdgeLifter.ItemsSource = symbols_lifter

    def log_status(self, msg):
        self.StatusText.Text = msg

    def btn_run_click(self, sender, e):
        grout_item = self.CmbGrout.SelectedItem
        void_item = self.CmbVoid.SelectedItem
        top_lifter_item = self.CmbTopLifter.SelectedItem
        edge_lifter_item = self.CmbEdgeLifter.SelectedItem
        
        do_grout = self.ChkGrout.IsChecked and grout_item
        do_void = self.ChkVoid.IsChecked and void_item
        do_top_lifter = self.ChkTopLifter.IsChecked and top_lifter_item
        do_edge_lifter = self.ChkEdgeLifter.IsChecked and edge_lifter_item
        
        if not do_grout and not do_void and not do_top_lifter and not do_edge_lifter:
            forms.alert("Please select at least one family!")
            return
            
        self.save_config()
        
        try:
            qty = int(self.TxtQuantity.Text)
            spacing_ft = mm_to_ft(float(self.TxtSpacing.Text))
            if qty < 2 and (do_grout or do_void):
                forms.alert("Quantity must be >= 2")
                return
        except:
            forms.alert("Invalid Quantity or Spacing")
            return
            
        try:
            offset_grout_ft = mm_to_ft(float(self.TxtOffsetGrout.Text))
            offset_void_ft = mm_to_ft(float(self.TxtOffsetVoid.Text))
            offset_top_lifter_ft = mm_to_ft(float(self.TxtOffsetTopLifter.Text))
            offset_edge_lifter_ft = mm_to_ft(float(self.TxtOffsetEdgeLifter.Text))
        except:
            offset_grout_ft = 0.0
            offset_void_ft = 0.0
            offset_top_lifter_ft = 0.0
            offset_edge_lifter_ft = 0.0
            
        host_mode = self.CmbHostFace.SelectedIndex # 0: Front, 1: Edge/Top/Bottom
        edge_pos_mode = self.CmbEdgePosition.SelectedIndex # 0: Left, 1: Right, 2: Both
        
        self.Hide()
        count_grout = 0
        count_void = 0
        count_lifter = 0
        
        with revit.TransactionGroup("Auto Place Tubes & Lifters"):
            try:
                while True:
                    r = uidoc.Selection.PickObject(ObjectType.Element, WallSelectionFilter(), "Choose Wall (ESC to exit)")
                    wall = doc.GetElement(r.ElementId)
                    
                    line = wall.Location.Curve
                    dir = line.Direction
                    p0 = line.GetEndPoint(0)
                    p1 = line.GetEndPoint(1)
                    length = p0.DistanceTo(p1)
                    
                    # Calculate centroids
                    geom_opt = Options()
                    geom_opt.ComputeReferences = True
                    geom_elem = wall.get_Geometry(geom_opt)
                    
                    main_solid = None
                    max_vol = -1
                    for g in geom_elem:
                        if isinstance(g, Solid) and g.Volume > max_vol:
                            max_vol = g.Volume
                            main_solid = g
                            
                    if not main_solid:
                        forms.alert("Cannot get solid geometry from wall")
                        continue
                        
                    centroid = get_centroid(main_solid)
                    
                    bbox = wall.get_BoundingBox(None)
                    bottom_z = bbox.Min.Z
                    top_z = bbox.Max.Z
                    height = top_z - bottom_z
                    
                    total_spacing = spacing_ft * (qty - 1)
                    start_d = (length - total_spacing) / 2.0
                    
                    ref_face = None
                    if host_mode == 0:
                        ref_face = HostObjectUtils.GetSideFaces(wall, ShellLayerType.Interior)[0]
                    else:
                        for g in geom_elem:
                            if isinstance(g, Solid) and g.Faces.Size > 0:
                                exterior_face_ref = HostObjectUtils.GetSideFaces(wall, ShellLayerType.Interior)[0]
                                exterior_face = doc.GetElement(exterior_face_ref.ElementId).GetGeometryObjectFromReference(exterior_face_ref)
                                if exterior_face:
                                    normal = exterior_face.FaceNormal
                                    up_dir = XYZ(0,0,1)
                                    edge_dir = normal.CrossProduct(up_dir)
                                    match_face = get_largest_face(g, edge_dir)
                                    if match_face:
                                        ref_face = match_face.Reference
                                        break
                        if not ref_face:
                            forms.alert("Could not find edge face")
                            continue
                    
                    with revit.Transaction("Place This Wall"):
                        # 1. Grout and Void Tubes
                        if do_grout or do_void:
                            for i in range(qty):
                                dist = start_d + i * spacing_ft
                                base_pt = p0 + dir * dist
                                
                                if do_grout:
                                    if not grout_item.fs.IsActive: grout_item.fs.Activate()
                                    pt_grout = XYZ(base_pt.X, base_pt.Y, bottom_z + offset_grout_ft)
                                    ref_dir = XYZ(0,0,1) if host_mode == 0 else dir
                                    inst = doc.Create.NewFamilyInstance(ref_face, pt_grout, ref_dir, grout_item.fs)
                                    count_grout += 1
                                    
                                if do_void:
                                    if not void_item.fs.IsActive: void_item.fs.Activate()
                                    pt_void = XYZ(base_pt.X, base_pt.Y, top_z + offset_void_ft)
                                    ref_dir = XYZ(0,0,-1) if host_mode == 0 else dir
                                    inst = doc.Create.NewFamilyInstance(ref_face, pt_void, ref_dir, void_item.fs)
                                    count_void += 1
                        
                        # 2. Top Lifters
                        if do_top_lifter:
                            if not top_lifter_item.fs.IsActive: top_lifter_item.fs.Activate()
                            # 2 lifters, at distance L/4 from centroid
                            # Find point on the line corresponding to centroid
                            
                            # Projection of centroid onto line
                            v_c = centroid - p0
                            t = v_c.DotProduct(dir)
                            pt_c_line = p0 + dir * t
                            
                            pt_left = pt_c_line - dir * (length / 4.0)
                            pt_right = pt_c_line + dir * (length / 4.0)
                            
                            pt_left_z = XYZ(pt_left.X, pt_left.Y, top_z + offset_top_lifter_ft)
                            pt_right_z = XYZ(pt_right.X, pt_right.Y, top_z + offset_top_lifter_ft)
                            
                            ref_dir = XYZ(0,0,-1) if host_mode == 0 else dir
                            doc.Create.NewFamilyInstance(ref_face, pt_left_z, ref_dir, top_lifter_item.fs)
                            ref_dir = XYZ(0,0,-1) if host_mode == 0 else dir
                            doc.Create.NewFamilyInstance(ref_face, pt_right_z, ref_dir, top_lifter_item.fs)
                            count_lifter += 2
                            
                        # 3. Edge Lifters
                        if do_edge_lifter:
                            if not edge_lifter_item.fs.IsActive: edge_lifter_item.fs.Activate()
                            
                            # Centroid Z, distance H/4 up and down
                            target_z1 = centroid.Z + (height / 4.0)
                            target_z2 = centroid.Z - (height / 4.0)
                            
                            if edge_pos_mode in [0, 2]: # Left or Both
                                pt_edge_left_1 = XYZ(p0.X, p0.Y, target_z1) + dir * offset_edge_lifter_ft
                                pt_edge_left_2 = XYZ(p0.X, p0.Y, target_z2) + dir * offset_edge_lifter_ft
                                ref_dir = dir if host_mode == 0 else dir
                                doc.Create.NewFamilyInstance(ref_face, pt_edge_left_1, ref_dir, edge_lifter_item.fs)
                                doc.Create.NewFamilyInstance(ref_face, pt_edge_left_2, ref_dir, edge_lifter_item.fs)
                                count_lifter += 2
                                
                            if edge_pos_mode in [1, 2]: # Right or Both
                                pt_edge_right_1 = XYZ(p1.X, p1.Y, target_z1) - dir * offset_edge_lifter_ft
                                pt_edge_right_2 = XYZ(p1.X, p1.Y, target_z2) - dir * offset_edge_lifter_ft
                                ref_dir = -dir if host_mode == 0 else dir
                                doc.Create.NewFamilyInstance(ref_face, pt_edge_right_1, ref_dir, edge_lifter_item.fs)
                                doc.Create.NewFamilyInstance(ref_face, pt_edge_right_2, ref_dir, edge_lifter_item.fs)
                                count_lifter += 2
                                
            except OperationCanceledException:
                pass
            except Exception as e:
                forms.alert("Error: {}".format(e))
                
        self.Show()
        self.log_status("Placed ({} Grout, {} Void, {} Lifter)\nReady".format(count_grout, count_void, count_lifter))

    def btn_close_click(self, sender, e):
        self.Close()


if __name__ == '__main__':
    ui_path = os.path.join(os.path.dirname(__file__), 'ui.xaml')
    current_dir = os.path.dirname(__file__)
    while current_dir and not current_dir.lower().endswith('.extension'):
        parent_dir = os.path.dirname(current_dir)
        if parent_dir == current_dir: break
        current_dir = parent_dir
        
    with codecs.open(ui_path, 'r', 'utf-8') as f:
        xaml_str = f.read()
        
    xaml_str = xaml_str.replace('%EXTENSION_PATH%', current_dir)
    
    try:
        win = AutoPlaceTubesWindow(xaml_str, literal_string=True)
        if hasattr(win, 'config'):
            win.ShowDialog()
    except Exception as ex:
        import traceback
        forms.alert("Main Error: {}\n{}".format(ex, traceback.format_exc()))