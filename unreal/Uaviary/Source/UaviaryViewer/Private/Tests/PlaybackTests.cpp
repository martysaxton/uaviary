#include "SampleFlight.h"

#if WITH_DEV_AUTOMATION_TESTS
#include "Components/BoxComponent.h"
#include "Components/SceneCaptureComponent2D.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/Engine.h"
#include "Engine/GameInstance.h"
#include "Engine/GameViewportClient.h"
#include "Engine/StaticMesh.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "Framework/Application/SlateApplication.h"
#include "GameFramework/GameModeBase.h"
#include "GameFramework/PlayerController.h"
#include "GameFramework/PlayerStart.h"
#include "GameFramework/WorldSettings.h"
#include "Misc/CommandLine.h"
#include "Slate/SceneViewport.h"
#include "Tests/AutomationCommon.h"
#include "UaviaryViewer.h"
#include "UObject/UObjectIterator.h"
#include "ViewerHud.h"
#include "ViewerSubsystem.h"
#include "Widgets/SViewport.h"

using ViewerTests::FSampleFlight;

namespace
{
	/** A running level with a floor at 50 cm and a player start above it. */
	struct FLevel
	{
		FTestWorldWrapper Wrapper;
		UWorld* World = nullptr;
		UViewerSubsystem* Viewer = nullptr;

		FLevel()
		{
			Wrapper.CreateTestWorld(EWorldType::Game);
			World = Wrapper.GetTestWorld();
			World->GetWorldSettings()->DefaultGameMode = AGameModeBase::StaticClass();
			AActor* Floor = World->SpawnActor<AActor>();
			UBoxComponent* Box = NewObject<UBoxComponent>(Floor);
			Floor->SetRootComponent(Box);
			Box->SetBoxExtent({5000., 5000., 25.});
			Box->SetCollisionProfileName(TEXT("BlockAll"));
			Box->SetWorldLocation({0., 0., 25.});
			Box->RegisterComponent();
			World->SpawnActor<APlayerStart>(FVector(300., 0., 200.), FRotator::ZeroRotator);
			Wrapper.BeginPlayInTestWorld();
			Viewer = World->GetSubsystem<UViewerSubsystem>();
		}

		int32 Actors() const
		{
			int32 Count = 0;
			for (TActorIterator<AActor> It(World); It; ++It) ++Count;
			return Count;
		}
	};

	FBox Bounds(const AActor& Actor, const TCHAR* Mesh)
	{
		FBox Box(ForceInit);
		TInlineComponentArray<UStaticMeshComponent*> Parts(&Actor);
		for (const UStaticMeshComponent* Part : Parts)
		{
			if (Part->GetStaticMesh() && Part->GetStaticMesh()->GetName() == Mesh) Box += Part->Bounds.GetBox();
		}
		return Box;
	}
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FViewerPlaysTest, "Uaviary.Viewer.PlaysFromStartToEnd", ViewerTests::Flags)
bool FViewerPlaysTest::RunTest(const FString&)
{
	FLevel Level;
	const int32 Before = Level.Actors();
	const FString Folder = ViewerTests::Folder(TEXT("play"));
	FString Error;
	for (const bool bDecisions : {true, false})
	{
		FSampleFlight Sample;
		Sample.bDecisions = Sample.bCourse = bDecisions;
		Sample.Write(Folder / TEXT("only"));
		FSampleFlight::Save(Folder / TEXT("samples.json"), TEXT("{\"schema\": 1, \"runs\": [{\"folder\": \"only\", \"title\": \"The only one\"}]}"));
		TArray<UaviaryViewer::FRun> Runs;
		if (!TestTrue(TEXT("Listed: ") + Error, UaviaryViewer::ListSamples(Folder / TEXT("samples.json"), Runs, Error) && Runs.Num() == 1)) return false;
		UaviaryViewer::FWatch Options;
		Options.Folder = Runs[0].Folder;
		if (!TestTrue(TEXT("Opened: ") + Error, UaviaryViewer::Watch(*Level.World, Options, Error))) return false;
		const AActor* Drone = Level.Viewer->Drone();
		int32 Frames = 0;
		double Last = Level.Viewer->Time();
		TestEqual(TEXT("From the start"), Last, ViewerTests::StartS, 1e-9);
		for (; Frames < 400 && Level.Viewer->Time() < ViewerTests::EndS - 1e-9; ++Frames)
		{
			Level.Wrapper.TickTestWorld(1.f / 30.f);
			const double T = Level.Viewer->Time();
			TestTrue(TEXT("Time moves on"), T > Last);
			Last = T;
			const FVector Ned = FSampleFlight::Position(T);
			const FVector Expected = FVector(300., 0., 50.) + FVector(Ned.X, Ned.Y, .2 - Ned.Z) * 100.;
			TestTrue(FString::Printf(TEXT("On the recorded path at %g s"), T), Drone->GetActorLocation().Equals(Expected, .5));
			TestTrue(TEXT("Facing east"), Drone->GetActorRotation().Equals(FRotator(0., 90., 0.), .1));
		}
		TestEqual(TEXT("To the end, in as many seconds"), Frames / 30., ViewerTests::EndS - ViewerTests::StartS, .1);
		Level.Wrapper.TickTestWorld(1.f / 30.f);
		TestEqual(TEXT("And no farther"), Level.Viewer->Time(), ViewerTests::EndS, 1e-9);
		Level.Viewer->Act(EViewerAction::PlayPause);
		TestEqual(TEXT("Playing again starts over"), Level.Viewer->Time(), ViewerTests::StartS, 1e-9);
	}
	UaviaryViewer::Close(*Level.World);
	TestFalse(TEXT("Closed"), UaviaryViewer::IsWatching(*Level.World));
	TestEqual(TEXT("Nothing stays in the level"), Level.Actors(), Before);
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FViewerContactTest, "Uaviary.Viewer.StopsAtTheFirstContact", ViewerTests::Flags)
bool FViewerContactTest::RunTest(const FString&)
{
	FLevel Level;
	FSampleFlight Sample;
	Sample.Contacts = {{10.013, TEXT("Sphere1")}, {10.06, TEXT("Sphere1")}, {12., TEXT("Floor")}};
	UaviaryViewer::FWatch Options;
	Options.Folder = ViewerTests::Folder(TEXT("contact"));
	Sample.Write(Options.Folder);
	int32 Closed = 0;
	Options.OnClosed.BindLambda([&] { ++Closed; });
	FString Error;
	if (!TestTrue(TEXT("Opened: ") + Error, UaviaryViewer::Watch(*Level.World, Options, Error))) return false;
	auto Play = [&] { for (int32 I = 0; I < 300; ++I) Level.Wrapper.TickTestWorld(1.f / 30.f); };
	Play();
	TestEqual(TEXT("Stops at the touch"), Level.Viewer->Time(), 10.013, 1e-9);
	Level.Viewer->Act(EViewerAction::PlayPause);
	UaviaryViewer::SetCovered(*Level.World, true);
	Play();
	Level.Viewer->Act(EViewerAction::Close);
	TestEqual(TEXT("Nothing happens behind a menu"), Level.Viewer->Time(), 10.013, 1e-9);
	TestTrue(TEXT("Not even closing"), UaviaryViewer::IsWatching(*Level.World));
	UaviaryViewer::SetCovered(*Level.World, false);
	Play();
	TestEqual(TEXT("Then on to the end"), Level.Viewer->Time(), ViewerTests::EndS, 1e-9);
	Level.Viewer->Act(EViewerAction::JumpFirstContact);
	TestEqual(TEXT("Back to the touch"), Level.Viewer->Time(), 10.013, 1e-9);
	Level.Viewer->Act(EViewerAction::JumpLowestClearance);
	TestEqual(TEXT("To where it was closest"), Level.Viewer->Time(), 10., 1e-6);
	Level.Viewer->Act(EViewerAction::NextDecision);
	TestEqual(TEXT("To the next decision"), Level.Viewer->Time(), 10.5, 1e-9);
	Level.Viewer->Act(EViewerAction::Close);
	TestEqual(TEXT("The game hears that it was closed"), Closed, 1);
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FViewerKeysTest, "Uaviary.Viewer.KeysAndCamera", ViewerTests::Flags)
bool FViewerKeysTest::RunTest(const FString&)
{
	FLevel Level;
	// A person at the screen.
	FWorldContext& Context = *GEngine->GetWorldContextFromWorld(Level.World);
	Context.GameViewport = NewObject<UGameViewportClient>(GEngine);
	Context.GameViewport->Init(Context, Level.World->GetGameInstance(), false);
	const TSharedRef<SViewport> Window = SNew(SViewport);
	const TSharedRef<FSceneViewport> Viewport = Context.GameViewport->CreateViewport(Window);
	Window->SetViewportInterface(Viewport);
	FString Error;
	Level.World->GetGameInstance()->CreateLocalPlayer(0, Error, true);
	APlayerController* Player = Level.World->GetFirstPlayerController();
	if (!TestNotNull(TEXT("Player ") + Error, Player)) return false;
	const AActor* ViewBefore = Player->GetViewTarget();

	UaviaryViewer::FWatch Options;
	Options.Folder = ViewerTests::Folder(TEXT("keys"));
	Options.At = 2.5;
	int32 Closed = 0;
	Options.OnClosed.BindLambda([&] { ++Closed; });
	FSampleFlight().Write(Options.Folder);
	if (!TestTrue(TEXT("Opened: ") + Error, UaviaryViewer::Watch(*Level.World, Options, Error))) return false;
	auto Screens = [&]
	{
		int32 Count = 0;
		for (TObjectIterator<UViewerHud> It; It; ++It) Count += It->GetWorld() == Level.World && It->IsInViewport();
		return Count;
	};
	TestEqual(TEXT("Its screen is shown"), Screens(), 1);
	TestTrue(TEXT("Through its own camera, with the mouse"), Player->GetViewTarget() != ViewBefore && Player->bShowMouseCursor);
	auto Press = [&](const FKey& Key) { FSlateApplication::Get().ProcessKeyDownEvent(FKeyEvent(Key, FModifierKeysState(), 0, false, 0, 0)); };
	auto At = [&](const TCHAR* What, double Expected) { TestEqual(What, Level.Viewer->Time() - ViewerTests::StartS, Expected, 1e-4); };
	Level.Wrapper.TickTestWorld(.1f);
	At(TEXT("Paused at the wanted moment"), 2.5);
	Press(EKeys::Period);
	At(TEXT("One decision on"), 3.);
	Press(EKeys::Comma);
	At(TEXT("And back"), 2.5);
	Press(EKeys::L);
	At(TEXT("5 seconds on"), 7.5);
	Press(EKeys::J);
	At(TEXT("And back"), 2.5);
	Press(EKeys::RightBracket);
	Press(EKeys::SpaceBar);
	Level.Wrapper.TickTestWorld(.1f);
	At(TEXT("Playing twice as fast"), 2.7);
	UaviaryViewer::SetCovered(*Level.World, true);
	Press(EKeys::Home);
	Press(EKeys::Escape);
	At(TEXT("A menu keeps the keys"), 2.7);
	UaviaryViewer::SetCovered(*Level.World, false);
	const AActor* Behind = Player->GetViewTarget();
	Press(EKeys::E);
	TestTrue(TEXT("Through the drone's camera"), Player->GetViewTarget() != Behind && Level.Viewer->Drone()->IsHidden());
	Press(EKeys::O);
	TestTrue(TEXT("From behind again"), Player->GetViewTarget() == Behind && !Level.Viewer->Drone()->IsHidden());
	Press(EKeys::Home);
	At(TEXT("Back to the start"), 0.);
	Press(EKeys::Escape);
	TestTrue(TEXT("Closed"), Closed == 1 && !UaviaryViewer::IsWatching(*Level.World) && Screens() == 0);
	TestTrue(TEXT("The view and mouse are as before"), Player->GetViewTarget() == ViewBefore && !Player->bShowMouseCursor);

	for (const bool bCourse : {true, false})
	{
		FSampleFlight Sample;
		Sample.bCourse = bCourse;
		Sample.Write(Options.Folder);
		if (!TestTrue(TEXT("Opened: ") + Error, UaviaryViewer::Watch(*Level.World, Options, Error))) return false;
		for (TObjectIterator<UViewerHud> It; It; ++It)
		{
			if (It->GetWorld() == Level.World && It->IsInViewport())
			{
				TestEqual(TEXT("The jump to a sphere is offered only with spheres"), It->JumpBar()->OffersSpheres(), bCourse);
			}
		}
		UaviaryViewer::Close(*Level.World);
	}
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FViewerDroneTest, "Uaviary.Viewer.DroneStandsOnTheGround", ViewerTests::Flags)
bool FViewerDroneTest::RunTest(const FString&)
{
	FLevel Level;
	FSampleFlight Sample;
	UaviaryViewer::FWatch Options;
	Options.Folder = ViewerTests::Folder(TEXT("drone"));
	Options.Ground = FVector(-1000., 500., 50.);
	FString Error;
	for (const double Wheelbase : {.65, .24})
	{
		Sample.Wheelbase = Wheelbase;
		Sample.Write(Options.Folder);
		if (!TestTrue(TEXT("Opened: ") + Error, UaviaryViewer::Watch(*Level.World, Options, Error))) return false;
		const AActor* Drone = Level.Viewer->Drone();
		const FBox Body = Bounds(*Drone, TEXT("SM_Quadrotor1"));
		TInlineComponentArray<UStaticMeshComponent*> Parts(Drone);
		TArray<FVector> Motors;
		for (const UStaticMeshComponent* Part : Parts)
		{
			if (Part->GetStaticMesh()->GetName() == TEXT("SM_Propeller")) Motors.Add(Part->GetComponentLocation());
		}
		if (!TestEqual(TEXT("Four propellers"), Motors.Num(), 4)) return false;
		TestEqual(TEXT("From one motor to the one opposite"), FVector::Dist(Motors[0], Motors[1]), Wheelbase * 100., .01);
		const FVector Middle = (Motors[0] + Motors[1] + Motors[2] + Motors[3]) / 4.;
		TestTrue(TEXT("Centred on the recorded position"), FVector::Dist2D(Middle, Drone->GetActorLocation()) < .01);
		TestEqual(TEXT("Its legs touch the ground"), Body.Min.Z, 50., .05);
		TestTrue(TEXT("Over the given point"), Drone->GetActorLocation().Equals({-1000., 500., 70.}, .01));
		// The X650's lens is 12 cm ahead of and above its middle. The simulator carries it closer on a smaller aircraft.
		const USceneCaptureComponent2D* Lens = Drone->FindComponentByClass<USceneCaptureComponent2D>();
		const double Lead = 12. * Wheelbase / .65;
		TestTrue(TEXT("Its camera sits where the aircraft has it"), Lens && Lens->GetComponentLocation().Equals(
			Drone->GetActorLocation() + Drone->GetActorQuat().RotateVector({Lead, 0., Lead}), .01));
	}
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FViewerRefusesTest, "Uaviary.Viewer.RefusesDamagedRecordings", ViewerTests::Flags)
bool FViewerRefusesTest::RunTest(const FString&)
{
	FLevel Level;
	const FSampleFlight Sample;
	UaviaryViewer::FWatch Good, Bad;
	Good.Folder = ViewerTests::Folder(TEXT("good"));
	Bad.Folder = ViewerTests::Folder(TEXT("bad"));
	Sample.Write(Good.Folder);
	FString Error;
	if (!TestTrue(TEXT("Opened: ") + Error, UaviaryViewer::Watch(*Level.World, Good, Error))) return false;
	const int32 Before = Level.Actors();
	for (const TCHAR* Name : ViewerTests::Files)
	{
		Sample.Write(Bad.Folder);
		FFileHelper::SaveStringToFile(TEXT("x"), *(Bad.Folder / Name), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM, &IFileManager::Get(), FILEWRITE_Append);
		TestFalse(FString(TEXT("Damaged ")) + Name, UaviaryViewer::Watch(*Level.World, Bad, Error));
		TestTrue(TEXT("Named in ") + Error, Error.StartsWith(FString(TEXT("damaged: ")) + Name));
		IFileManager::Get().Delete(*(Bad.Folder / Name));
		TestFalse(FString(TEXT("Without ")) + Name, UaviaryViewer::Watch(*Level.World, Bad, Error));
		TestEqual(TEXT("Named"), Error, FString(TEXT("missing: ")) + Name);
	}
	TestTrue(TEXT("The one that was open stays open"), UaviaryViewer::IsWatching(*Level.World) && Level.Actors() == Before);
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FViewerRealRunsTest, "Uaviary.Viewer.PlaysTheListedRuns", ViewerTests::Flags)
bool FViewerRealRunsTest::RunTest(const FString&)
{
	// The packaged samples, and any flights in a folder named with -UaviaryFlights=.
	TArray<UaviaryViewer::FRun> Runs;
	FString Error, Folder;
	const FString List = FPaths::ConvertRelativePathToFull(FPaths::ProjectDir() / TEXT("../samples/samples.json"));
	if (FPaths::FileExists(List)) TestTrue(TEXT("The packaged list: ") + Error, UaviaryViewer::ListSamples(List, Runs, Error));
	if (FParse::Value(FCommandLine::Get(), TEXT("UaviaryFlights="), Folder)) Runs.Append(UaviaryViewer::ListFlights(Folder));
	FLevel Level;
	for (const UaviaryViewer::FRun& Run : Runs)
	{
		UaviaryViewer::FWatch Options;
		Options.Folder = Run.Folder;
		if (!TestTrue(Run.Title + TEXT(": ") + Error, UaviaryViewer::Watch(*Level.World, Options, Error))) continue;
		const TSharedPtr<FRecording> Flight = FRecording::Read(Run.Folder, Error);
		double Farthest = 0.;
		int32 Stops = 0;
		for (int32 Frame = 0; Frame < 100000 && Level.Viewer->Time() < Flight->End(); ++Frame)
		{
			const double T = Level.Viewer->Time();
			Level.Wrapper.TickTestWorld(1.f / 30.f);
			if (Level.Viewer->Time() == T)
			{
				++Stops;
				Level.Viewer->Act(EViewerAction::PlayPause);
			}
			Farthest = FMath::Max(Farthest, FVector::Dist(Level.Viewer->Drone()->GetActorLocation(), FVector(300., 0., 50. + 100. * Flight->BodyHeight)) / 100.);
		}
		TestEqual(Run.Title + TEXT(" plays to its end"), Level.Viewer->Time(), Flight->End());
		TestEqual(Run.Title + TEXT(" stops only at a contact"), Stops, Flight->FirstContact() ? 1 : 0);
		AddInfo(FString::Printf(TEXT("%s: %s, %.1f s, %d decisions, %.1f m from the start"), *Run.Title, *Run.Status, Flight->End() - Flight->Start(), Flight->Decisions.Num(), Farthest));
	}
	return true;
}
#endif
