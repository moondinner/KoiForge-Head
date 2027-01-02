using System;
using System.IO;
using UnityEditor;
using UnityEngine;

public static class BuildHeadShaders {
    [MenuItem("Tools/KoiForge Head/Build Windows shaders")]
    public static void Build() {
        var iris = AssetDatabase.LoadAssetAtPath<Shader>("Assets/FixedIrisGaze.shader");
        var skin = Shader.Find("Unlit/Texture");
        if (!iris || !skin) throw new Exception("Use a built-in pipeline project with Assets/FixedIrisGaze.shader");
        var dir = "Built";
        Directory.CreateDirectory(dir);
        var builds = new AssetBundleBuild[2];
        for (int i = 0; i < 2; i++) {
            var id = i == 0 ? "fixed_iris_gaze" : "opaque_shader";
            var path = AssetDatabase.GenerateUniqueAssetPath("Assets/" + id + ".mat");
            AssetDatabase.CreateAsset(new Material(i == 0 ? iris : skin), path);
            builds[i] = new AssetBundleBuild {
                assetBundleName = id + ".bundle",
                assetNames = i == 0 ? new [] {path, "Assets/FixedIrisGaze.shader"} : new [] {path}
            };
        }
        if (BuildPipeline.BuildAssetBundles(dir, builds, BuildAssetBundleOptions.ChunkBasedCompression, BuildTarget.StandaloneWindows64) == null)
            throw new Exception("AssetBundle build failed");
    }
}
