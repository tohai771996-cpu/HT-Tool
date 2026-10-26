import clr
clr.AddReference('RevitAPI')
from Autodesk.Revit.DB import BuiltInCategory
print(int(BuiltInCategory.OST_StructuralColumns))
