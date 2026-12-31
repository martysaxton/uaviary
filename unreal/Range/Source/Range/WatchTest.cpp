#include "Misc/AutomationTest.h"

#if WITH_DEV_AUTOMATION_TESTS
#include "Engine/TargetPoint.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "GameFramework/GameModeBase.h"
#include "GameFramework/WorldSettings.h"
#include "HAL/FileManager.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Tests/AutomationCommon.h"
#include "UaviaryViewer.h"

/** Watches a recording the way another project does: only through the public header, in a level and game mode of its own. */
IMPLEMENT_SIMPLE_AUTOMATION_TEST(FWatchFromAnotherProjectTest, "Uaviary.Viewer.FromAnotherProject",
	EAutomationTestFlags::EditorContext | EAutomationTestFlags::ProductFilter)
bool FWatchFromAnotherProjectTest::RunTest(const FString&)
{
	const FString Flights = FPaths::ConvertRelativePathToFull(FPaths::AutomationTransientDir() / TEXT("UaviaryHost"));
	IFileManager::Get().DeleteDirectory(*Flights, false, true);
	auto Save = [&](const TCHAR* Name, const TCHAR* Text)
	{
		FFileHelper::SaveStringToFile(Text, *(Flights / TEXT("hop") / Name), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
	};
	// Two seconds: up 1 m and 2 m north. The digests were made with Python's hashlib.
	Save(TEXT("track.csv"), TEXT("sim_ns,north,east,down,qw,qx,qy,qz,v_north,v_east,v_down\n3000000000,0,0,0,1,0,0,0,0,0,0\n5000000000,2,0,-1,1,0,0,0,1,0,-0.5\n"));
	Save(TEXT("commands.jsonl"), TEXT(""));
	Save(TEXT("decisions.jsonl"), TEXT(""));
	Save(TEXT("recording.json"), TEXT(R"({"schema": 1, "run_id": "hop", "vehicle": "x650", "platform": "linux-x86_64", "started_utc": "2027-01-01T12:00:00.000+00:00",
		"status": "pass", "reason": null, "course": null, "body_height_m": 0.2, "wheelbase_m": 0.65, "contacts": [], "files": {
		"track.csv": "f76df85263ccb5382189c25757c1fe0652a1becd80180cc434a34147e3d09b0b",
		"commands.jsonl": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
		"decisions.jsonl": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"}})"));

	FTestWorldWrapper Wrapper;
	Wrapper.CreateTestWorld(EWorldType::Game);
	UWorld& World = *Wrapper.GetTestWorld();
	World.GetWorldSettings()->DefaultGameMode = AGameModeBase::StaticClass();
	Wrapper.BeginPlayInTestWorld();
	auto OneSecond = [&] { for (int32 I = 0; I < 20; ++I) Wrapper.TickTestWorld(.05f); };

	const TArray<UaviaryViewer::FRun> Runs = UaviaryViewer::ListFlights(Flights);
	if (!TestTrue(TEXT("One flight to offer"), Runs.Num() == 1 && Runs[0].Problem.IsEmpty())) return false;
	UaviaryViewer::FWatch Options;
	Options.Folder = Runs[0].Folder;
	Options.Ground = FVector(100., 0., 1000.);
	Options.Drone = ATargetPoint::StaticClass();
	FString Error;
	if (!TestTrue(TEXT("Opened: ") + Error, UaviaryViewer::Watch(World, Options, Error))) return false;
	TestTrue(TEXT("Open"), UaviaryViewer::IsWatching(World));
	const TActorIterator<ATargetPoint> Drone(&World);
	if (!TestTrue(TEXT("The project's own drone is shown"), bool(Drone))) return false;
	TestTrue(TEXT("On the ground at first"), Drone->GetActorLocation().Equals({100., 0., 1020.}, .01));
	OneSecond();
	TestTrue(TEXT("It flies the recorded path"), Drone->GetActorLocation().Equals({200., 0., 1070.}, .1));
	UaviaryViewer::SetCovered(World, true);
	OneSecond();
	TestTrue(TEXT("It waits behind the project's menu"), Drone->GetActorLocation().Equals({200., 0., 1070.}, .1));
	UaviaryViewer::SetCovered(World, false);
	OneSecond();
	TestTrue(TEXT("Up to the end"), Drone->GetActorLocation().Equals({300., 0., 1120.}, .1));
	UaviaryViewer::Close(World);
	TestFalse(TEXT("Closed"), UaviaryViewer::IsWatching(World) || bool(TActorIterator<ATargetPoint>(&World)));

	IFileManager::Get().Delete(*(Options.Folder / TEXT("track.csv")));
	TestFalse(TEXT("A recording with a missing file"), UaviaryViewer::Watch(World, Options, Error));
	TestEqual(TEXT("It is named"), Error, FString(TEXT("missing: track.csv")));
	return true;
}
#endif
