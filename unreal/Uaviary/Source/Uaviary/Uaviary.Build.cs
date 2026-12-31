using UnrealBuildTool;

public class Uaviary : ModuleRules
{
    public Uaviary(ReadOnlyTargetRules Target) : base(Target)
    {
        PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
        bEnableExceptions = true; // AirSim's headers throw

        PublicDependencyModuleNames.AddRange(new string[] { "Core", "CoreUObject", "Engine", "Json" });
        PrivateDependencyModuleNames.AddRange(new string[] { "AirSim", "Landscape", "Projects", "UMG" }); // UMG for AirSim's HUD header

        RuntimeDependencies.Add("$(PluginDir)/Resources/aircraft.json", StagedFileType.UFS);
        RuntimeDependencies.Add("$(PluginDir)/Resources/x650.json", StagedFileType.UFS);
    }
}
