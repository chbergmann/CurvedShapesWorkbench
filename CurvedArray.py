# -*- coding: utf-8 -*-
from PySide.QtCore import QT_TRANSLATE_NOOP

__title__ = "CurvedArray"
__author__ = "Christian Bergmann"
__license__ = "LGPL 2.1"
__doc__ = QT_TRANSLATE_NOOP("CurvedArray", "Creates an array and resizes the items in the bounds of curves in the XY, XZ or YZ plane. Select the profile first, then the bounding curves. (experimental) Further selected profiles, lying in planes parallel to the first one, are blended along the array.")

import os
import FreeCAD
from FreeCAD import Vector
import Part
import CompoundTools.Explode
import CurvedShapes
from ProfileBlending import EXPERIMENTAL, ProfileError, PROFILE_BLENDS, Blend, exactCurves, alignCurves, sameStructure, flattenPoints, unflattenPoints, profileWires
if FreeCAD.GuiUp:
    import FreeCADGui


epsilon = CurvedShapes.epsilon
translate = FreeCAD.Qt.translate

PROFILE_BLEND_TIP = QT_TRANSLATE_NOOP("App::Property", "(experimental) How the shape changes from profile to profile. smooth: smooth curves through all profiles (with two profiles: linear). linear: straight from one profile to the next. tangent: like smooth, but the shape does not change at the first and last profile, so the surface continues a part with that profile tangentially")

class CurvedArray:
    def __init__(self, 
                 obj,
                 base = None,
                 hullcurves=[], 
                 axis=Vector(0.0,0.0,0.0), 
                 items=2, 
                 Positions = [],
                 OffsetStart=0, OffsetEnd=0, 
                 Twist=0.0, 
                 Surface=True, 
                 Solid = False,
                 Distribution = 'linear',
                 DistributionReverse = False,
                 extract=False,
                 Twists = [],
                 LoftMaxDegree=5,
                 MaxLoftSize=16,
                 KeepBase='None',
                 PreserveAspectRatio=False,
                 Profiles=[],
                 ProfilePositions=[],
                 ProfileBlend='smooth',
                 InterpolationPoints=128):
        CurvedShapes.addObjectProperty(obj, "App::PropertyLink", "Base", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "The object to make an array from")).Base = base
        CurvedShapes.addObjectProperty(obj, "App::PropertyLinkList", "Hullcurves", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "Bounding curves. Use a single curve with PreserveAspectRatio to scale the Base shape uniformly.")).Hullcurves = hullcurves
        CurvedShapes.addObjectProperty(obj, "App::PropertyVector", "Axis", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "Direction axis")).Axis = axis
        CurvedShapes.addObjectProperty(obj, "App::PropertyQuantity", "Items", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "Nr. of array items")).Items = items
        CurvedShapes.addObjectProperty(obj, "App::PropertyFloatList", "Positions", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "Positions for ribs (as floats from 0.0 to 1.0) -- overrides Items")).Positions = Positions
        CurvedShapes.addObjectProperty(obj, "App::PropertyFloat", "OffsetStart", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "Offset of the first part in Axis direction")).OffsetStart = OffsetStart
        CurvedShapes.addObjectProperty(obj, "App::PropertyFloat", "OffsetEnd", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "Offset of the last part from the end in opposite Axis direction")).OffsetEnd = OffsetEnd
        CurvedShapes.addObjectProperty(obj, "App::PropertyFloat", "Twist", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "Rotate around Axis in degrees")).Twist = Twist
        CurvedShapes.addObjectProperty(obj, "App::PropertyFloatList", "Twists", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "Rotate around Axis in degrees for each item -- overrides Twist")).Twists = Twists
        CurvedShapes.addObjectProperty(obj, "App::PropertyEnumeration", "KeepBase", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "Include the base shape unmodified and where"))
        CurvedShapes.addObjectProperty(obj, "App::PropertyBool", "Surface", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "Make a surface")).Surface = Surface
        CurvedShapes.addObjectProperty(obj, "App::PropertyBool", "Solid", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "Make a solid")).Solid = Solid
        CurvedShapes.addObjectProperty(obj, "App::PropertyEnumeration", "Distribution", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "Algorithm for distance between elements"))
        CurvedShapes.addObjectProperty(obj, "App::PropertyBool", "DistributionReverse", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "Reverses direction of Distribution algorithm")).DistributionReverse = DistributionReverse
        CurvedShapes.addObjectProperty(obj, "App::PropertyInteger", "LoftMaxDegree", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "Max Degree for Surface or Solid")).LoftMaxDegree = LoftMaxDegree
        CurvedShapes.addObjectProperty(obj, "App::PropertyInteger", "MaxLoftSize", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "Max Size of a Loft in Segments.")).MaxLoftSize = MaxLoftSize
        CurvedShapes.addObjectProperty(obj, "App::PropertyBool", "PreserveAspectRatio", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "Scale the Base shape uniformly based on the single Hullcurve, preserving its aspect ratio. Requires exactly one Hullcurve.")).PreserveAspectRatio = PreserveAspectRatio
        obj.Distribution = ['linear', 'parabolic', 'x³', 'sinusoidal', 'asinusoidal', 'elliptic']
        obj.Distribution = Distribution
        obj.KeepBase = ['None', 'First', 'Last']
        obj.KeepBase = KeepBase
        self.addProfileProperties(obj)
        obj.Profiles = Profiles
        obj.ProfilePositions = ProfilePositions
        obj.ProfileBlend = ProfileBlend
        obj.InterpolationPoints = InterpolationPoints
        self.extract = extract
        self.doScaleXYZ = []
        self.doScaleXYZsum = [False, False, False]
        obj.Proxy = self


    def addProfileProperties(self, obj):
        """Properties for blending several profiles"""
        CurvedShapes.addObjectProperty(obj, "App::PropertyLinkList", "Profiles", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "(experimental) Further profiles, e.g. a different tail section, in planes parallel to Base. Each one applies where it is placed along Axis, the items in between are blended. A profile at two positions keeps its shape between them"), init_val=[])
        CurvedShapes.addObjectProperty(obj, "App::PropertyFloatList", "ProfilePositions", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "(experimental) Position of every profile: Base first, then Profiles, on the same scale as Positions (0.0 = first, 1.0 = last item). Empty: taken from where the profiles are placed along Axis, the Report view shows them"), init_val=[])
        CurvedShapes.addObjectProperty(obj, "App::PropertyEnumeration", "ProfileBlend", "CurvedArray", PROFILE_BLEND_TIP, init_val=list(PROFILE_BLENDS))
        CurvedShapes.addObjectProperty(obj, "App::PropertyInteger", "InterpolationPoints", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "(experimental) Only for profiles that cannot be blended edge by edge (e.g. a circle and a rounded rectangle): they are resampled with this number of points around each profile (at most 2000). More points follow the profiles more closely"), init_val=128)


    def makeRibs(self, obj):
        pl = obj.Placement
        ribs = []
        curvebox = FreeCAD.BoundBox(float("-inf"), float("-inf"), float("-inf"), float("inf"), float("inf"), float("inf"))

        for n in range(0, len(obj.Hullcurves)):
            cbbx = obj.Hullcurves[n].Shape.BoundBox
            if self.doScaleXYZ[n][0]:
                if cbbx.XMin > curvebox.XMin: curvebox.XMin = cbbx.XMin
                if cbbx.XMax < curvebox.XMax: curvebox.XMax = cbbx.XMax
            if self.doScaleXYZ[n][1]:
                if cbbx.YMin > curvebox.YMin: curvebox.YMin = cbbx.YMin
                if cbbx.YMax < curvebox.YMax: curvebox.YMax = cbbx.YMax
            if self.doScaleXYZ[n][2]:
                if cbbx.ZMin > curvebox.ZMin: curvebox.ZMin = cbbx.ZMin
                if cbbx.ZMax < curvebox.ZMax: curvebox.ZMax = cbbx.ZMax

        if curvebox.XMin == float("-inf"): 
            curvebox.XMin = obj.Hullcurves[0].Shape.BoundBox.XMin
        if curvebox.XMax == float("inf"): 
            curvebox.XMax = obj.Hullcurves[0].Shape.BoundBox.XMax
        if curvebox.YMin == float("-inf"): 
            curvebox.YMin = obj.Hullcurves[0].Shape.BoundBox.YMin
        if curvebox.YMax == float("inf"): 
            curvebox.YMax = obj.Hullcurves[0].Shape.BoundBox.YMax
        if curvebox.ZMin == float("-inf"): 
            curvebox.ZMin = obj.Hullcurves[0].Shape.BoundBox.ZMin
        if curvebox.ZMax == float("inf"): 
            curvebox.ZMax = obj.Hullcurves[0].Shape.BoundBox.ZMax

        areavec = Vector(curvebox.XLength, curvebox.YLength, curvebox.ZLength)
        deltavec = areavec.scale(obj.Axis.x, obj.Axis.y ,obj.Axis.z) - (obj.OffsetStart + obj.OffsetEnd) * obj.Axis
        sections = int(obj.Items)
        startvec = Vector(curvebox.XMin, curvebox.YMin, curvebox.ZMin)
        if obj.Axis.x < 0: startvec.x = curvebox.XMax
        if obj.Axis.y < 0: startvec.y = curvebox.YMax
        if obj.Axis.z < 0: startvec.z = curvebox.ZMax
        pos0 = startvec + (obj.OffsetStart * obj.Axis)

        blend = None
        if profileObjects(obj)[1:]:
            try:
                blend = SectionBlend(obj, profileObjects(obj), pos0, deltavec, self.doScaleXYZsum)
            except ProfileError as ex:
                FreeCAD.Console.PrintError(str(ex) + "\n")
                obj.Shape = Part.Shape()
                obj.Placement = pl
                return

        if (not hasattr(obj,"Positions") or len(obj.Positions) == 0):
            for x in range(0, sections):
                d = 0.0
                if sections > 1:
                    d = CurvedShapes.distribute(x / (sections - 1), obj.Distribution, obj.DistributionReverse)

                    posvec = pos0 + (deltavec * d)
                else:
                    posvec = pos0

                rib = self.makeRibRotate(obj, posvec, x, d, ribs, blend.shapeAt(d) if blend else None)
        else:
            x = 0
            for p in obj.Positions:
                posvec = pos0 + (deltavec * p) 

                rib = self.makeRibRotate(obj, posvec, x, x / len(obj.Positions), ribs, blend.shapeAt(p) if blend else None)
                x = x + 1

        if (obj.KeepBase == 'First'):
            ribs[0] = (blend.first if blend else obj.Base.Shape).copy()
        elif (obj.KeepBase == 'Last'):
            ribs[-1] = (blend.last if blend else obj.Base.Shape).copy()
        
        if (obj.Surface or obj.Solid) and obj.Items > 1:
            obj.Shape = CurvedShapes.makeSurfaceSolid(ribs, obj.Solid, maxDegree=obj.LoftMaxDegree, maxLoftSize=obj.MaxLoftSize)
        else:
            obj.Shape = Part.makeCompound(ribs)

        obj.Placement = pl

        if self.extract:
            CompoundTools.Explode.explodeCompound(obj)
            obj.ViewObject.hide()


    def makeRibRotate(self, obj, posvec, x, d, ribs, shape=None):
        dolly = self.makeRib(obj, posvec, shape)
        if dolly:
            if x < len(obj.Twists):
                dolly = dolly.rotate(dolly.BoundBox.Center, obj.Axis, obj.Twists[x])
            elif not obj.Twist == 0:
                dolly = dolly.rotate(dolly.BoundBox.Center, obj.Axis, obj.Twist * d)

            ribs.append(dolly)


    def makeRib(self, obj, posvec, shape=None):
        """shape: the profile of this item (blended from several profiles), else Base"""
        box = None
        if shape is None:
            shape = obj.Base.Shape
        else:
            box = tightBox(shape)   # a blended B-spline's BoundBox can be much larger than the curve
        bbox = CurvedShapes.boundbox_from_intersect(obj.Hullcurves, posvec, obj.Axis, self.doScaleXYZ, False)
        if not bbox:
            return None

        #box = Part.makeBox(max(bbox.XLength, 0.1), max(bbox.YLength, 0.1), max(bbox.ZLength, 0.1))
        #box.Placement.Base.x = bbox.XMin
        #box.Placement.Base.y = bbox.YMin
        #box.Placement.Base.z = bbox.ZMin
        #Part.show(box)

        doScaleXYZ = self.doScaleXYZsum
        if hasattr(obj, 'PreserveAspectRatio') and obj.PreserveAspectRatio and len(obj.Hullcurves) == 1:
            bbox, doScaleXYZ = self._applyAspectRatio(obj, bbox, list(self.doScaleXYZsum), box)

        return CurvedShapes.scaleByBoundbox(shape, bbox, doScaleXYZ, copy=True, basebbox=box)


    def _applyAspectRatio(self, obj, bbox, doScaleXYZ, basebbox=None):
        if basebbox is None:
            basebbox = obj.Base.Shape.BoundBox
        ax = obj.Axis

        axabs = [abs(ax.x), abs(ax.y), abs(ax.z)]
        sorted_abs = sorted(axabs, reverse=True)
        if sorted_abs[0] - sorted_abs[1] < 0.1:
            FreeCAD.Console.PrintWarning(translate("Curved Shapes", "PreserveAspectRatio: Axis is not clearly aligned with a coordinate axis — aspect ratio adjustment skipped.\n"))
            return bbox, doScaleXYZ
        primary = axabs.index(max(axabs))
        cross_axes = [i for i in range(3) if i != primary]

        constrained = [i for i in cross_axes if doScaleXYZ[i]]
        unconstrained = [i for i in cross_axes if not doScaleXYZ[i]]

        if len(constrained) != 1 or len(unconstrained) != 1:
            return bbox, doScaleXYZ

        c = constrained[0]
        u = unconstrained[0]

        base_lengths = [basebbox.XLength, basebbox.YLength, basebbox.ZLength]
        bbox_lengths = [bbox.XLength, bbox.YLength, bbox.ZLength]

        if base_lengths[c] <= epsilon:
            return bbox, doScaleXYZ

        scale_factor = bbox_lengths[c] / base_lengths[c]

        base_mins = [basebbox.XMin, basebbox.YMin, basebbox.ZMin]
        base_maxs = [basebbox.XMax, basebbox.YMax, basebbox.ZMax]
        mins = [bbox.XMin, bbox.YMin, bbox.ZMin]
        maxs = [bbox.XMax, bbox.YMax, bbox.ZMax]

        new_length = base_lengths[u] * scale_factor
        center = (base_mins[u] + base_maxs[u]) / 2
        mins[u] = center - new_length / 2
        maxs[u] = center + new_length / 2
        doScaleXYZ[u] = True

        return FreeCAD.BoundBox(mins[0], mins[1], mins[2], maxs[0], maxs[1], maxs[2]), doScaleXYZ


    def execute(self, prop):
        if prop.Base and prop.Axis == Vector(0.0,0.0,0.0):
            prop.Axis = CurvedShapes.getNormal(prop.Base)
            return

        self.doScaleXYZ = []
        self.doScaleXYZsum = [False, False, False]
        sumbbox=None   #Define the variable other wise it causes error 
        for h in prop.Hullcurves:
            bbox = h.Shape.BoundBox
            if h == prop.Hullcurves[0]:
                sumbbox = bbox
            else:
                sumbbox.add(bbox)

            doScale = [False, False, False]

            if bbox.XLength > epsilon: 
                doScale[0] = True 

            if bbox.YLength > epsilon: 
                doScale[1] = True 

            if bbox.ZLength > epsilon: 
                doScale[2] = True 

            self.doScaleXYZ.append(doScale)

        if sumbbox:
            if sumbbox.XLength > epsilon: 
                self.doScaleXYZsum[0] = True 

            if sumbbox.YLength > epsilon: 
                self.doScaleXYZsum[1] = True 

            if sumbbox.ZLength > epsilon: 
                self.doScaleXYZsum[2] = True

        if hasattr(prop, 'PreserveAspectRatio') and prop.PreserveAspectRatio and len(prop.Hullcurves) != 1:
            FreeCAD.Console.PrintWarning(translate("Curved Shapes", "PreserveAspectRatio requires exactly one Hullcurve — ignored.\n"))

        if (hasattr(prop,"Positions") and len(prop.Positions) != 0) or (prop.Items and prop.Base and hasattr(prop.Base, "Shape") and len(prop.Hullcurves) > 0):
            self.makeRibs(prop)
            return


    def onDocumentRestored(self, fp):
        # tooltips of the experimental properties, saved before they were marked so
        for prop in ('Profiles', 'ProfilePositions', 'ProfileBlend', 'InterpolationPoints'):
            if hasattr(fp, prop):
                doc = fp.getDocumentationOfProperty(prop)
                if doc and not doc.startswith(EXPERIMENTAL):
                    fp.setDocumentationOfProperty(prop, EXPERIMENTAL + doc)


    def onChanged(self, fp, prop):
        if not hasattr(fp, 'InterpolationPoints'):
            self.addProfileProperties(fp) # backwards compatibility - this upgrades older documents
        if not hasattr(fp, 'LoftMaxDegree'):
            CurvedShapes.addObjectProperty(fp, "App::PropertyInteger", "LoftMaxDegree", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "Max Degree for Surface or Solid"), init_val=5) # backwards compatibility - this upgrades older documents
        if not hasattr(fp, 'MaxLoftSize'):
            CurvedShapes.addObjectProperty(fp, "App::PropertyInteger", "MaxLoftSize", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "Max Size of a Loft in Segments."), init_val=-1) # backwards compatibility - this upgrades older documents
        if not hasattr(fp, 'KeepBase'):
            CurvedShapes.addObjectProperty(fp, "App::PropertyEnumeration", "KeepBase", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "Include the base shape unmodified and where"))
            fp.KeepBase = ['None', 'First', 'Last']
            fp.KeepBase = 'None'
        if not hasattr(fp, 'PreserveAspectRatio'):
            CurvedShapes.addObjectProperty(fp, "App::PropertyBool", "PreserveAspectRatio", "CurvedArray", QT_TRANSLATE_NOOP("App::Property", "Scale the Base shape uniformly based on the single Hullcurve, preserving its aspect ratio. Requires exactly one Hullcurve."), init_val=False)
           
        if "Positions" in prop and len(fp.Positions) != 0:
            setattr(fp,"Items",str(len(fp.Positions)))
            outOfBounds = False
            for p in fp.Positions:
                if (p < 0.0 or p > 1.0):
                    outOfBounds = True
                    break
            if outOfBounds:
                FreeCAD.Console.PrintWarning(translate("Curved Shapes", "Some positions are out of bounds, should all be between 0.0 and 1.0, inclusive\n"))

        if prop == "ProfilePositions" and any(p < 0.0 or p > 1.0 for p in fp.ProfilePositions):
            FreeCAD.Console.PrintWarning(translate("Curved Shapes", "CurvedArray: some ProfilePositions are out of bounds, should all be between 0.0 and 1.0, inclusive") + "\n")


def profileObjects(obj):
    """Base and the further profiles that have a shape"""
    profiles = [obj.Base] + list(getattr(obj, "Profiles", []))
    return [o for o in profiles if o is not None and o != obj and hasattr(o, "Shape") and not o.Shape.isNull()]


class SectionBlend:
    """Profiles blended along the array. Every profile is reduced to its shape across Axis: its bounding box becomes the
    unit square. The blended shape is put into the bounding box of Base where the hull curves scale it - so it is fitted
    to them like Base - and into the bounding box blended between the profiles where they do not."""
    def __init__(self, obj, profiles, pos0, deltavec, scaled):
        axis = obj.Axis
        size = [abs(axis.x), abs(axis.y), abs(axis.z)]
        self.primary = size.index(max(size))
        if sorted(size)[1] > 1e-6 * max(size):
            raise ProfileError(translate("Curved Shapes", "CurvedArray: several profiles need an Axis along X, Y or Z"))

        self.cross = [i for i in range(0, 3) if i != self.primary]
        self.scaled = [bool(scaled[i]) for i in self.cross]
        labels = [o.Label for o in profiles]
        shapes = [o.Shape for o in profiles]
        boxes = [tightBox(o.Shape) for o in profiles]
        # a profile not exactly across Axis (e.g. a tilted sketch) is used as seen along Axis
        self.depths = []
        for label, box in zip(labels, boxes):
            across = [boxLength(box, i) for i in self.cross]
            if min(across) < 1e-6 * max(max(across), epsilon):
                raise ProfileError(translate("Curved Shapes", "CurvedArray: profile %s has no width across Axis in one direction (%.2f x %.2f mm), e.g. a sketch lying along Axis. Profiles are cross-sections, like Base") % ((label,) + tuple(across)))
            depth = boxLength(box, self.primary)
            self.depths.append(depth if depth > 0.01 * max(across) else 0.0)

        base = boxes[0]
        self.level = boxMin(base, self.primary)
        self.baseBox = [(boxMin(base, i), boxLength(base, i)) for i in self.cross]
        self.positions, self.sources = profilePositions(obj, boxes, labels, self.primary, pos0, deltavec)

        order = sorted(range(0, len(profiles)), key=lambda k: self.positions[k])
        self.first = shapes[order[0]]
        self.last = shapes[order[-1]]
        self.labels = labels
        normalizers = [self.normalizer(box) for box in boxes]
        # in the directions the hull curves do not scale, size and place come from the profiles
        extents = [[v for i, ok in zip(self.cross, self.scaled) if not ok for v in (boxMin(box, i), boxLength(box, i))] for box in boxes]
        curves = [exactCurves(shape, normalize) for shape, normalize in zip(shapes, normalizers)]
        # edges in the order and direction of the edges of Base: sketches list them in any order
        curves = [curves[0]] + [alignCurves(curves[0], c) for c in curves[1:]]
        # a closed curve of one edge (circle, ellipse) starts anywhere: blending the poles of such curves that start at
        # different places distorts the shape
        startsElsewhere = lambda c: (curves[0] is not None and c is not None and len(curves[0]) == 1 and (c[0]['points'][0] - c[0]['points'][-1]).Length < 1e-6
                                     and (c[0]['points'][0] - curves[0][0]['points'][0]).Length > 0.05)
        self.exact = sameStructure([curves[k] for k in order]) and not any(startsElsewhere(c) for c in curves)
        self.points = min(max(int(obj.InterpolationPoints), 8), 2000)
        # why the profiles are resampled, for the Report view: the first profile that differs from Base
        self.differs = None
        if not self.exact:
            for k in range(1, len(curves)):
                if curves[0] is None or curves[k] is None or not sameStructure([curves[0], curves[k]]):
                    self.differs = (labels[k], 'edges')
                    break
                if startsElsewhere(curves[k]):
                    self.differs = (labels[k], 'start')
                    break
        if self.exact:
            # same edges in all profiles (e.g. copies of one sketch with other dimensions): blend the poles, exact
            self.curves = curves[0]
            values = [flattenPoints([p for c in profile for p in c['poles']], 1.0) + [w for c in profile for w in c['weights']] for profile in curves]
        else:
            # resample every profile with the same number of points, closed ones from the top in the middle, counterclockwise
            samples = [sampleProfile(shape, normalize, self.points, label) for shape, normalize, label in zip(shapes, normalizers, labels)]
            kinds = set(closed for closed, _ in samples)
            if len(kinds) > 1:
                closed = ", ".join(label for label, (c, _) in zip(labels, samples) if c)
                opened = ", ".join(label for label, (c, _) in zip(labels, samples) if not c)
                raise ProfileError(translate("Curved Shapes", "CurvedArray: open and closed profiles cannot be blended (closed: %s; open: %s)") % (closed, opened))
            self.closed = kinds.pop()
            values = [flattenPoints(points, 1.0) for _, points in samples]

        self.count = len(values[0])
        values = [v + e for v, e in zip(values, extents)]
        self.blend = Blend([self.positions[k] for k in order], [values[k] for k in order], obj.ProfileBlend != 'linear', obj.ProfileBlend == 'tangent')
        reportProfiles(obj, self)


    def normalizer(self, box):
        """Function mapping a point of a profile to (u, v, 0): its place in the profile's bounding box across Axis"""
        frames = [(boxMin(box, i), boxLength(box, i)) for i in self.cross]
        def normalize(point):
            c = [point.x, point.y, point.z]
            return Vector(*[(c[i] - m) / l if l > epsilon else 0.5 for i, (m, l) in zip(self.cross, frames)] + [0.0])
        return normalize


    def place(self, extents):
        """Function mapping (u, v, 0) back into space: into the box of Base where the hull curves scale, else into extents"""
        frames = []
        k = 0
        for (m, l), ok in zip(self.baseBox, self.scaled):
            if ok:
                frames.append((m, l))
            else:
                frames.append((extents[k], extents[k + 1]))
                k += 2
        def placed(point):
            c = [0.0, 0.0, 0.0]
            c[self.primary] = self.level
            for i, (m, l), value in zip(self.cross, frames, (point.x, point.y)):
                c[i] = m + value * l
            return Vector(*c)
        return placed


    def shapeAt(self, fraction):
        """The profile of the item at the fraction (0.0 = first, 1.0 = last item), in the plane of Base"""
        values = self.blend.at(fraction)
        place = self.place(values[self.count:])
        if self.exact:
            count = sum(len(c['poles']) for c in self.curves)
            weights = values[3 * count:self.count]
            edges = []
            i = 0
            for c in self.curves:
                n = len(c['poles'])
                bspline = Part.BSplineCurve()
                bspline.buildFromPolesMultsKnots([place(p) for p in unflattenPoints(values, 3 * i, n)], c['mults'], c['knots'], c['periodic'], c['degree'], weights[i:i + n], c['rational'])
                edges.append(bspline.toShape())
                i += n
            return profileWires(edges)

        points = [place(p) for p in unflattenPoints(values, 0, self.points)]
        bspline = Part.BSplineCurve()
        if self.closed:
            bspline.interpolate(Points=points, PeriodicFlag=True, Parameters=[k / self.points for k in range(0, self.points + 1)], Tolerance=1e-9)
        else:
            bspline.interpolate(Points=points, Parameters=[k / (self.points - 1) for k in range(0, self.points)], Tolerance=1e-9)
        return Part.Wire(bspline.toShape())


def tightBox(shape):
    """Bounding box touching the curves (BoundBox of a B-spline encloses its poles)"""
    try:
        return shape.optimalBoundingBox()
    except Exception:
        return shape.BoundBox


def boxMin(box, i):
    return (box.XMin, box.YMin, box.ZMin)[i]


def boxLength(box, i):
    return (box.XLength, box.YLength, box.ZLength)[i]


def profilePositions(obj, boxes, labels, primary, pos0, deltavec):
    """Where every profile applies (0.0 = first item, 1.0 = last item) and how that was found: from ProfilePositions,
    where the profile is placed along Axis, or (profiles sharing a position) the order of the profiles"""
    count = len(boxes)
    positions = list(obj.ProfilePositions)
    if positions and len(positions) != count:
        FreeCAD.Console.PrintWarning(translate("Curved Shapes", "CurvedArray: ProfilePositions has %d values for %d profiles (Base and Profiles), it is ignored") % (len(positions), count) + "\n")
        positions = []

    if positions:
        return [min(max(p, 0.0), 1.0) for p in positions], ['explicit'] * count

    length = [deltavec.x, deltavec.y, deltavec.z][primary]
    start = [pos0.x, pos0.y, pos0.z][primary]
    if abs(length) < epsilon:
        return [k / max(count - 1, 1) for k in range(0, count)], ['order'] * count

    located = [(boxMin(box, primary) + boxLength(box, primary) / 2 - start) / length for box in boxes]
    positions = [min(max(p, 0.0), 1.0) for p in located]
    sources = ['beyond' if abs(p - q) > 1e-9 else 'placed' for p, q in zip(positions, located)]
    if len(set(round(p, 6) for p in positions)) < count:
        FreeCAD.Console.PrintWarning(translate("Curved Shapes", "CurvedArray: some profiles share a position along Axis, they are spaced evenly in the order of Base and Profiles. Use ProfilePositions to place them") + "\n")
        return [k / (count - 1) for k in range(0, count)], ['order'] * count

    return positions, sources


def sampleProfile(shape, normalize, count, label):
    """(closed, points): count points of a profile in normalized coordinates, at equal distances along it in normalized
    coordinates - so profiles of the same shape in boxes of other proportions get the same points.
    Closed profile: counterclockwise, from the top in the middle. Open profile: from the end on the left (bottom)."""
    chains = Part.sortEdges([e for e in shape.Edges if e.Length > epsilon])
    if len(chains) != 1:
        raise ProfileError(translate("Curved Shapes", "CurvedArray: profile %s has %d separate curves (e.g. a hole). Profiles with holes can only be blended if all profiles have the same edges, e.g. copies of one sketch") % (label, len(chains)))

    wire = Part.Wire(chains[0])
    length = wire.Length
    dense = wire.discretize(Number=max(2000, 20 * count))
    gap = (dense[0] - dense[-1]).Length
    closed = gap <= 0.02 * length
    flat = [normalize(p) for p in dense]
    if not closed:
        if (flat[-1].x, flat[-1].y) < (flat[0].x, flat[0].y):
            dense.reverse()
            flat.reverse()
        return False, [normalize(p) for p in alongPolyline(dense, flat, [k / (count - 1) for k in range(0, count)], wire)]

    if gap > 0:
        dense.append(dense[0])
        flat.append(flat[0])
    area = sum(p.x * q.y - q.x * p.y for p, q in zip(flat, flat[1:]))
    if area < 0:
        dense.reverse()
        flat.reverse()

    # the seam: where the profile crosses the middle (u = 0.5) at the top
    seam = None
    for k in range(0, len(flat) - 1):
        a, b = flat[k], flat[k + 1]
        if (a.x - 0.5) * (b.x - 0.5) <= 0 and a.x != b.x:
            t = (0.5 - a.x) / (b.x - a.x)
            v = a.y + t * (b.y - a.y)
            if seam is None or v > seam[0]:
                seam = (v, k, t)
    if seam is None:
        k = max(range(0, len(flat) - 1), key=lambda i: flat[i].y)
        seam = (flat[k].y, k, 0.0)

    _, k, t = seam
    start = dense[k] + (dense[k + 1] - dense[k]) * t
    loop = [start] + dense[k + 1:-1] + dense[:k + 1] + [start]
    start = flat[k] + (flat[k + 1] - flat[k]) * t
    flatloop = [start] + flat[k + 1:-1] + flat[:k + 1] + [start]
    return True, [normalize(p) for p in alongPolyline(loop, flatloop, [i / count for i in range(0, count)], wire)]


def alongPolyline(points, flat, fractions, wire):
    """Points at the fractions of the length of a polyline, measured along flat (the same polyline in normalized
    coordinates), moved onto the wire the polyline was made from"""
    lengths = [0.0]
    for a, b in zip(flat, flat[1:]):
        lengths.append(lengths[-1] + (b - a).Length)
    total = lengths[-1]
    result = []
    k = 0
    for f in fractions:
        target = f * total
        while k < len(lengths) - 2 and lengths[k + 1] < target:
            k += 1
        step = lengths[k + 1] - lengths[k]
        t = (target - lengths[k]) / step if step > 0 else 0.0
        p = points[k] + (points[k + 1] - points[k]) * t
        try:
            p = Vector(wire.distToShape(Part.Vertex(p))[1][0][0])
        except Exception:
            pass
        result.append(p)
    return result


def reportProfiles(obj, blend):
    """Tells in the Report view where every profile applies and how - once, not on every recompute"""
    sources = {'placed': translate("Curved Shapes", "placed along Axis"),
               'beyond': translate("Curved Shapes", "placed beyond the end of the array, applies at the end"),
               'order': translate("Curved Shapes", "spaced evenly in the order of Base and Profiles"),
               'explicit': translate("Curved Shapes", "from ProfilePositions")}
    lines = [translate("Curved Shapes", "CurvedArray: profiles of %s (in the order of ProfilePositions: Base, Profiles)") % obj.Label]
    for label, position, source, depth in zip(blend.labels, blend.positions, blend.sources, blend.depths):
        line = translate("Curved Shapes", "%s at %.3f: %s") % (label, round(position, 3) + 0.0, sources[source])  # + 0.0: no -0.000
        if depth:
            line += "; " + translate("Curved Shapes", "not flat across Axis (it spans %.2f mm along Axis): its outline seen along Axis is used") % depth
        lines.append(line)
    if blend.exact:
        lines.append(translate("Curved Shapes", "The profiles are blended edge by edge."))
    else:
        reasons = {'edges': translate("Curved Shapes", "%s does not have the same edges as %s"),
                   'start': translate("Curved Shapes", "The closed curve of %s starts at another place than that of %s")}
        why = (reasons[blend.differs[1]] % (blend.differs[0], blend.labels[0]) + ". ") if blend.differs else ""
        lines.append(translate("Curved Shapes", "The profiles are resampled with %d points around each profile (InterpolationPoints).") % blend.points
                     + " " + why + translate("Curved Shapes", "Sharp corners get slightly rounded. Only profiles with the same edges, e.g. copies of one sketch with other dimensions, are blended edge by edge, exactly."))

    text = "\n    ".join(lines)
    if getattr(obj.Proxy, "report", None) != text:
        obj.Proxy.report = text
        FreeCAD.Console.PrintMessage(text + "\n")


def splitSelection(objects):
    """(base, profiles, hullcurves) from selected objects: the profile first, then the bounding curves. Further objects
    lying in planes parallel to the first one are further profiles"""
    if not objects:
        return None, [], []
    base = objects[0]
    profiles, hullcurves = [], []
    normal = CurvedShapes.getNormal(base) if hasattr(base, "Shape") else Vector(0, 0, 1)
    size = [abs(normal.x), abs(normal.y), abs(normal.z)]
    primary = size.index(max(size))
    for o in objects[1:]:
        if hasattr(o, "Shape") and not o.Shape.isNull() and boxLength(o.Shape.BoundBox, primary) < epsilon and len(o.Shape.Edges) > 0:
            profiles.append(o)
        else:
            hullcurves.append(o)
    return base, profiles, hullcurves


#background compatibility
CurvedArrayWorker = CurvedArray

class CurvedArrayViewProvider:
    def __init__(self, vobj):
        vobj.Proxy = self
        self.Object = vobj.Object


    def getIcon(self):
        return (os.path.join(CurvedShapes.get_module_path(), "Resources", "icons", "curvedArray.svg"))


    def attach(self, vobj):
        self.Object = vobj.Object
        self.onChanged(vobj, "Base")


    def claimChildren(self):
        children = [self.Object.Base] + self.Object.Hullcurves
        for o in getattr(self.Object, "Profiles", []):
            if o not in children:
                children.append(o)
        return children


    def onDelete(self, feature, subelements):
        return True


    def onChanged(self, fp, prop):
        pass


    def loads(self, state):
        return None


    def dumps(self):
        return None


    def __getstate__(self):
        return None


    def __setstate__(self,state):
        return None


if FreeCAD.GuiUp:
    class CurvedArrayCommand():
        def Activated(self):
            FreeCADGui.doCommand("import CurvedShapes")


            selection = FreeCADGui.Selection.getSelectionEx()
            options = ""
            base, profiles, hullcurves = splitSelection([sel.Object for sel in selection])
            if base:
                options += "Base=base, Hullcurves=hullcurves, "
                FreeCADGui.doCommand("base = FreeCAD.ActiveDocument.getObject('%s')"%(base.Name))
                FreeCADGui.doCommand("hullcurves = []")
                for o in hullcurves:
                    FreeCADGui.doCommand("hullcurves.append(FreeCAD.ActiveDocument.getObject('%s'))"%(o.Name))
                if profiles:
                    options += "Profiles=profiles, "
                    FreeCADGui.doCommand("profiles = []")
                    for o in profiles:
                        FreeCADGui.doCommand("profiles.append(FreeCAD.ActiveDocument.getObject('%s'))"%(o.Name))

            FreeCADGui.doCommand("CurvedShapes.makeCurvedArray(%sItems=4, OffsetStart=0, OffsetEnd=0, Surface=False)"%(options))
            FreeCAD.ActiveDocument.recompute()


        def IsActive(self):
            """Here you can define if the command must be active or not (greyed) if certain conditions
            are met or not. This function is optional."""
            #if FreeCAD.ActiveDocument:
            return(True)
            #else:
            #    return(False)


        def GetResources(self):
            return {'Pixmap'  : os.path.join(CurvedShapes.get_module_path(), "Resources", "icons", "curvedArray.svg"),
                    'Accel' : "", # a default shortcut (optional)
                    'MenuText': QT_TRANSLATE_NOOP("CurvedArray", "Curved Array"),
                    'ToolTip' : __doc__}


    FreeCADGui.addCommand('CurvedArray', CurvedArrayCommand())
