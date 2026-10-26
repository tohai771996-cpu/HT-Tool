# -*- coding: utf-8 -*-

class ShapeInfo(object):
    def __init__(self, id, name, requires_a, requires_b, requires_c):
        self.Id = id
        self.Name = name
        self.RequiresA = requires_a
        self.RequiresB = requires_b
        self.RequiresC = requires_c

class LineStyleWrapper(object):
    def __init__(self, gs):
        self.GraphicsStyle = gs
        self.Name = gs.Name

class Rebar2DDrawerVM(object):
    def __init__(self, line_styles):
        self._Shapes = [
            ShapeInfo(0, "Straight (Shape 00)", True, False, False),
            ShapeInfo(1, "L-Shape (Shape 11)", True, True, False),
            ShapeInfo(2, "U-Shape (Shape 21)", True, True, True),
            ShapeInfo(3, "Rectangular Stirrup", True, True, False),
            ShapeInfo(4, "Z-Shape", True, True, True)
        ]
        self._SelectedShape = self._Shapes[0]
        
        self._LineStyles = line_styles
        self._SelectedLineStyle = line_styles[0] if line_styles else None
        
        self._DimA = 1000.0
        self._DimB = 500.0
        self._DimC = 500.0
        self._DimR = 30.0

    @property
    def Shapes(self): return self._Shapes

    @property
    def LineStyles(self): return self._LineStyles

    @property
    def SelectedShape(self): return self._SelectedShape
    @SelectedShape.setter
    def SelectedShape(self, value):
        self._SelectedShape = value

    @property
    def SelectedLineStyle(self): return self._SelectedLineStyle
    @SelectedLineStyle.setter
    def SelectedLineStyle(self, value):
        self._SelectedLineStyle = value

    @property
    def DimA(self): return self._DimA
    @DimA.setter
    def DimA(self, value):
        try: self._DimA = float(value)
        except: pass

    @property
    def DimB(self): return self._DimB
    @DimB.setter
    def DimB(self, value):
        try: self._DimB = float(value)
        except: pass

    @property
    def DimC(self): return self._DimC
    @DimC.setter
    def DimC(self, value):
        try: self._DimC = float(value)
        except: pass

    @property
    def DimR(self): return self._DimR
    @DimR.setter
    def DimR(self, value):
        try: self._DimR = float(value)
        except: pass
