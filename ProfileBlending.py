# -*- coding: utf-8 -*-
"""(experimental) Blending of profiles along an array, shared by CurvedRailsArray and CurvedArray: interpolation between profiles
at their positions (smooth, linear or tangent at the ends) and blending of profiles with the same edges pole by pole."""

__title__ = "ProfileBlending"
__license__ = "LGPL 2.1"

import math
import FreeCAD
from FreeCAD import Vector
import Part
import CurvedShapes


epsilon = CurvedShapes.epsilon
translate = FreeCAD.Qt.translate

# marks the tooltips of experimental tools and properties
EXPERIMENTAL = "(experimental) "

# ProfileBlend values: 'tangent' came later, older documents get it on opening
PROFILE_BLENDS = ['smooth', 'linear', 'tangent']

class ProfileError(Exception):
    pass


def exactCurves(shape, normalize):
    """The edges of shape as B-splines in normalized coordinates (circles and arcs exact, as rational B-splines), None if that is not possible"""
    try:
        edges = shape.toNurbs().Edges
    except Exception:
        return None

    if len(edges) != len(shape.Edges):
        return None

    curves = []
    for edge in edges:
        try:
            bspline = edge.Curve.toBSpline(edge.FirstParameter, edge.LastParameter)
        except Exception:
            return None

        knots = bspline.getKnots()
        width = knots[-1] - knots[0]
        if width < epsilon:
            return None

        curves.append({'degree': bspline.Degree,
                       'periodic': bspline.isPeriodic(),
                       'rational': bspline.isRational(),
                       'mults': list(bspline.getMultiplicities()),
                       'knots': [(k - knots[0]) / width for k in knots],
                       'poles': [normalize(p) for p in bspline.getPoles()],
                       'weights': list(bspline.getWeights()),
                       'points': [normalize(p) for p in edge.discretize(Number=17)]})

    return curves


def reversedCurve(c):
    """The same curve (an entry of exactCurves) running the other way round"""
    return {'degree': c['degree'],
            'periodic': c['periodic'],
            'rational': c['rational'],
            'mults': list(reversed(c['mults'])),
            'knots': [1.0 - k for k in reversed(c['knots'])],
            'poles': list(reversed(c['poles'])),
            'weights': list(reversed(c['weights'])),
            'points': list(reversed(c['points']))}


def alignCurves(reference, curves):
    """The edges of a profile (from exactCurves) in the order and direction of the edges of reference: a sketch lists
    its edges in any order and direction. Edges are matched by kind of B-spline and by where they begin and end.
    None if they cannot be matched"""
    if reference is None or curves is None or len(reference) != len(curves):
        return None

    def same(a, b):
        return (a['degree'] == b['degree'] and a['periodic'] == b['periodic'] and a['rational'] == b['rational']
                and len(a['poles']) == len(b['poles']) and a['mults'] == b['mults']
                and all(abs(x - y) <= 1e-9 for x, y in zip(a['knots'], b['knots'])))

    def gap(a, b):
        return (a['points'][0] - b['points'][0]).Length + (a['points'][-1] - b['points'][-1]).Length

    left = list(range(0, len(curves)))
    aligned = []
    for r in reference:
        options = [(gap(r, candidate), i, candidate) for i in left for candidate in (curves[i], reversedCurve(curves[i])) if same(r, candidate)]
        if not options:
            return None
        _, i, best = min(options, key=lambda option: option[0])
        left.remove(i)
        aligned.append(best)

    return aligned


def sameStructure(profiles):
    """True if all profiles consist of the same kind of B-splines at the same places, so their poles can be blended"""
    if any(curves is None for curves in profiles):
        return False

    first = profiles[0]
    turn = turning(first)
    for curves in profiles[1:]:
        if len(curves) != len(first):
            return False

        # a profile turned over runs the other way round
        other = turning(curves)
        if turn * other < 0 and min(abs(turn), abs(other)) > 1e-3:
            return False

        for a, b in zip(first, curves):
            if any(a[key] != b[key] for key in ('degree', 'periodic', 'rational', 'mults')) or len(a['poles']) != len(b['poles']):
                return False
            if any(abs(x - y) > 1e-9 for x, y in zip(a['knots'], b['knots'])):
                return False
            # the edges must be in the same order, run in the same direction and lie on the same side of the chord
            if any((a['points'][i] - b['points'][i]).Length > 0.5 for i in (0, -1)):
                return False
            m, n = a['points'][8], b['points'][8]
            if m.y * n.y < 0 and min(abs(m.y), abs(n.y)) > 0.02:
                return False

    return True


def turning(curves):
    """Signed area swept by the edges in their direction"""
    return sum(p.x * q.y - q.x * p.y for c in curves for p, q in zip(c['points'], c['points'][1:]))


def flattenPoints(points, height):
    """x, y * height and z of all points in one list"""
    values = []
    for p in points:
        values += [p.x, p.y * height, p.z]

    return values


def unflattenPoints(values, start, count):
    """count points from a list made by flattenPoints, beginning at index start"""
    return [Vector(*values[start + 3 * k:start + 3 * k + 3]) for k in range(0, count)]


def profileWires(edges):
    """The edges joined to wires"""
    wires = []
    for chain in Part.sortEdges(edges):
        try:
            wires.append(Part.Wire(chain))
        except Exception:
            return Part.makeCompound(edges)

    if len(wires) == 1:
        return wires[0]
    return Part.makeCompound(wires)


class Blend:
    """Interpolates lists of numbers given at increasing positions, before the first and after the last position they stay constant.
    Smooth: monotone cubic curves (PCHIP) through all positions, they do not overshoot. Linear: straight from one position to the next.
    Tangent ends: smooth, but no change at the first and last position - the array continues a part with that profile tangentially."""
    def __init__(self, positions, values, smooth, tangentEnds=False):
        self.x = positions
        self.y = values
        self.slopes = None
        n = len(positions)
        if smooth and n > 2:
            h = [positions[k + 1] - positions[k] for k in range(0, n - 1)]
            self.slopes = [[0.0] * len(values[0]) for _ in range(0, n)]
            for i in range(0, len(values[0])):
                delta = [(values[k + 1][i] - values[k][i]) / h[k] for k in range(0, n - 1)]
                for k in range(1, n - 1):
                    if delta[k - 1] * delta[k] > 0:
                        w1 = 2 * h[k] + h[k - 1]
                        w2 = h[k] + 2 * h[k - 1]
                        self.slopes[k][i] = (w1 + w2) / (w1 / delta[k - 1] + w2 / delta[k])

                if not tangentEnds:
                    self.slopes[0][i] = endSlope(h[0], h[1], delta[0], delta[1])
                    self.slopes[-1][i] = endSlope(h[-1], h[-2], delta[-1], delta[-2])
        elif tangentEnds and n > 1:
            self.slopes = [[0.0] * len(values[0]) for _ in range(0, n)]   # no change at the profiles


    def at(self, f):
        x = self.x
        if f <= x[0]:
            return self.y[0]
        if f >= x[-1]:
            return self.y[-1]

        k = max(i for i in range(0, len(x) - 1) if x[i] <= f)
        h = x[k + 1] - x[k]
        t = (f - x[k]) / h
        y0 = self.y[k]
        y1 = self.y[k + 1]
        if self.slopes is None:
            return [a + t * (b - a) for a, b in zip(y0, y1)]

        h00 = (1 + 2 * t) * (1 - t) ** 2
        h10 = t * (1 - t) ** 2
        h01 = t * t * (3 - 2 * t)
        h11 = t * t * (t - 1)
        return [h00 * a + h10 * h * da + h01 * b + h11 * h * db for a, b, da, db in zip(y0, y1, self.slopes[k], self.slopes[k + 1])]


def endSlope(h0, h1, m0, m1):
    """Slope at the first or last position of a monotone cubic"""
    d = ((2 * h0 + h1) * m0 - h0 * m1) / (h0 + h1)
    if d * m0 <= 0:
        return 0.0
    if m0 * m1 <= 0 and abs(d) > abs(3 * m0):
        return 3 * m0
    return d


def goldenMinimum(function, a, b, iterations=60):
    """x in [a, b] where function has its minimum"""
    g = (math.sqrt(5) - 1) / 2
    c = b - g * (b - a)
    d = a + g * (b - a)
    fc = function(c)
    fd = function(d)
    for _ in range(0, iterations):
        if fc < fd:
            b, d, fd = d, c, fc
            c = b - g * (b - a)
            fc = function(c)
        else:
            a, c, fc = c, d, fd
            d = a + g * (b - a)
            fd = function(d)

    return (a + b) / 2
