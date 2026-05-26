# -*- coding: utf-8 -*-
"""
Dynamo Python Script v3
=======================
입력 레이아웃 (숫자 앞, 가변 리스트는 마지막):
  IN[0]  target 건물 Group           (Element, 단일)
  IN[1]  latitude (deg)              default 37.5  (Seoul)
  IN[2]  alpha_min (deg)             default 10.0
  IN[3]  north_half (deg)            default 60.0
  IN[4]  target_min_open (m)         default 1.0
  IN[5]  True-North 회전 (deg, CCW)   None 이면 ProjectLocation에서 자동
  IN[6]  주변 건물 Group 리스트       (Element[], 동별 1 Group)

출력:
  OUT[0]  PASS  건물 Element 리스트
  OUT[1]  EXCLUDED 건물 Element 리스트
  OUT[2]  보고서 (헤더 포함)
  OUT[3]  사용된 True-North 회전각 (deg)
"""

import clr, math, sys

clr.AddReference("RevitServices")
from RevitServices.Persistence import DocumentManager

clr.AddReference("RevitNodes")
import Revit
clr.ImportExtensions(Revit.Elements)
clr.ImportExtensions(Revit.GeometryConversion)

clr.AddReference("RevitAPI")
from Autodesk.Revit.DB import XYZ

doc = DocumentManager.Instance.CurrentDBDocument

# ---------- Revit 2024+ API 호환 ----------
def eid_int(elem_id):
    try:
        return elem_id.Value           # Revit 2024+
    except AttributeError:
        return elem_id.IntegerValue    # Revit 2023 이하

# ---------- 입력 안전 파싱 ----------
def _arg(i, default):
    try:
        v = IN[i]
        return default if v is None else v
    except Exception:
        return default

target_elem        = UnwrapElement(IN[0])
latitude_deg       = float(_arg(1, 37.5))
sun_alt_min_deg    = float(_arg(2, 10.0))
north_half_deg     = float(_arg(3, 60.0))
target_min_open_m  = float(_arg(4, 1.0))
user_tn_rot        = _arg(5, None)

neighbors_raw      = IN[6] if isinstance(IN[6], list) else [IN[6]]
neighbors_unwrap   = [UnwrapElement(e) for e in neighbors_raw]

# ---------- 단위 변환 (Revit 내부 = ft) ----------
FT_PER_M = 3.28083989501312
def ft_to_m(x): return x / FT_PER_M
def m_to_ft(x): return x * FT_PER_M
target_min_open_ft = m_to_ft(target_min_open_m)

# ---------- True-North 자동 추출 ----------
def get_true_north_rot_deg():
    try:
        pl = doc.ActiveProjectLocation
        try:
            pp = pl.GetProjectPosition(XYZ(0, 0, 0))
            return math.degrees(pp.Angle)
        except Exception:
            pass
        try:
            t = pl.GetTotalTransform()
            return math.degrees(math.atan2(t.BasisX.Y, t.BasisX.X))
        except Exception:
            pass
    except Exception:
        pass
    return 0.0

true_north_rot_deg = float(user_tn_rot) if user_tn_rot is not None else get_true_north_rot_deg()

# ---------- BBox ----------
def get_bbox(elem):
    bb = elem.get_BoundingBox(None)
    if bb is None:
        return None
    return {
        "cx":    (bb.Min.X + bb.Max.X) * 0.5,
        "cy":    (bb.Min.Y + bb.Max.Y) * 0.5,
        "z_min": bb.Min.Z,
        "z_max": bb.Max.Z,
        "height": bb.Max.Z - bb.Min.Z,
    }

# ---------- 기하 헬퍼 ----------
def rotate_to_tn(dx, dy, rot_deg):
    a = math.radians(-rot_deg)
    c, s = math.cos(a), math.sin(a)
    return dx*c - dy*s, dx*s + dy*c

def compass_az(dx, dy):
    return (math.degrees(math.atan2(dx, dy)) + 360.0) % 360.0

def in_north_zone(az_deg, half):
    diff = ((az_deg + 180.0) % 360.0) - 180.0
    return abs(diff) <= half

# ---------- 본 처리 ----------
tgt = get_bbox(target_elem)
if tgt is None:
    OUT = ["ERROR: target에 BoundingBox가 없습니다.", [], [], true_north_rot_deg]
    sys.exit()

tan_alpha = math.tan(math.radians(sun_alt_min_deg))
if tan_alpha <= 1e-9:
    tan_alpha = 1e-9

passed, excluded = [], []
report = [["ElementId", "Status", "Reason",
           "Dist(m)", "Dmax(m)", "Az(deg)", "Hneighbor(m)"]]

for raw, nb_el in zip(neighbors_raw, neighbors_unwrap):
    nb = get_bbox(nb_el)
    if nb is None:
        excluded.append(raw)
        report.append([eid_int(nb_el.Id), "EXCLUDED",
                       "no_bbox", "-", "-", "-", "-"])
        continue

    dx_ft = nb["cx"] - tgt["cx"]
    dy_ft = nb["cy"] - tgt["cy"]
    dx_tn, dy_tn = rotate_to_tn(dx_ft, dy_ft, true_north_rot_deg)
    dist_ft  = math.sqrt(dx_tn*dx_tn + dy_tn*dy_tn)
    az_deg   = compass_az(dx_tn, dy_tn)
    d_max_ft = nb["height"] / tan_alpha

    fail_A1 = dist_ft > d_max_ft
    fail_A2 = in_north_zone(az_deg, north_half_deg)
    fail_A3 = nb["z_max"] < (tgt["z_min"] + target_min_open_ft)

    reasons = []
    if fail_A1: reasons.append("A1")
    if fail_A2: reasons.append("A2")
    if fail_A3: reasons.append("A3")

    report.append([
        eid_int(nb_el.Id),
        "EXCLUDED" if reasons else "PASS",
        "+".join(reasons) if reasons else "-",
        round(ft_to_m(dist_ft), 2),
        round(ft_to_m(d_max_ft), 2),
        round(az_deg, 1),
        round(ft_to_m(nb["height"]), 2),
    ])

    if reasons:
        excluded.append(raw)
    else:
        passed.append(raw)

OUT = [passed, excluded, report, round(true_north_rot_deg, 3)]