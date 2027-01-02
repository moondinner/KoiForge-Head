using System;
using System.IO;
using System.Collections;
using UnityEngine;
using BepInEx;
using KKAPI.Maker;
[BepInPlugin("koiforge.k05.tonetest","KoiForge K05 tone check","1.0.0")]
[BepInProcess("Koikatu.exe")]
public class SkinCheck : BaseUnityPlugin {
 string root;
 ChaControl c;
 Camera cam;
 ChaCustom.CvsBodyAll ui;
 float deadline;
 bool done;
 void Awake(){
  root=Environment.GetEnvironmentVariable("KF05_TONE_TEST");
  if(String.IsNullOrEmpty(root)||!File.Exists(Path.Combine(root,"request")))return;
  Log("started "+Application.unityVersion); Application.runInBackground=true;
  deadline=Time.realtimeSinceStartup+1100;StartCoroutine(Watch());
 }
 void Log(string s){File.AppendAllText(Path.Combine(root,"status.txt"),Time.realtimeSinceStartup.ToString("F1")+" "+s+"\n");}
 void Update(){
  if(deadline>0 && !done && Time.realtimeSinceStartup>deadline){Log("timeout "+UnityEngine.SceneManagement.SceneManager.GetActiveScene().name);done=true;Application.Quit();}
 }
 IEnumerator Watch(){
  var run=Test();
  while(true){
   object value=null;
   try {if(!run.MoveNext())break; value=run.Current;}
   catch(Exception e){Log("ERROR "+e);break;}
   yield return value;
  }
  done=true;Log("end");Application.Quit();
 }
 string RGB(Color v){return ColorUtility.ToHtmlStringRGB(v);}
 void Snap(string label,float angle){
  var face=(SkinnedMeshRenderer)c.rendFace;
  var mesh=new Mesh();face.BakeMesh(mesh);mesh.RecalculateBounds();
  var t=face.transform;
  var pts=mesh.vertices;
  var b=new Bounds(t.TransformPoint(pts[0]),Vector3.zero);
  foreach(var point in pts)b.Encapsulate(t.TransformPoint(point));
  Destroy(mesh);
  var flags=cam.clearFlags;var bg=cam.backgroundColor;var pos=cam.transform.position;var rot=cam.transform.rotation;var rect=cam.rect;
  float fov=cam.fieldOfView,near=cam.nearClipPlane,aspect=cam.aspect;
  var orig=cam.targetTexture;var old=RenderTexture.active;
  const int size=800;
  var rt=RenderTexture.GetTemporary(size,size,24,RenderTextureFormat.ARGB32);
  var pic=new Texture2D(size,size,TextureFormat.RGB24,false);
  try{
   var look=b.center-Vector3.up*b.size.y*.105f;
   var front=Quaternion.AngleAxis(angle,Vector3.up)*c.transform.forward;
   RenderTexture.active=rt;GL.Clear(true,true,Color.black);RenderTexture.active=old;cam.targetTexture=rt;cam.rect=new Rect(0,0,1,1);cam.aspect=1f;
   cam.fieldOfView=21f;cam.nearClipPlane=.015f;
   cam.transform.position=look+front*b.size.y*4.28f;
   cam.transform.rotation=Quaternion.LookRotation(-front,Vector3.up);
   cam.clearFlags=CameraClearFlags.SolidColor;cam.backgroundColor=Color.black;cam.Render();cam.Render();cam.Render();RenderTexture.active=rt;
   pic.ReadPixels(new Rect(0,0,size,size),0,0);pic.Apply();
   File.WriteAllBytes(Path.Combine(root,label+".png"),pic.EncodeToPNG());
   Log(label+" "+b+" camera "+cam.transform.position+" skin="+RGB(c.fileBody.skinMainColor)+"/"+RGB(c.fileBody.skinSubColor)+" face="+face.sharedMaterial.shader.name+" body="+c.rendBody.sharedMaterial.shader.name+" slot0="+face.sharedMesh.GetTriangles(0).Length/3+" id="+c.fileFace.headId);
  } finally{
   cam.clearFlags=flags;cam.backgroundColor=bg;cam.transform.position=pos;cam.transform.rotation=rot;cam.targetTexture=orig;
   cam.rect=rect;cam.aspect=aspect;cam.fieldOfView=fov;cam.nearClipPlane=near;
   RenderTexture.active=old;RenderTexture.ReleaseTemporary(rt);Destroy(pic);
  }
 }
 IEnumerator Test(){
  while(!MakerAPI.InsideAndLoaded)yield return new WaitForSecondsRealtime(.5f);
  yield return new WaitForSecondsRealtime(2f);
  c=MakerAPI.GetCharacterControl();
  cam=MakerAPI.GetMakerBase().customCtrl.customCap.camMain;
  foreach(var o in Resources.FindObjectsOfTypeAll<ChaCustom.CvsBodyAll>())if(o.gameObject.scene.IsValid())ui=o;
  Log("ready "+c.name+" camera "+cam+" ui "+ui);


  int seq=0;
  string active="";
  while(true){
   var file=Path.Combine(root,"req"+seq+".txt");
   if(!File.Exists(file)){yield return new WaitForSecondsRealtime(.1f);continue;}
   string raw=null;try{raw=File.ReadAllText(file);}catch(IOException){} if(String.IsNullOrEmpty(raw)){yield return new WaitForSecondsRealtime(.15f);continue;} var req=raw.Trim().Split(' ');
   if(req[0]=="end")break;
   string role=req[0], tag=req[1];
   if(!System.Text.RegularExpressions.Regex.IsMatch(role,"^[a-z0-9_]{1,32}$"))throw new Exception("role");
   if(active!=role){
    int id=-1;
    foreach(var row in c.lstCtrl.GetCategoryInfo((ChaListDefine.CategoryNo)100)){
     string ab=row.Value.GetInfo(ChaListDefine.KeyType.MainAB).ToLowerInvariant();
     if(ab.EndsWith("/kf05_palette_"+role+".unity3d"))id=row.Key;
    }
    if(id<0)throw new Exception("unresolved "+role);
    c.ChangeHead(id,true);c.ChangeEyesBlinkFlag(false);c.ChangeEyesPtn(0,false);c.ChangeMouthPtn(0,false);
    c.ChangeLookNeckPtn(3,0f);c.ChangeLookEyesPtn(3);c.UpdateShapeFace();
    yield return new WaitForSecondsRealtime(1.3f);
    if(c.fileFace.headId!=id || ((SkinnedMeshRenderer)c.rendFace).sharedMesh.GetTriangles(0).Length!=14598)throw new Exception("head mismatch");
    active=role;
   }
   Color main,sub;
   if(!ColorUtility.TryParseHtmlString("#"+req[2],out main)||!ColorUtility.TryParseHtmlString("#"+req[3],out sub))throw new Exception("tone");
   ui.UpdateSkinMainColor(main);ui.UpdateSkinSubColor(sub);
   c.ChangeEyesOpenMax(1f);
   yield return new WaitForSecondsRealtime(.65f);
   foreach(var go in c.objHair)if(go!=null)foreach(var rd in go.GetComponentsInChildren<Renderer>(true))rd.enabled=false;
   string prefix=role+"_"+tag;
   Snap(prefix,0);Snap(prefix+"_side",35);
   if(req[4]=="save"){
    try{Save(role,prefix);}catch(Exception ex){Log("CARDERROR "+ex);}
   }
   File.WriteAllText(Path.Combine(root,"done"+seq+".txt"),RGB(c.fileBody.skinMainColor)+" "+RGB(c.fileBody.skinSubColor));
   seq++;
  }
  Log("complete");
 }
 void Save(string role,string prefix){
  var file=c.chaFile;
  var a=file.pngData;var b=file.facePngData;
  try{
   var pic=File.ReadAllBytes(Path.Combine(root,prefix+".png"));
   file.pngData=pic;file.facePngData=pic;
   string dest=Path.Combine(root,prefix+"_card.png");
   using(var stream=new FileStream(dest,FileMode.CreateNew,FileAccess.Write)){
    if(!file.SaveCharaFile(stream,true))throw new Exception("save");
   }
   var read=new ChaFileControl();
   using(var stream=File.OpenRead(dest)){
    if(!read.LoadCharaFile(stream,false,true))throw new Exception("load");
   }
   Log("CARD "+role+" saved "+read.custom.face.headId+" original="+c.fileFace.headId+" "+RGB(read.custom.body.skinMainColor)+"/"+RGB(read.custom.body.skinSubColor));
  }finally{file.pngData=a;file.facePngData=b;}
 }
}
