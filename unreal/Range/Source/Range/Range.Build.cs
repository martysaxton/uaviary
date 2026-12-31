using UnrealBuildTool;

public class Range : ModuleRules
{
    public Range(ReadOnlyTargetRules Target) : base(Target)
    {
        PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
        PrivateDependencyModuleNames.AddRange(new string[] { "Core", "CoreUObject", "Engine", "UaviaryViewer" });
    }
}
