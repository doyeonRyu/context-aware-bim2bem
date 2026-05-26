# -*- coding: utf-8 -*-
"""
Step 3 — Target-Facing Filter (외향 법선 vs target 방향)  [문/창 = 호스트 벽 상속]
================================================================================
Step 2의 외피 요소들 중에서, 외향 법선이 target을 향하는 요소만 유지.

[변경점]
  - 벽/지붕/커튼패널·멀리언  : 자기 법선으로 판정
  - 문/창                    : 자기 법선을 보지 않고 Host 벽의 결정을 상속
                              (호스트 벽이 KEPT면 문/창도 KEPT,
                               호스트 벽이 EXCLUDED면 문/창도 EXCLUDED)
  - 호스트 벽이 입력에 없으면 그 벽 법선을 즉석에서 평가하여 상속

IN[0]  target Group (또는 Element) — 중심점만 사용
IN[1]  외피 요소 평탄 리스트 (Step 2의 OUT[0])
IN[2]  threshold (cos)              default -0.1

OUT[0]  통과 요소 (target 향함)
OUT[1]  제외 요소 (반대 / 측면 / 위)
OUT[2]  보고서 [Id, Category, Normal(x,y,z), Dir(x,y,z), Score, Status]
OUT[3]  시각화 Line (요소 중심 → 법선 방향, 길이 1m) — 디버그용
"""

import clr, math

clr.AddReference('ProtoGeometry')
from Autodesk.DesignScript.Geometry import Line, Point

clr.AddReference("RevitServices")
from RevitServices.Persistence import DocumentManager

clr.AddReference("RevitNodes")
import Revit
clr.ImportExtensions(Revit.Elements)
clr.ImportExtensions(Revit.GeometryConversion)

clr.AddReference("RevitAPI")
from Autodesk.Revit.DB import (
    XYZ, UV, Options, BuiltInCategory, Wall, FamilyInstance, RoofBase
)

doc = DocumentManager.Instance.CurrentDBDocument

# ---------- 호환 / 유틸 ----------
def eid_int(eid):
    try:    return eid.Value
    except AttributeError:  return eid.IntegerValue

def _arg(i, default):
    try:
        v = IN[i]
        return default if v is None else v
    except Exception:
        return default

def as_list(x):
    if x is None: return []
    return x if isinstance(x, list) else [x]

# ---------- 입력 ----------
target_uw   = UnwrapElement(IN[0])
elems_raw   = as_list(IN[1])
threshold   = float(_arg(2, 0.0))

WALL_CAT_ID = int(BuiltInCategory.OST_Walls)
DOOR_CAT_ID = int(BuiltInCategory.OST_Doors)
WIN_CAT_ID  = int(BuiltInCategory.OST_Windows)
ROOF_CAT_ID = int(BuiltInCategory.OST_Roofs)
CPAN_CAT_ID = int(BuiltInCategory.OST_CurtainWallPanels)
CMUL_CAT_ID = int(BuiltInCategory.OST_CurtainWallMullions)

# ---------- target 중심 ----------
tbb = target_uw.get_BoundingBox(None)
if tbb is None:
    OUT = ["ERROR: target BBox 없음", [], [], []]
    raise SystemExit

target_center = XYZ(
    (tbb.Min.X + tbb.Max.X) * 0.5,
    (tbb.Min.Y + tbb.Max.Y) * 0.5,
    (tbb.Min.Z + tbb.Max.Z) * 0.5,
)

# ---------- XYZ 벡터 도구 ----------
def xyz_sub(a, b):  return XYZ(a.X-b.X, a.Y-b.Y, a.Z-b.Z)
def xyz_dot(a, b):  return a.X*b.X + a.Y*b.Y + a.Z*b.Z
def xyz_norm(a):    return math.sqrt(a.X*a.X + a.Y*a.Y + a.Z*a.Z)
def xyz_unit(a):
    n = xyz_norm(a)
    return XYZ(0,0,0) if n < 1e-12 else XYZ(a.X/n, a.Y/n, a.Z/n)
def xyz_add_scaled(p, v, s):  return XYZ(p.X + v.X*s, p.Y + v.Y*s, p.Z + v.Z*s)

# ---------- 요소별 중심 / 법선 ----------
def get_cat_id(e):
    cat = e.Category
    return None if cat is None else eid_int(cat.Id)

def bbox_center(elem):
    bb = elem.get_BoundingBox(None)
    if bb is None: return None
    return XYZ((bb.Min.X+bb.Max.X)*0.5,
               (bb.Min.Y+bb.Max.Y)*0.5,
               (bb.Min.Z+bb.Max.Z)*0.5)

def wall_normal(w):
    """Revit Wall은 Orientation 속성으로 외향 법선 제공."""
    try:
        n = w.Orientation
        return xyz_unit(n) if n is not None else None
    except Exception:
        return None

def famins_normal(fi):
    """커튼패널 등은 FacingOrientation 또는 host wall 법선 사용."""
    try:
        n = fi.FacingOrientation
        if n is not None:
            return xyz_unit(n)
    except Exception:
        pass
    try:
        host = fi.Host
        if host is not None and get_cat_id(host) == WALL_CAT_ID:
            return wall_normal(host)
    except Exception:
        pass
    return None

def roof_normal(roof):
    """Roof는 top face의 법선(가장 z가 높은 위쪽 face) 사용."""
    try:
        opts = Options()
        geom = roof.get_Geometry(opts)
        best_face, best_z = None, -1e18
        for obj in geom:
            if not hasattr(obj, "Faces"):
                continue
            for face in obj.Faces:
                try:
                    bb = face.GetBoundingBox()
                    u = (bb.Min.U + bb.Max.U) * 0.5
                    v = (bb.Min.V + bb.Max.V) * 0.5
                    uv = UV(u, v)
                    n  = face.ComputeNormal(uv)
                    p  = face.Evaluate(uv)
                    if n.Z > 0 and p.Z > best_z:
                        best_z = p.Z
                        best_face = (face, uv)
                except Exception:
                    pass
        if best_face is not None:
            f, uv = best_face
            return xyz_unit(f.ComputeNormal(uv))
    except Exception:
        pass
    return None

def get_normal_and_center(elem):
    """문/창 제외 요소들의 법선·중심."""
    cat_id = get_cat_id(elem)
    c = bbox_center(elem)
    if c is None:
        return None, None
    if cat_id == WALL_CAT_ID:
        return wall_normal(elem), c
    if cat_id in (CPAN_CAT_ID, CMUL_CAT_ID):
        return famins_normal(elem), c
    if cat_id == ROOF_CAT_ID:
        return roof_normal(elem), c
    # 문/창은 여기 오면 안 됨(2차 패스에서 처리)
    return None, c

# ---------- 판정 함수 ----------
def evaluate(n, c):
    """법선/중심으로 score, status 계산."""
    if n is None or c is None:
        return None, None, None
    d = xyz_unit(xyz_sub(target_center, c))
    score = xyz_dot(n, d)
    status = "KEPT" if score > threshold else "EXCLUDED"
    return status, d, score

def add_vis(c, n):
    """시각화 라인 추가."""
    try:
        p0 = XYZ(c.X, c.Y, c.Z).ToPoint()
        p1 = xyz_add_scaled(c, n, 3.28).ToPoint()
        vis_lines.append(Line.ByStartPointEndPoint(p0, p1))
    except Exception:
        pass

# ---------- 결과 컨테이너 ----------
passed, excluded = [], []
report = [["ElementId","Category","Nx","Ny","Nz","Dx","Dy","Dz","Score","Status"]]
vis_lines = []

# wall_id(int) → ("KEPT"/"EXCLUDED", n, c, d, score)
wall_status = {}

# 문/창은 2차 패스로 미룸
doors_windows = []

# ============================================================
# 1차 패스: 벽 / 지붕 / 커튼패널·멀리언 (자기 법선으로 판정)
# ============================================================
for raw in elems_raw:
    uw = UnwrapElement(raw)
    cat_id = get_cat_id(uw)
    cat_name = uw.Category.Name if uw.Category else "?"

    # 문/창은 잠시 보류
    if cat_id in (DOOR_CAT_ID, WIN_CAT_ID):
        doors_windows.append(raw)
        continue

    n, c = get_normal_and_center(uw)

    if n is None or c is None:
        passed.append(raw)
        report.append([eid_int(uw.Id), cat_name,
                       "-","-","-","-","-","-","-", "KEPT(no normal)"])
        continue

    status, d, score = evaluate(n, c)

    if status == "KEPT":
        passed.append(raw)
    else:
        excluded.append(raw)

    # 벽 결과는 캐시에 저장 (문/창이 상속용으로 사용)
    if cat_id == WALL_CAT_ID:
        wall_status[eid_int(uw.Id)] = (status, n, c, d, score)

    add_vis(c, n)
    report.append([
        eid_int(uw.Id), cat_name,
        round(n.X, 3), round(n.Y, 3), round(n.Z, 3),
        round(d.X, 3), round(d.Y, 3), round(d.Z, 3),
        round(score, 3), status
    ])

# ============================================================
# 2차 패스: 문 / 창 (호스트 벽 결정을 그대로 상속)
# ============================================================
for raw in doors_windows:
    uw = UnwrapElement(raw)
    cat_name = uw.Category.Name if uw.Category else "?"

    # 호스트 찾기
    host = None
    try:
        host = uw.Host
    except Exception:
        pass

    status, n, c, d, score, note = None, None, None, None, None, ""

    if host is not None and get_cat_id(host) == WALL_CAT_ID:
        host_id = eid_int(host.Id)

        if host_id in wall_status:
            # ✅ 입력에 있는 호스트 벽 → 그대로 상속
            status, n, c, d, score = wall_status[host_id]
            note = "inherit host {}".format(host_id)
        else:
            # 호스트 벽이 입력에 없음 → 그 벽 법선을 즉석 평가하여 상속
            nh = wall_normal(host)
            ch = bbox_center(host)
            sh, dh, sch = evaluate(nh, ch)
            if sh is not None:
                status, n, c, d, score = sh, nh, ch, dh, sch
                note = "inherit host {} (not in input)".format(host_id)

    if status is None:
        # 호스트가 벽이 아니거나 법선을 못 구함 → 안전하게 KEEP
        passed.append(raw)
        report.append([eid_int(uw.Id), cat_name,
                       "-","-","-","-","-","-","-", "KEPT(no host wall)"])
        continue

    if status == "KEPT":
        passed.append(raw)
    else:
        excluded.append(raw)

    # 문/창 자체의 시각화 라인은 굳이 그리지 않음
    # (호스트 벽 라인이 이미 1차에서 그려졌으므로 중복 방지)

    report.append([
        eid_int(uw.Id), cat_name,
        round(n.X, 3), round(n.Y, 3), round(n.Z, 3),
        round(d.X, 3), round(d.Y, 3), round(d.Z, 3),
        round(score, 3), "{} ({})".format(status, note)
    ])

OUT = [passed, excluded, report, vis_lines]