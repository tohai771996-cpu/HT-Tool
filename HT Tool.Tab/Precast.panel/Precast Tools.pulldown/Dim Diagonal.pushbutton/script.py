# -*- coding: utf-8 -*-
import clr
import sys
import traceback

clr.AddReference('RevitAPI')
clr.AddReference('RevitAPIUI')

from Autodesk.Revit.DB import *
from Autodesk.Revit.UI.Selection import ObjectType
from Autodesk.Revit.Exceptions import OperationCanceledException

from pyrevit import revit, script, forms

doc = revit.doc
uidoc = revit.uidoc

def create_diagonal_dim():
    try:
        # Ask user to pick two points
        pt1 = uidoc.Selection.PickPoint("Pick first corner")
        pt2 = uidoc.Selection.PickPoint("Pick second corner")
        
        # Check if points are too close
        if pt1.DistanceTo(pt2) < 0.01:
            forms.alert("Hai điểm quá gần nhau!")
            return
            
        with revit.Transaction("Dim Diagonal"):
            view = doc.ActiveView
            
            # Create the dimension line geometry
            line_geom = Line.CreateBound(pt1, pt2)
            
            # Create two microscopic Detail Lines (1mm long) at the picked points to host the dimension
            # Minimum line length in Revit is ~0.0026 feet. We use 0.003 feet (~0.9 mm).
            # The offset MUST be on the view's plane, so we use the view's RightDirection.
            tiny_offset = view.RightDirection * 0.003
            line1 = Line.CreateBound(pt1, pt1 + tiny_offset)
            line2 = Line.CreateBound(pt2, pt2 + tiny_offset)
            
            dt1 = doc.Create.NewDetailCurve(view, line1)
            dt2 = doc.Create.NewDetailCurve(view, line2)
            
            # Get endpoint references from these microscopic lines
            ref1 = dt1.GeometryCurve.GetEndPointReference(0)
            ref2 = dt2.GeometryCurve.GetEndPointReference(0)
            
            ref_array = ReferenceArray()
            ref_array.Append(ref1)
            ref_array.Append(ref2)
            
            # Create the dimension
            dim = doc.Create.NewDimension(view, line_geom, ref_array)
            
    except OperationCanceledException:
        pass
    except Exception as e:
        forms.alert(traceback.format_exc())

if __name__ == '__main__':
    create_diagonal_dim()
