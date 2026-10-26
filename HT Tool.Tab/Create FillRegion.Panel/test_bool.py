import clr
clr.AddReference('RevitAPI')
from Autodesk.Revit.DB import BooleanOperationsUtils
print(dir(BooleanOperationsUtils))
