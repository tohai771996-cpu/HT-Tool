# -*- coding: utf-8 -*-
import clr
import math
import sys
import os
clr.AddReference('RevitAPI')
from Autodesk.Revit.DB import *
from pyrevit import revit, forms

doc = revit.doc
uidoc = revit.uidoc
view = doc.ActiveView

def is_hidden_style(doc, style_id):
    if not style_id or style_id == ElementId.InvalidElementId:
        return False
    style = doc.GetElement(style_id)
    if not style: return False
    
    cat = style.GraphicsStyleCategory
    if cat:
        name = cat.Name.lower()
        if "hidden" in name or "khuất" in name or "đứt" in name:
            return True
            
        if cat.Id.IntegerValue in [int(BuiltInCategory.OST_HiddenLines), int(BuiltInCategory.OST_FloorsHiddenLines)]:
            return True
            
    return False

def project_curve_to_plane(curve, z_elevation):
    if isinstance(curve, Line):
        p1 = curve.GetEndPoint(0)
        p2 = curve.GetEndPoint(1)
        p1_proj = XYZ(p1.X, p1.Y, z_elevation)
        p2_proj = XYZ(p2.X, p2.Y, z_elevation)
        if p1_proj.DistanceTo(p2_proj) > 0.01: 
            return Line.CreateBound(p1_proj, p2_proj)
    elif isinstance(curve, Arc):
        p1 = curve.GetEndPoint(0)
        p2 = curve.GetEndPoint(1)
        pm = curve.Evaluate(0.5, True)
        
        p1_proj = XYZ(p1.X, p1.Y, z_elevation)
        p2_proj = XYZ(p2.X, p2.Y, z_elevation)
        pm_proj = XYZ(pm.X, pm.Y, z_elevation)
        
        try:
            return Arc.Create(p1_proj, p2_proj, pm_proj)
        except:
            if p1_proj.DistanceTo(p2_proj) > 0.01:
                return Line.CreateBound(p1_proj, p2_proj)
    return None

def get_curve_key(curve):
    p1 = curve.GetEndPoint(0)
    p2 = curve.GetEndPoint(1)
    pm = curve.Evaluate(0.5, True)
    if p1.X > p2.X or (abs(p1.X - p2.X) < 1e-5 and p1.Y > p2.Y):
        p1, p2 = p2, p1
    return "{:.3f}_{:.3f}_{:.3f}_{:.3f}_{:.3f}_{:.3f}".format(p1.X, p1.Y, p2.X, p2.Y, pm.X, pm.Y)

def extract_solid_curves(geom_element, z_elevation):
    curves = []
    if not geom_element: return curves
    
    for geom_obj in geom_element:
        if isinstance(geom_obj, Solid) and geom_obj.Volume > 0:
            for edge in geom_obj.Edges:
                if is_hidden_style(doc, edge.GraphicsStyleId):
                    continue
                c = edge.AsCurve()
                proj_c = project_curve_to_plane(c, z_elevation)
                if proj_c: curves.append(proj_c)
                
        elif isinstance(geom_obj, Curve):
            if is_hidden_style(doc, geom_obj.GraphicsStyleId):
                continue
            proj_c = project_curve_to_plane(geom_obj, z_elevation)
            if proj_c: curves.append(proj_c)
            
        elif isinstance(geom_obj, GeometryInstance):
            inst_geom = geom_obj.GetInstanceGeometry()
            curves.extend(extract_solid_curves(inst_geom, z_elevation))
            
    return curves

def get_all_line_styles(doc):
    line_styles = []
    lines_cat = doc.Settings.Categories.get_Item(BuiltInCategory.OST_Lines)
    if lines_cat:
        for subcat in lines_cat.SubCategories:
            gs = subcat.GetGraphicsStyle(GraphicsStyleType.Projection)
            if gs:
                # Tránh lặp import
                from draw_slab_view import LineStyleWrapper
                line_styles.append(LineStyleWrapper(subcat.Name, gs))
    return line_styles

def main():
    if view.ViewType not in [ViewType.FloorPlan, ViewType.EngineeringPlan, ViewType.CeilingPlan, ViewType.AreaPlan]:
        forms.alert(u"Vui lòng chạy công cụ này trên mặt bằng (Plan View).", exitscript=True)

    sel_ids = uidoc.Selection.GetElementIds()
    floors = []
    for eid in sel_ids:
        el = doc.GetElement(eid)
        if isinstance(el, Floor):
            floors.append(el)
            
    if not floors:
        forms.alert(u"Vui lòng quét chọn Sàn (Floor) trước khi chạy công cụ!", exitscript=True)

    # Lấy danh sách Line Style
    shared_ui_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'shared_ui')
    if shared_ui_path not in sys.path:
        sys.path.append(shared_ui_path)
        
    from draw_slab_view import DrawSlabView
    line_styles = get_all_line_styles(doc)
    
    if not line_styles:
        forms.alert(u"Không tìm thấy Line Style nào trong dự án.", exitscript=True)
        
    ui = DrawSlabView(os.path.join(shared_ui_path, 'draw_slab_ui.xaml'), len(floors), line_styles)
    ui.ShowDialog()
    
    if not ui.is_accepted:
        return
        
    target_graphics_style = ui.selected_graphics_style

    opt = Options()
    opt.View = view
    opt.ComputeReferences = True
    
    z_elevation = view.Origin.Z
    if view.SketchPlane:
        z_elevation = view.SketchPlane.GetPlane().Origin.Z

    all_proj_curves = []
    for floor in floors:
        geom = floor.get_Geometry(opt)
        curves = extract_solid_curves(geom, z_elevation)
        all_proj_curves.extend(curves)
        
    unique_curves = []
    seen = set()
    for c in all_proj_curves:
        key = get_curve_key(c)
        if key not in seen:
            seen.add(key)
            unique_curves.append(c)

    if not unique_curves:
        forms.alert(u"Không trích xuất được nét Solid nào từ Sàn đang chọn.")
        return

    with revit.Transaction("Draw Floor Solid Edges"):
        if not view.SketchPlane:
            try:
                plane = Plane.CreateByNormalAndOrigin(XYZ.BasisZ, XYZ(0, 0, z_elevation))
                sp = SketchPlane.Create(doc, plane)
                view.SketchPlane = sp
            except:
                pass
                
        count = 0
        for c in unique_curves:
            try:
                detail_curve = doc.Create.NewDetailCurve(view, c)
                if target_graphics_style:
                    detail_curve.LineStyle = target_graphics_style
                count += 1
            except:
                pass
                
    forms.toast(u"Đã vẽ thành công {} nét Solid 2D từ biên dạng sàn.".format(count), title=u"Thành công")

if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        import traceback
        forms.alert(u"Fatal Error:\n" + traceback.format_exc())