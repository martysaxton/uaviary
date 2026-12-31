using UnrealBuildTool;

public class UaviaryViewer : ModuleRules
{
    public UaviaryViewer(ReadOnlyTargetRules Target) : base(Target)
    {
        PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;

        PublicDependencyModuleNames.AddRange(new string[] { "Core", "CoreUObject", "Engine" });
        PrivateDependencyModuleNames.AddRange(new string[] { "InputCore", "Json", "Slate", "SlateCore", "Uaviary", "UMG" });
        AddEngineThirdPartyPrivateStaticDependencies(Target, "OpenSSL"); // SHA-256, to notice damaged files
    }
}
