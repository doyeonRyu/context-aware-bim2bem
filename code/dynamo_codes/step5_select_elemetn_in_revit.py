import clr
clr.AddReference('RevitAPI')
clr.AddReference('RevitServices')
from Autodesk.Revit.DB import ElementId
from RevitServices.Persistence import DocumentManager
from System.Collections.Generic import List

doc = DocumentManager.Instance.CurrentDBDocument
uidoc = DocumentManager.Instance.CurrentUIApplication.ActiveUIDocument

# IN[0]에 Element 객체 리스트가 들어옴
elements = IN[0]
element_ids = List[ElementId]()

for e in elements:
    # Dynamo Element를 Revit Element로 변환 후 ID 추출
    try:
        # Dynamo wrapper인 경우
        element_ids.Add(e.InternalElement.Id)
    except:
        try:
            # 이미 Revit Element인 경우
            element_ids.Add(e.Id)
        except:
            # 혹시 정수 ID가 섞여있는 경우
            element_ids.Add(ElementId(int(e)))

# Revit UI에서 실제로 선택
uidoc.Selection.SetElementIds(element_ids)

OUT = "선택 완료: {} 개".format(len(element_ids))