// Revit-MCP send_code_to_revit 용 추출 스크립트 (modular ontology 호환)
// 호출 컨텍스트: AIGeneratedCode.CodeExecutor.Execute(Document document, object[] parameters)
//
// 동작
//   - 현재 Revit에서 선택된 객체를 그대로 revit/contexts_delta.json 으로 기록
//   - raw → delta 별도 변환 없음. 이 파일이 곧 ibe:ContextSurface 입력
//
// 추출 필드
//   element_id, stable_id, category, type_name, level
//   material_name, color_rgb, optical_properties{...solar/visible=null}
//   materials[] (풀세트: name, color_rgb, transparency, appearance_asset, thermal{...})
//   geometry {
//     coordinate_system, units,
//     bbox_min/max, size_m,
//     벽: wall_start/end, wall_length_m, wall_width_m, wall_height_m
//     창: insertion_point, facing(unit), hand(unit), host_id, host_category, symbol_width_m, symbol_height_m
//     공통: vertices(4점 폴리곤 m), normal_vector(unit, 외향), gross_area(m^2)
//   }
//
// 주의 — MCP 컴파일 타임아웃 회피용으로 식별자/공백을 최대한 짧게 유지함. 가독성보다 컴팩트 우선.
// 출력 경로 C:\Users\USER\Desktop\TestBuilding-Revit_OpenStudio_test\revit\contexts_delta.json

var _outPath=@"C:\Users\USER\Desktop\SampleBuilding-Revit_OpenStudio_test\revit\contexts_delta.json";
System.IO.Directory.CreateDirectory(System.IO.Path.GetDirectoryName(_outPath));
var sw=new System.IO.StreamWriter(_outPath,false,new System.Text.UTF8Encoding(false));
var u=new Autodesk.Revit.UI.UIDocument(document);
var ids=u.Selection.GetElementIds();
var ts=System.DateTime.Now.ToString("yyyy-MM-ddTHH:mm:ss");
// 옵션 B: Revit Internal(Project North) → True North 정렬 회전을 추출 단계에서 적용
// OSM은 Site 좌표계를 True North 기준으로 해석하므로 모든 좌표를 -pp.Angle 만큼 회전시켜야
// 본체(gbXML/OSM export에서 회전된 좌표) 와 같은 정렬을 갖는다.
var pp=document.ActiveProjectLocation.GetProjectPosition(Autodesk.Revit.DB.XYZ.Zero);
double tnA=pp.Angle, tnC=System.Math.Cos(tnA), tnS=System.Math.Sin(tnA);
System.Action<string> W=s=>sw.Write(s);
System.Action<string> J=s=>{if(s==null){sw.Write("null");return;}sw.Write('"');foreach(var c in s){if(c=='"')sw.Write("\\\"");else if(c=='\\')sw.Write("\\\\");else sw.Write(c);}sw.Write('"');};
System.Action<double> N=v=>sw.Write(v.ToString("0.######",System.Globalization.CultureInfo.InvariantCulture));
// 회전 적용 (Z 축 기준, 수평면 회전). z 는 회전 영향 없음. 위치·방향 벡터 동일 식.
System.Action<double,double,double> T=(x,y,z)=>{double xt=x*tnC+y*tnS,yt=-x*tnS+y*tnC;sw.Write("[");N(xt);sw.Write(",");N(yt);sw.Write(",");N(z);sw.Write("]");};
W("{\"schema_version\":\"2.0\",\"extracted_from\":{\"source\":\"Revit selection\",\"timestamp\":\"");W(ts);W("\",\"selected_count\":");W(ids.Count.ToString());W(",\"true_north_rotation_rad\":");N(tnA);W(",\"true_north_rotation_deg\":");N(tnA*180.0/System.Math.PI);W(",\"project_position_ew_ft\":");N(pp.EastWest);W(",\"project_position_ns_ft\":");N(pp.NorthSouth);W(",\"project_position_elev_ft\":");N(pp.Elevation);W("},\"coordinate_system\":{\"system\":\"TrueNorth\",\"units\":\"m\"},\"shading_objects\":[");
bool f=true;
foreach(var id in ids){
 var e=document.GetElement(id); if(e==null)continue;
 if(!f)W(","); f=false;
 W("{\"element_id\":");W(id.ToString());W(",\"stable_id\":");J(e.UniqueId);
 W(",\"category\":");J(e.Category!=null?e.Category.Name:null);
 W(",\"type_name\":");J(e.Name);
 string ln=null; var li=e.LevelId; if(li!=Autodesk.Revit.DB.ElementId.InvalidElementId){var lv=document.GetElement(li) as Autodesk.Revit.DB.Level; if(lv!=null) ln=lv.Name;}
 W(",\"level\":");J(ln);
 var mis=e.GetMaterialIds(false);
 string mn=null; int r=0,g=0,b=0,tp=0; double em=-1; bool tl=false; bool hm=false;
 W(",\"materials\":["); bool fm=true;
 foreach(var mi in mis){
  var m=document.GetElement(mi) as Autodesk.Revit.DB.Material; if(m==null)continue;
  if(!fm)W(","); fm=false;
  W("{\"name\":");J(m.Name);
  W(",\"color_rgb\":[");W(m.Color.Red.ToString());W(",");W(m.Color.Green.ToString());W(",");W(m.Color.Blue.ToString());W("]");
  W(",\"transparency\":");W(m.Transparency.ToString());
  double me=-1; bool mtl=false; string an=null;
  if(m.AppearanceAssetId!=Autodesk.Revit.DB.ElementId.InvalidElementId){var ae=document.GetElement(m.AppearanceAssetId) as Autodesk.Revit.DB.AppearanceAssetElement; if(ae!=null) an=ae.Name;}
  W(",\"appearance_asset\":");J(an);
  W(",\"thermal\":");
  var ti=m.ThermalAssetId;
  if(ti!=Autodesk.Revit.DB.ElementId.InvalidElementId){var te=document.GetElement(ti) as Autodesk.Revit.DB.PropertySetElement; if(te!=null){var ta=te.GetThermalAsset(); me=ta.Emissivity; mtl=ta.TransmitsLight;
   W("{\"asset_name\":");J(ta.Name);W(",\"conductivity\":");N(ta.ThermalConductivity);W(",\"specific_heat\":");N(ta.SpecificHeat);W(",\"density\":");N(ta.Density);W(",\"emissivity\":");N(me);W(",\"transmits_light\":");W(mtl?"true":"false");W("}");
  } else W("null");} else W("null");
  W("}");
  if(!hm){mn=m.Name;r=m.Color.Red;g=m.Color.Green;b=m.Color.Blue;tp=m.Transparency;em=me;tl=mtl;hm=true;}
 }
 W("]");
 W(",\"material_name\":");J(mn);
 W(",\"color_rgb\":"); if(!hm)W("null");else{W("[");W(r.ToString());W(",");W(g.ToString());W(",");W(b.ToString());W("]");}
 W(",\"optical_properties\":{\"solar_reflectance\":null,\"visible_reflectance\":null");
 if(em<0)W(",\"thermal_absorptance\":null"); else{W(",\"thermal_absorptance\":");N(em);}
 W(",\"transmittance\":");N(tp/100.0);
 W(",\"transmits_light\":");W(tl?"true":"false");
 W(",\"source\":\"revit_partial\",\"inferred_fields\":[]}");
 var bb=e.get_BoundingBox(null);
 W(",\"geometry\":{\"coordinate_system\":\"Project\",\"units\":\"m\"");
 if(bb!=null){W(",\"bbox_min\":");T(bb.Min.X*0.3048,bb.Min.Y*0.3048,bb.Min.Z*0.3048);W(",\"bbox_max\":");T(bb.Max.X*0.3048,bb.Max.Y*0.3048,bb.Max.Z*0.3048);W(",\"size_m\":");T((bb.Max.X-bb.Min.X)*0.3048,(bb.Max.Y-bb.Min.Y)*0.3048,(bb.Max.Z-bb.Min.Z)*0.3048);}
 var wl=e as Autodesk.Revit.DB.Wall;
 if(wl!=null){
  var lc=wl.Location as Autodesk.Revit.DB.LocationCurve; double hf=0;
  var hp=wl.get_Parameter(Autodesk.Revit.DB.BuiltInParameter.WALL_USER_HEIGHT_PARAM); if(hp!=null) hf=hp.AsDouble();
  if(lc!=null&&lc.Curve!=null){var p0=lc.Curve.GetEndPoint(0); var p1=lc.Curve.GetEndPoint(1);
   W(",\"wall_start\":");T(p0.X*0.3048,p0.Y*0.3048,p0.Z*0.3048);
   W(",\"wall_end\":");T(p1.X*0.3048,p1.Y*0.3048,p1.Z*0.3048);
   W(",\"wall_length_m\":");N(lc.Curve.Length*0.3048);
   W(",\"vertices\":[");T(p0.X*0.3048,p0.Y*0.3048,p0.Z*0.3048);W(",");T(p1.X*0.3048,p1.Y*0.3048,p1.Z*0.3048);W(",");T(p1.X*0.3048,p1.Y*0.3048,(p1.Z+hf)*0.3048);W(",");T(p0.X*0.3048,p0.Y*0.3048,(p0.Z+hf)*0.3048);W("]");
   W(",\"gross_area\":");N(lc.Curve.Length*0.3048*hf*0.3048);
  }
  W(",\"wall_width_m\":");N(wl.Width*0.3048);
  if(hf>0){W(",\"wall_height_m\":");N(hf*0.3048);}
  if(wl.Orientation!=null){W(",\"normal_vector\":");T(wl.Orientation.X,wl.Orientation.Y,wl.Orientation.Z);}
 }
 var fi=e as Autodesk.Revit.DB.FamilyInstance;
 if(fi!=null){
  var lp=fi.Location as Autodesk.Revit.DB.LocationPoint; Autodesk.Revit.DB.XYZ ins=(lp!=null)?lp.Point:null;
  if(ins!=null){W(",\"insertion_point\":");T(ins.X*0.3048,ins.Y*0.3048,ins.Z*0.3048);}
  var fc=fi.FacingOrientation; var hd=fi.HandOrientation;
  if(fc!=null){W(",\"facing\":");T(fc.X,fc.Y,fc.Z);}
  if(hd!=null){W(",\"hand\":");T(hd.X,hd.Y,hd.Z);}
  if(fi.Host!=null){W(",\"host_id\":");W(fi.Host.Id.ToString());W(",\"host_category\":");J(fi.Host.Category!=null?fi.Host.Category.Name:null);}
  double sw_=0,sh_=0; var sy=fi.Symbol;
  if(sy!=null){var ww=sy.get_Parameter(Autodesk.Revit.DB.BuiltInParameter.FAMILY_WIDTH_PARAM); var hh=sy.get_Parameter(Autodesk.Revit.DB.BuiltInParameter.FAMILY_HEIGHT_PARAM);
   if(ww!=null){sw_=ww.AsDouble();W(",\"symbol_width_m\":");N(sw_*0.3048);} if(hh!=null){sh_=hh.AsDouble();W(",\"symbol_height_m\":");N(sh_*0.3048);}}
  if(ins!=null&&hd!=null&&sw_>0&&sh_>0){double hw=sw_/2.0;
   // OSM shading 인식용: 창 외향(FacingOrientation) 방향으로 외벽 바깥면 + 1mm 평행 이동
   // Wall.Orientation은 wall이 그려진 방향/Flipped 상태에 따라 외부/내부가 바뀔 수 있으므로
   // window의 FacingOrientation(fc)을 외향 기준으로 사용. wall이 host이면 두께만 더한다.
   double offFt=0.001/0.3048; var out_=fc;
   var hostW=fi.Host as Autodesk.Revit.DB.Wall;
   if(hostW!=null){offFt+=hostW.Width/2.0;}
   double ox=offFt*out_.X, oy=offFt*out_.Y, oz=offFt*out_.Z;
   double x0=(ins.X-hw*hd.X+ox)*0.3048; double y0=(ins.Y-hw*hd.Y+oy)*0.3048; double x1=(ins.X+hw*hd.X+ox)*0.3048; double y1=(ins.Y+hw*hd.Y+oy)*0.3048; double zs=(ins.Z+oz)*0.3048; double zt=(ins.Z+sh_+oz)*0.3048;
   W(",\"vertices\":[");T(x0,y0,zs);W(",");T(x1,y1,zs);W(",");T(x1,y1,zt);W(",");T(x0,y0,zt);W("]");
   W(",\"gross_area\":");N(sw_*0.3048*sh_*0.3048);
   W(",\"normal_vector\":");T(out_.X,out_.Y,out_.Z);
  }
 }
 W("}}");
}
W("],\"next_step\":{\"command\":\"/build-knowledge\"}}");
sw.Flush(); sw.Close();
return "OK selected="+ids.Count;
