"""Only explicitly registered head operations can be invoked by a task."""

def handlers(package):
    if package == "koiforge_character":
        from custom_nodes import koiforge_character as impl
        return {
            "KFCPair": lambda **args: impl.Pair().run(**args),
            "KFCHead": lambda **args: impl.Head().run(**args),
            "KFCDetail": lambda **args: impl.Detail().run(**args),
            "KFCBody": lambda **args: impl.Body().run(**args),
            "KFCHair": lambda **args: impl.Hair().run(**args),
            "KFCTop": lambda **args: impl.Top().run(**args),
            "KFCBottom": lambda **args: impl.Bottom().run(**args),
            "KFCFootwear": lambda **args: impl.Footwear().run(**args),
            "KFCPublish": lambda **args: impl.Publish().run(**args),
        }
    if package == "koiforge_combo":
        from custom_nodes import koiforge_combo as impl
        return {
            "KFCBaldV2": lambda **args: impl.V2().run(**args),
            "KFCCrownFusion": lambda **args: impl.Fusion().run(**args),
            "KFCFlatLabels": lambda **args: impl.Labels().run(**args),
        }
    if package == "koiforge_m0_upload":
        from custom_nodes import koiforge_m0_upload as impl
        from custom_nodes.koiforge_m0_upload import modules
        return {
            "KFM0Pair": lambda **args: impl.Pair().execute(**args),
            "KFM0Head": lambda **args: impl.Head().execute(**args),
            "KFM0V2": lambda **args: impl.V2().execute(**args),
            "KFM0Fusion": lambda **args: impl.Fusion().run(**args),
            "KFM0Labels": lambda **args: impl.Labels().run(**args),
            "KFM0Detail": lambda **args: impl.Detail().execute(**args),
            "KFM0Body": lambda **args: impl.Body().execute(**args),
            "KFM0Hair": lambda **args: impl.Hair().execute(**args),
            "KFM0Top": lambda **args: impl.Top().execute(**args),
            "KFM0Bottom": lambda **args: impl.Bottom().execute(**args),
            "KFM0Footwear": lambda **args: impl.Footwear().execute(**args),
            "KFM0Source": lambda **args: modules.Source().run(**args),
            "KFM0Upstream": lambda **args: modules.Upstream().run(**args),
            "KFM0ModuleSave": lambda **args: modules.Save().run(**args),
            "KFM0Merge": lambda **args: modules.Merge().run(**args),
        }
    if package == "koiforge_kkm":
        from custom_nodes import koiforge_kkm as impl
        return {
            "KFKkmMaterials": lambda **args: impl.Material().run(**args),
            "KFKkmNativeFit": lambda **args: impl.Shape().run(**args),
            "KFKkmFinish": lambda **args: impl.Finish().run(**args),
        }
    if package == "koiforge_kkm_dual":
        from custom_nodes import koiforge_kkm_dual as impl
        return {
            "KFDualFit": lambda **args: impl.DualFit().run(**args),
            "KFDualColor": lambda **args: impl.EarColor().run(**args),
        }
    if package == "koiforge_kkm_earless":
        from custom_nodes import koiforge_kkm_earless as impl
        return {
            "KFEarlessCheck": lambda **args: impl.RemoveEars().run(**args),
            "KFEarColorSource": lambda **args: impl.EarColor().run(**args),
        }
    if package == "koiforge_kkm_region":
        from custom_nodes import koiforge_kkm_region as impl
        return {
            "KFRegionTexture": lambda **args: impl.RegionTexture().run(**args),
            "KFRegionFit": lambda **args: impl.RegionFit().run(**args),
            "KFRegionColor": lambda **args: impl.EarColor().run(**args),
        }
    if package == "koiforge_kkm_v2":
        from custom_nodes import koiforge_kkm_v2 as impl
        return {
            "KF2Source": lambda **args: impl.Source().run(**args),
            "KF2Check": lambda **args: impl.Check().run(**args),
            "KF2Fit": lambda **args: impl.Fit().run(**args),
            "KF2Texture": lambda **args: impl.Texture().run(**args),
            "KF2EarDraft": lambda **args: impl.EarDraft().run(**args),
            "KF2Ears": lambda **args: impl.Ears().run(**args),
            "KF2LidDraft": lambda **args: impl.LidDraft().run(**args),
            "KF2Lids": lambda **args: impl.Lids().run(**args),
            "KF2Output": lambda **args: impl.Output().run(**args),
            "KF2Inspect": lambda **args: impl.Inspect().run(**args),
        }
    if package == "koiforge_kkm_width":
        from custom_nodes import koiforge_kkm_width as impl
        return {
            "KFWidthFit": lambda **args: impl.WidthFit().run(**args),
        }
    raise ValueError("未知的头壳操作组 " + package)
