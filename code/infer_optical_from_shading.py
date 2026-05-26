#!/usr/bin/env python3
"""
contexts_delta.json (schema 2.0) 보강 스크립트.

C# 추출 직후, 다음 빈 필드를 채워서 modular ontology
(ontology/modular_building_context_schema.ttl) 에 그대로 매핑되도록 만든다.

채우는 것
---------
1) 광학 4변수 중 null 인 두 개 (solar_reflectance, visible_reflectance)
   - 재질명 키워드 + 휘도 L = (0.299R + 0.587G + 0.114B)/255 기반 휴리스틱
   - 투명재(transmits_light=true): 이중유리 통상값 고정
   - inferred_fields / inference_rationale / source 갱신
2) ontology 매핑용 필드
   - preset_key       — material_name → "brick"/"glass"/"concrete"/"metal"/"wood"/"paint"/"vegetation"/"unknown"
   - semantic_type    — category → "ContextWall"/"ContextWindow"/"ContextRoof"/"ContextElement"
   - shading_surface_type — 기본 "ShadingSurface" (창처럼 투과 일정한 객체도 동일, transmittance schedule은 BEM 측에서 처리)
   - display_name     — type_name + material_name 기반 사람 친화 라벨

사용
----
    python code/infer_optical_from_shading.py [path]
    (default: revit/contexts_delta.json)
"""
import json
import re
import sys
from datetime import datetime
from pathlib import Path


# ── 광학 추정 ────────────────────────────────────────────────────────
def luminance(rgb):
    r, g, b = rgb
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255.0


def infer_optical(name, rgb, transmits, transmittance):
    L = luminance(rgb) if rgb else 0.4
    n = (name or '').lower()
    if transmits or (transmittance and transmittance > 0.05):
        return 0.10, 0.12, "transmits_light=true (glass-like) → IBE clear double-pane 통상값"
    if 'brick' in n or '벽돌' in n:
        return round(0.18 + 0.20 * L, 2), round(0.20 + 0.25 * L, 2), \
               f"brick 키워드, L={L:.2f} → 적-갈색 벽돌 통상 0.25~0.35"
    if 'concrete' in n or '콘크리트' in n:
        return round(0.15 + 0.35 * L, 2), round(0.15 + 0.45 * L, 2), \
               f"concrete 키워드, L={L:.2f} → 명도 보정"
    if 'metal' in n or 'aluminum' in n or 'steel' in n:
        return round(0.20 + 0.40 * L, 2), round(0.20 + 0.45 * L, 2), \
               f"metal 키워드, L={L:.2f}"
    if 'paint' in n or 'white' in n:
        return round(0.30 + 0.40 * L, 2), round(0.30 + 0.50 * L, 2), \
               f"paint 키워드, L={L:.2f}"
    if 'wood' in n or 'timber' in n:
        return round(0.15 + 0.20 * L, 2), round(0.15 + 0.25 * L, 2), \
               f"wood 키워드, L={L:.2f}"
    if 'vegetation' in n or 'grass' in n or 'tree' in n:
        return 0.25, 0.25, "vegetation 키워드 → 식생 통상값"
    return round(0.10 + 0.40 * L, 2), round(0.10 + 0.55 * L, 2), \
           f"키워드 미매칭, L={L:.2f} 기반 일반식"


# ── ontology 매핑 ─────────────────────────────────────────────────────
def preset_key_from_material(name):
    n = (name or '').lower()
    if 'glass' in n or '유리' in n:
        return 'glass'
    if 'brick' in n or '벽돌' in n:
        return 'brick'
    if 'concrete' in n or '콘크리트' in n:
        return 'concrete'
    if 'metal' in n or 'aluminum' in n or 'steel' in n:
        return 'metal'
    if 'wood' in n or 'timber' in n:
        return 'wood'
    if 'paint' in n or 'white' in n:
        return 'paint'
    if 'vegetation' in n or 'grass' in n or 'tree' in n:
        return 'vegetation'
    return 'unknown'


def semantic_type_from_category(category, transmits_light=False):
    c = (category or '').lower()
    if 'wall' in c:
        return 'ContextWall'
    if 'window' in c:
        return 'ContextWindow'
    if 'roof' in c or 'ceiling' in c:
        return 'ContextRoof'
    if 'floor' in c:
        return 'ContextFloor'
    return 'ContextElement'


def display_name_from(type_name, material_name, category, element_id):
    parts = []
    if material_name:
        parts.append(material_name)
    if type_name and type_name != material_name:
        parts.append(f"({type_name})")
    if category:
        parts.append(category)
    parts.append(f"#{element_id}")
    name = ' '.join(parts) if parts else f"element_{element_id}"
    # OSM/IDF는 콤마를 필드 구분자로 해석함 — 콤마는 금지
    return name.replace(',', '')


# ── main ──────────────────────────────────────────────────────────────
def main(path):
    p = Path(path)
    d = json.loads(p.read_text(encoding='utf-8'))
    objs = d.get('shading_objects', [])

    # 재질별로 광학 추정 1회
    uniq = {}
    for o in objs:
        mn = o.get('material_name')
        if mn and mn not in uniq:
            uniq[mn] = {
                'rgb': o.get('color_rgb'),
                'transmits': o['optical_properties'].get('transmits_light'),
                'transmittance': o['optical_properties'].get('transmittance'),
            }
    est = {mn: infer_optical(mn, v['rgb'], v['transmits'], v['transmittance'])
           for mn, v in uniq.items()}

    print("=" * 72)
    print("[/extract-bim] contexts_delta.json 보강 — 광학 4변수 + ontology 매핑")
    print("=" * 72)
    for mn, v in uniq.items():
        sr, vr, why = est[mn]
        print(f"\n[추정] material='{mn}'  RGB={v['rgb']}  transmits_light={v['transmits']}")
        print(f"   solar_reflectance   = {sr}")
        print(f"   visible_reflectance = {vr}")
        print(f"   preset_key          = {preset_key_from_material(mn)}")
        print(f"   근거: {why}")

    n_opt, n_meta = 0, 0
    for o in objs:
        mn = o.get('material_name')
        # 광학 보강
        if mn in est:
            op = o.setdefault('optical_properties', {})
            sr, vr, why = est[mn]
            inferred = []
            if op.get('solar_reflectance') is None:
                op['solar_reflectance'] = sr
                inferred.append('solar_reflectance')
            if op.get('visible_reflectance') is None:
                op['visible_reflectance'] = vr
                inferred.append('visible_reflectance')
            if inferred:
                op['inferred_fields'] = inferred
                op['inference_rationale'] = why
                op['source'] = 'revit_partial + llm_inferred'
                n_opt += 1
        # ontology 매핑 메타
        if 'preset_key' not in o:
            o['preset_key'] = preset_key_from_material(mn)
            n_meta += 1
        op_now = o.get('optical_properties', {})
        if 'semantic_type' not in o:
            o['semantic_type'] = semantic_type_from_category(
                o.get('category'), op_now.get('transmits_light', False))
        if 'shading_surface_type' not in o:
            # OSM ShadingSurfaceGroup이 허용하는 값: Site / Building / Space
            # 주변 건물(context surfaces)이므로 Site로 분류
            o['shading_surface_type'] = 'Site'
        if 'display_name' not in o:
            o['display_name'] = display_name_from(
                o.get('type_name'), mn, o.get('category'), o.get('element_id'))

    d.setdefault('extracted_from', {})['augmentation_timestamp'] = \
        datetime.now().strftime('%Y-%m-%dT%H:%M:%S')
    d['extracted_from']['augmented_materials'] = list(est.keys())

    p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding='utf-8')

    print("\n" + "=" * 72)
    print(f"[/extract-bim] 보강 완료")
    print(f"   광학 변수 보강 객체: {n_opt}/{len(objs)}")
    print(f"   ontology 매핑 필드 추가 객체: {n_meta}/{len(objs)}")
    print(f"   재질 종류: {len(est)} ({', '.join(est.keys())})")
    print(f"   파일: {p}")
    print("=" * 72)


if __name__ == '__main__':
    project_root = Path(__file__).resolve().parent.parent
    default = project_root / 'revit' / 'contexts_delta.json'
    if not default.exists():
        # 구버전 호환: 루트에 있던 경우 폴백
        legacy = project_root / 'contexts_delta.json'
        if legacy.exists():
            default = legacy
    main(sys.argv[1] if len(sys.argv) > 1 else default)
