# -*- coding: utf-8 -*-
"""
Dynamo Python Script — Step B (B1: 상호 차폐)
=============================================
Step A의 통과 후보(passed) 중에서, 다른 주변 건물에 의해 가려져
실질적 영향이 무효화되는 동을 더 걸러냅니다.

방법: target 표면 ↔ 후보 표면 간 N×N ray casting,
       다른 동들의 BBox와 교차 검사,
       가시 비율 (= 비차폐 ray / 전체 ray) 임계값 비교.

입력:
  IN[0]  target Group                       (Element)
  IN[1]  Step A 통과 후보 (passed neighbors) (Element[])
  IN[2]  N (face당 N×N samples)              default 3   -> 면당 9점
  IN[3]  visibility threshold                default 0.10 (10%)
  IN[4]  추가 blocker 요소                   (Element[], optional)
         -> A2/A3로 떨어졌지만 차폐엔 기여하는 동을 추가 공급할 때 사용

출력:
  OUT[0]  Step B 통과 (visibility >= threshold)
  OUT[1]  차폐 제외 (visibility < threshold)
  OUT[2]  보고서 (헤더 포함)
  OUT[3]  비차폐(통과) ray  Line 리스트  [시각화용 - 초록]
  OUT[4]  차폐(블록) ray   Line 리스트  [시각화용 - 빨강]
"""

import clr, math, sys

clr.AddReference('ProtoGeometry')
from Autodesk.DesignScript.Geometry import Point, Line, Cuboid

clr.AddReference("RevitServices")
from RevitServices.Persistence import DocumentManager

clr.AddReference("RevitNodes")
import Revit
clr.ImportExtensions(Revit.Elements)
clr.ImportExtensions(Revit.GeometryConversion)

clr.AddReference("RevitAPI")
from Autodesk.Revit.DB import XYZ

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
target_dyn         = IN[0]
target_elem        = UnwrapElement(IN[0])
candidates_dyn     = as_list(IN[1])
candidates_uw      = [UnwrapElement(e) for e in candidates_dyn]
N_grid             = int(_arg(2, 3))
vis_threshold      = float(_arg(3, 0.10))
extra_blockers_dyn = as_list(_arg(4, []))
extra_blockers_uw  = [UnwrapElement(e) for e in extra_blockers_dyn]

# ---------- BBox 가져오기 (Revit API, ft 단위) ----------
def get_bbxyz(elem):
    return elem.get_BoundingBox(None)

target_bb = get_bbxyz(target_elem)
if target_bb is None:
    OUT = ["ERROR: target BBox 없음", [], [], [], []]
    sys.exit()

# ---------- BBox -> Dynamo Cuboid ----------
EPS_FT = 0.01  # 약 3mm 오프셋 (자기 자신 교차 방지)

def bbox_to_cuboid(bb):
    p1 = XYZ(bb.Min.X, bb.Min.Y, bb.Min.Z).ToPoint()
    p2 = XYZ(bb.Max.X, bb.Max.Y, bb.Max.Z).ToPoint()
    return Cuboid.ByCorners(p1, p2)

target_cuboid = bbox_to_cuboid(target_bb)

candidate_data = []  # (raw_dyn, unwrapped, bb, cuboid, id_int)
for raw, uw in zip(candidates_dyn, candidates_uw):
    bb = get_bbxyz(uw)
    if bb is None: continue
    candidate_data.append((raw, uw, bb, bbox_to_cuboid(bb), eid_int(uw.Id)))

extra_cuboids = []
for eb in extra_blockers_uw:
    bb = get_bbxyz(eb)
    if bb is not None:
        extra_cuboids.append(bbox_to_cuboid(bb))

# ---------- 면 결정 (어느 면이 상대를 향하는가) ----------
def faces_toward(bb_self, bb_other):
    """축정렬 BBox 6면 중 상대 방향 성분이 있는 면들의 (axis, sign) 리스트."""
    cx_s = (bb_self.Min.X + bb_self.Max.X) * 0.5
    cy_s = (bb_self.Min.Y + bb_self.Max.Y) * 0.5
    cx_o = (bb_other.Min.X + bb_other.Max.X) * 0.5
    cy_o = (bb_other.Min.Y + bb_other.Max.Y) * 0.5
    dx, dy = cx_o - cx_s, cy_o - cy_s
    faces = []
    if abs(dx) > 1e-6: faces.append((0, 1 if dx > 0 else -1))
    if abs(dy) > 1e-6: faces.append((1, 1 if dy > 0 else -1))
    return faces

# ---------- 면 위 N×N 샘플링 (살짝 외부로 오프셋) ----------
def sample_face(bb, axis, sign, N):
    mn, mx = bb.Min, bb.Max
    pts = []
    if axis == 0:
        x = (mx.X + EPS_FT) if sign > 0 else (mn.X - EPS_FT)
        ys = [mn.Y + (mx.Y - mn.Y) * (i + 0.5) / N for i in range(N)]
        zs = [mn.Z + (mx.Z - mn.Z) * (j + 0.5) / N for j in range(N)]
        for y in ys:
            for z in zs:
                pts.append(XYZ(x, y, z).ToPoint())
    elif axis == 1:
        y = (mx.Y + EPS_FT) if sign > 0 else (mn.Y - EPS_FT)
        xs = [mn.X + (mx.X - mn.X) * (i + 0.5) / N for i in range(N)]
        zs = [mn.Z + (mx.Z - mn.Z) * (j + 0.5) / N for j in range(N)]
        for x in xs:
            for z in zs:
                pts.append(XYZ(x, y, z).ToPoint())
    return pts

# ---------- 교차 검사 ----------
def blocked_by_any(line, blocker_cuboids):
    for cub in blocker_cuboids:
        try:
            if cub.DoesIntersect(line):
                return True
        except Exception:
            pass
    return False

# ---------- 메인 루프 ----------
passed, excluded = [], []
report = [["ElementId", "Status", "Visibility(%)", "RaysClear", "RaysTotal", "Note"]]
clear_lines, blocked_lines = [], []

for raw, uw, bb_c, cub_c, id_c in candidate_data:

    # target / 후보 양쪽 마주보는 면 결정
    target_faces = faces_toward(target_bb, bb_c)
    cand_faces   = faces_toward(bb_c, target_bb)

    # 동일 좌표 등 비정상 케이스
    if not target_faces or not cand_faces:
        passed.append(raw)
        report.append([id_c, "PASS", "-", "-", "-", "skipped (collinear/coincident)"])
        continue

    # 샘플 포인트 생성
    tgt_pts = []
    for ax, sg in target_faces:
        tgt_pts.extend(sample_face(target_bb, ax, sg, N_grid))
    cand_pts = []
    for ax, sg in cand_faces:
        cand_pts.extend(sample_face(bb_c, ax, sg, N_grid))

    # blocker 목록: 다른 후보 + extra blocker (자기 자신 제외, target도 제외)
    blockers = [cub for (_, _, _, cub, id_o) in candidate_data if id_o != id_c]
    blockers.extend(extra_cuboids)

    total, clear = 0, 0
    for p in tgt_pts:
        for q in cand_pts:
            try:
                ln = Line.ByStartPointEndPoint(p, q)
            except Exception:
                continue
            total += 1
            if blocked_by_any(ln, blockers):
                blocked_lines.append(ln)
            else:
                clear += 1
                clear_lines.append(ln)

    visibility = (float(clear) / total) if total > 0 else 0.0
    if visibility < vis_threshold:
        excluded.append(raw)
        report.append([id_c, "BLOCKED",
                       round(visibility * 100.0, 1),
                       clear, total, "-"])
    else:
        passed.append(raw)
        report.append([id_c, "PASS",
                       round(visibility * 100.0, 1),
                       clear, total, "-"])

OUT = [passed, excluded, report, clear_lines, blocked_lines]