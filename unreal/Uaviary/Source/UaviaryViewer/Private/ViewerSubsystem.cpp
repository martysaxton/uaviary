#include "ViewerSubsystem.h"

#include "Blueprint/UserWidget.h"
#include "Camera/CameraActor.h"
#include "Camera/CameraComponent.h"
#include "Components/LineBatchComponent.h"
#include "Components/SceneCaptureComponent2D.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/Engine.h"
#include "Engine/GameViewportClient.h"
#include "Engine/StaticMesh.h"
#include "Engine/TextureRenderTarget2D.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "Framework/Application/IInputProcessor.h"
#include "Framework/Application/SlateApplication.h"
#include "GameFramework/PlayerController.h"
#include "GameFramework/PlayerStart.h"
#include "GameFramework/WorldSettings.h"
#include "Kismet/KismetRenderingLibrary.h"
#include "Misc/Paths.h"
#include "SceneViewExtension.h"
#include "StripWidget.h"
#include "UObject/ConstructorHelpers.h"
#include "UaviaryCourse.h"
#include "ViewerHud.h"
#include "ViewerPicture.h"
#include "ViewerPlaybackClock.h"
#include "ViewerStyle.h"

namespace
{
	constexpr double Rates[] = {.1, .25, .5, 1., 2., 4.};
	constexpr int32 NormalRate = 3;
	constexpr double SkipS = 5.;
	constexpr float TextEveryS = .1f;
	constexpr double ArrowsAboveM = .4;
	constexpr double ModelMotorCm = 25.;	// each motor of AirSim's quadcopter, forward and sideways from its centre
	const FVector LensM(.12, 0., .12);		// the X650's D455, forward and up from the body's centre
	constexpr double LensWheelbaseM = .65;	// on another aircraft it sits closer or farther in proportion to this
	constexpr float LensFov = 87.f;

	/** Without this the drone leaves a ghost behind when the camera follows it. */
	class FOrbitRendering final : public FSceneViewExtensionBase
	{
	public:
		FOrbitRendering(const FAutoRegister& Register, ACameraActor* In) : FSceneViewExtensionBase(Register), Camera(In) {}

		virtual void SetupView(FSceneViewFamily&, FSceneView& View) override
		{
			const ACameraActor* Orbit = Camera.Get();
			if (Orbit && !View.bIsSceneCapture && View.ViewActor.ActorUniqueId == Orbit->GetUniqueID())
			{
				View.FinalPostProcessSettings.MotionBlurAmount = 0.f;
				if (IsTemporalAccumulationBasedMethod(View.AntiAliasingMethod))
				{
					View.AntiAliasingMethod = AAM_FXAA;
					View.PrimaryScreenPercentageMethod = EPrimaryScreenPercentageMethod::SpatialUpscale;
				}
			}
		}

	private:
		TWeakObjectPtr<ACameraActor> Camera;
	};

	/** Sees keys before the level does, and takes only the viewer's own. */
	class FViewerKeys final : public IInputProcessor
	{
	public:
		explicit FViewerKeys(UViewerSubsystem* In) : Viewer(In) {}
		virtual void Tick(const float, FSlateApplication&, TSharedRef<ICursor>) override {}
		virtual const TCHAR* GetDebugName() const override { return TEXT("UaviaryViewer"); }

		virtual bool HandleKeyDownEvent(FSlateApplication&, const FKeyEvent& Event) override
		{
			UViewerSubsystem* Open = Viewer.Get();
			if (!Open || !Open->IsOpen() || Open->IsCovered() || Event.IsControlDown() || Event.IsAltDown())
			{
				return false;
			}
			static const TMap<FKey, EViewerAction> Actions = {
				{EKeys::SpaceBar, EViewerAction::PlayPause}, {EKeys::J, EViewerAction::Back5}, {EKeys::L, EViewerAction::Forward5},
				{EKeys::Comma, EViewerAction::PreviousDecision}, {EKeys::Period, EViewerAction::NextDecision},
				{EKeys::LeftBracket, EViewerAction::Slower}, {EKeys::RightBracket, EViewerAction::Faster},
				{EKeys::Home, EViewerAction::Start}, {EKeys::H, EViewerAction::Help}, {EKeys::P, EViewerAction::Picture},
				{EKeys::E, EViewerAction::DroneEye}, {EKeys::O, EViewerAction::OrbitView}, {EKeys::Escape, EViewerAction::Close}};
			const EViewerAction* Action = Actions.Find(Event.GetKey());
			if (!Action)
			{
				return false;
			}
			const bool bRepeats = *Action == EViewerAction::Back5 || *Action == EViewerAction::Forward5
				|| *Action == EViewerAction::PreviousDecision || *Action == EViewerAction::NextDecision;
			if (!Event.IsRepeat() || bRepeats)
			{
				Open->Act(*Action);
			}
			return true;
		}

	private:
		TWeakObjectPtr<UViewerSubsystem> Viewer;
	};

	/** A rotation from forward, right, down axes to Unreal's forward, right, up. */
	FQuat ToUnreal(const FQuat& Ned)
	{
		return FQuat(-Ned.X, -Ned.Y, Ned.Z, Ned.W);
	}

	FString VelocityText(const FVector& Ned)
	{
		return FString::Printf(TEXT("north %+.2f   east %+.2f   up %+.2f   = %.2f m/s"), Ned.X, Ned.Y, -Ned.Z, Ned.Size());
	}
}

UViewerSubsystem::UViewerSubsystem()
{
	static ConstructorHelpers::FObjectFinder<UStaticMesh> FoundBody(TEXT("/AirSim/CosysAirSim/Meshes/Vehicles/QuadRotor/SM_Quadrotor1"));
	static ConstructorHelpers::FObjectFinder<UStaticMesh> FoundPropeller(TEXT("/AirSim/CosysAirSim/Meshes/Vehicles/QuadRotor/SM_Propeller"));
	BodyMesh = FoundBody.Object;
	PropellerMesh = FoundPropeller.Object;
}

bool UViewerSubsystem::DoesSupportWorldType(const EWorldType::Type Type) const
{
	return Type == EWorldType::Game || Type == EWorldType::PIE;
}

TStatId UViewerSubsystem::GetStatId() const
{
	RETURN_QUICK_DECLARE_CYCLE_STAT(UViewerSubsystem, STATGROUP_Tickables);
}

void UViewerSubsystem::Deinitialize()
{
	Close();
	Super::Deinitialize();
}

FVector UViewerSubsystem::ToLevel(const FVector& Ned) const
{
	return Ground + FVector(Ned.X, Ned.Y, Flight->BodyHeight - Ned.Z) * Scale;
}

FVector UViewerSubsystem::Lens() const
{
	return LensM * (Flight->Wheelbase / LensWheelbaseM * Scale);
}

bool UViewerSubsystem::Open(const UaviaryViewer::FWatch& Options, FString& Error)
{
	UWorld& World = *GetWorld();
	const TSharedPtr<FRecording> Read = FRecording::Read(Options.Folder, Error);
	if (!Read)
	{
		return false;
	}
	FVector Under;
	if (Options.Ground)
	{
		Under = *Options.Ground;
	}
	else
	{
		const TActorIterator<APlayerStart> Start(&World);
		const APlayerController* Player = World.GetFirstPlayerController();
		const FCollisionQueryParams Query(SCENE_QUERY_STAT(UaviaryViewer), false, Player ? Player->GetPawn() : nullptr);
		FHitResult Hit;
		if (!Start || !World.LineTraceSingleByChannel(Hit, Start->GetActorLocation(), Start->GetActorLocation() - FVector(0., 0., 10000.), ECC_Visibility, Query))
		{
			Error = TEXT("the level has no player start with ground under it");
			return false;
		}
		Under = Hit.ImpactPoint;
	}
	Close();
	Flight = Read;
	Watch = Options;
	Ground = Under;
	Scale = World.GetWorldSettings()->WorldToMeters;
	T = Flight->Start();
	RateIndex = NormalRate;
	ShownDecision.Reset();
	bPaused = bHelp = bThroughDrone = bCovered = false;
	bSidebar = true;
	if (Flight->Course)
	{
		TArray<AActor*> Placed;
		const bool bPlaced = Uaviary::PlaceCourse(World, *Flight->Course, Ground, Placed, Error);
		Spheres.Append(Placed);
		for (AActor* Sphere : Placed)
		{
			Sphere->SetActorEnableCollision(false);		// only to look at
		}
		if (!bPlaced)
		{
			Close();
			return false;
		}
	}
	AddDrone(Options.Drone);
	AddPath();
	if (APlayerController* Player = World.GetFirstPlayerController(); Player && Player->IsLocalController() && FSlateApplication::IsInitialized())
	{
		AddHud(*Player);
	}
	if (Options.At)
	{
		Seek(Flight->Start() + *Options.At);
	}
	Place();
	ShowNow(true);
	return true;
}

void UViewerSubsystem::AddDrone(TSubclassOf<AActor> Class)
{
	UWorld& World = *GetWorld();
	FActorSpawnParameters Always;
	Always.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
	if (Class)
	{
		DroneActor = World.SpawnActor<AActor>(Class, FTransform::Identity, Always);
	}
	if (!DroneActor)
	{
		DroneActor = World.SpawnActor<AActor>(AActor::StaticClass(), FTransform::Identity, Always);
		USceneComponent* Root = NewObject<USceneComponent>(DroneActor);
		DroneActor->SetRootComponent(Root);
		Root->RegisterComponent();
		auto Add = [&](UStaticMesh* Mesh, USceneComponent* Parent, const FVector& At)
		{
			UStaticMeshComponent* Part = NewObject<UStaticMeshComponent>(DroneActor);
			Part->SetStaticMesh(Mesh);
			Part->SetCollisionEnabled(ECollisionEnabled::NoCollision);
			Part->SetupAttachment(Parent);
			Part->SetRelativeLocation(At);
			Part->RegisterComponent();
			return Part;
		};
		UStaticMeshComponent* Body = Add(BodyMesh, Root, FVector::ZeroVector);
		const double Size = Flight->Wheelbase * Scale / (2. * UE_DOUBLE_SQRT_2 * ModelMotorCm);
		Body->SetRelativeScale3D(FVector(Size));
		if (BodyMesh)
		{
			// Its legs are not exactly as long as the recorded aircraft's. Let them touch the ground at rest.
			Body->SetRelativeLocation({0., 0., -Flight->BodyHeight * Scale - BodyMesh->GetBoundingBox().Min.Z * Size});
		}
		for (const FVector& At : {FVector(1., 1., 0.), FVector(-1., -1., 0.), FVector(1., -1., 0.), FVector(-1., 1., 0.)})
		{
			Propellers.Add(Add(PropellerMesh, Body, At * ModelMotorCm));
		}
	}
	DroneActor->SetActorEnableCollision(false);

	Picture = UKismetRenderingLibrary::CreateRenderTarget2D(&World, 640, 374, RTF_RGBA8_SRGB);
	Capture = NewObject<USceneCaptureComponent2D>(DroneActor);
	Capture->TextureTarget = Picture;
	Capture->CaptureSource = SCS_FinalToneCurveHDR;
	Capture->FOVAngle = LensFov;
	Capture->bAlwaysPersistRenderingState = true;
	Capture->HiddenActors.Add(DroneActor);
	Capture->SetupAttachment(DroneActor->GetRootComponent());
	Capture->SetRelativeLocation(Lens());
	Capture->RegisterComponent();
}

void UViewerSubsystem::AddPath()
{
	UWorld& World = *GetWorld();
	Path = World.SpawnActor<AActor>();
	ULineBatchComponent* Lines = NewObject<ULineBatchComponent>(Path);
	Path->SetRootComponent(Lines);
	Lines->RegisterComponent();
	TArray<FBatchedLine> Parts;
	for (int32 I = 1; I < Flight->Positions.Num(); ++I)
	{
		Parts.Emplace(ToLevel(Flight->Positions[I - 1]), ToLevel(Flight->Positions[I]), ViewerStyle::Path(), 0.f, .015f * Scale, SDPG_World);
	}
	Lines->DrawLines(Parts);
	// The drone's camera never saw the path or the arrows.
	Capture->HiddenActors.Add(Path);
	Capture->HideComponent(World.GetLineBatcher(UWorld::ELineBatcherType::World));
}

void UViewerSubsystem::AddHud(APlayerController& Player)
{
	UWorld& World = *GetWorld();
	Hud = CreateWidget<UViewerHud>(&Player);
	Hud->AddToViewport(5);
	Hud->Transport()->OnAction.BindUObject(this, &UViewerSubsystem::Act);
	Hud->JumpBar()->OnAction.BindUObject(this, &UViewerSubsystem::Act);
	Hud->HelpButton()->OnAction.BindUObject(this, &UViewerSubsystem::Act);
	Hud->CloseButton()->OnAction.BindUObject(this, &UViewerSubsystem::Act);
	Hud->Timeline()->OnSeek.BindUObject(this, &UViewerSubsystem::Seek);
	Hud->SpeedStrip()->OnSeek().BindUObject(this, &UViewerSubsystem::Seek);
	Hud->ClearanceStrip()->OnSeek().BindUObject(this, &UViewerSubsystem::Seek);
	Hud->OrbitArea()->OnDrag.BindWeakLambda(this, [this](FVector2D Pixels) { Orbit.Drag(Pixels.X, Pixels.Y); Look(false); });
	Hud->OrbitArea()->OnWheel.BindWeakLambda(this, [this](float Notches) { Orbit.Zoom(Notches); Look(false); });
	Hud->Camera()->SetCamera(Picture);
	Hud->ShowDepth(Flight->Decisions.ContainsByPredicate([](const FDecision& D) { return !D.Depth.IsEmpty(); }));
	Hud->JumpBar()->OfferSpheres(Flight->Course.IsSet());
	Hud->SetDetailsOpen(!Flight->Reason.IsEmpty());		// they say why it failed

	FStripSeries Speed{Flight->Times, {}}, Clearance;
	TArray<UTimelineWidget::FMark> Marks;
	for (int32 I = 0; I < Flight->Times.Num(); ++I)
	{
		Speed.Values.Add(Flight->Velocities[I].Size());
		if (const TOptional<double> Distance = Flight->Clearance(Flight->Positions[I]))
		{
			Clearance.Times.Add(Flight->Times[I]);
			Clearance.Values.Add(*Distance);
		}
	}
	for (const FDecision& Decision : Flight->Decisions)
	{
		Marks.Add({Decision.T, ViewerStyle::QuietText(), .4f});
	}
	if (const FContact* Contact = Flight->FirstContact())
	{
		Marks.Add({Contact->T, ViewerStyle::Warning(), 1.f});
	}
	Hud->SpeedStrip()->SetSeries(Speed, Flight->Start(), Flight->End());
	Hud->ClearanceStrip()->SetSeries(Clearance, Flight->Start(), Flight->End());
	Hud->Timeline()->SetRange(Flight->Start(), Flight->End(), MoveTemp(Marks));

	ViewBefore = Player.GetViewTarget();
	bCursorBefore = Player.bShowMouseCursor;
	Player.bShowMouseCursor = true;
	auto Camera = [&]
	{
		ACameraActor* Made = World.SpawnActor<ACameraActor>();
		Made->GetCameraComponent()->SetConstraintAspectRatio(false);
		return Made;
	};
	OrbitCamera = Camera();
	Eye = Camera();
	Eye->GetCameraComponent()->SetFieldOfView(LensFov);
	OrbitRendering = FSceneViewExtensions::NewExtension<FOrbitRendering>(OrbitCamera.Get());
	Orbit.Reset(FRotator(ToUnreal(Flight->Attitude(T))).Yaw);
	Look(false);
	Keys = MakeShared<FViewerKeys>(this);
	FSlateApplication::Get().RegisterInputPreProcessor(Keys);
}

void UViewerSubsystem::Close()
{
	if (Keys && FSlateApplication::IsInitialized())
	{
		FSlateApplication::Get().UnregisterInputPreProcessor(Keys);
	}
	Keys.Reset();
	OrbitRendering.Reset();
	SetViewShare(FVector2D(1.));
	if (Hud)
	{
		Hud->RemoveFromParent();
		if (APlayerController* Player = Hud->GetOwningPlayer())
		{
			Player->bShowMouseCursor = bCursorBefore;
			if (AActor* Before = ViewBefore.Get())
			{
				Player->SetViewTarget(Before);
			}
		}
	}
	Hud = nullptr;
	TArray<AActor*> Gone = {DroneActor, Path, OrbitCamera, Eye};
	Gone.Append(Spheres);
	for (AActor* Actor : Gone)
	{
		if (IsValid(Actor) && !GetWorld()->bIsTearingDown)		// a level that ends removes them itself
		{
			Actor->Destroy();
		}
	}
	DroneActor = Path = nullptr;
	OrbitCamera = Eye = nullptr;
	Capture = nullptr;
	Picture = nullptr;
	Spheres.Reset();
	Propellers.Reset();
	Flight.Reset();
	Watch = {};
}

void UViewerSubsystem::SetCovered(bool bIn)
{
	bCovered = bIn;
	if (Hud)
	{
		Hud->SetCovered(bIn);
	}
}

void UViewerSubsystem::Tick(float DeltaTime)
{
	Super::Tick(DeltaTime);
	if (!Flight)
	{
		return;
	}
	const FContact* Contact = Flight->FirstContact();
	AdvanceViewerClock(T, bPaused, DeltaTime, Rates[RateIndex], Flight->End(), Contact ? Contact->T : TOptional<double>(), bCovered);
	if (bCovered)
	{
		return;
	}
	Place();
	if (Hud)
	{
		SetViewShare(Hud->MainShare());
	}
	TextAge += DeltaTime;
	ShowNow(TextAge >= TextEveryS);
}

void UViewerSubsystem::Place()
{
	const FVector Body = ToLevel(Flight->Position(T));
	const FQuat Turn = ToUnreal(Flight->Attitude(T));
	DroneActor->SetActorLocationAndRotation(Body, Turn);
	// Recordings do not say how fast the propellers turned. Tied to the moment, they stand still in a pause.
	const double Angle = FMath::Fmod((T - Flight->Start()) * 800., 360.);
	for (int32 I = 0; I < Propellers.Num(); ++I)
	{
		Propellers[I]->SetRelativeRotation(FRotator(0., I < 2 ? -Angle : Angle, 0.));
	}
	if (Eye)
	{
		Eye->SetActorLocationAndRotation(Body + Turn.RotateVector(Lens()), Turn);
	}
	DrawArrow(Flight->Velocity(T), ViewerStyle::Actual(), 2.f);
	if (const int32 I = Flight->Decision(T); I != INDEX_NONE)
	{
		DrawArrow(Flight->Decisions[I].VelocityNed, ViewerStyle::Decided(), 4.f);
	}
	PlaceOrbit();
}

void UViewerSubsystem::PlaceOrbit()
{
	if (OrbitCamera)
	{
		FVector At;
		FRotator Turn;
		Orbit.Pose(DroneActor->GetActorLocation(), At, Turn);
		OrbitCamera->SetActorLocationAndRotation(At, Turn);
	}
}

void UViewerSubsystem::Look(bool bThrough)
{
	if (Hud && !bCovered)
	{
		bThroughDrone = bThrough;
		PlaceOrbit();
		DroneActor->SetActorHiddenInGame(bThrough);
		Path->SetActorHiddenInGame(bThrough);
		Hud->GetOwningPlayer()->SetViewTarget(bThrough ? Eye : OrbitCamera);
	}
}

void UViewerSubsystem::DrawArrow(const FVector& VelocityNed, const FLinearColor& Colour, float Thickness) const
{
	ULineBatchComponent* Lines = GetWorld()->GetLineBatcher(UWorld::ELineBatcherType::World);
	if (Lines && !bThroughDrone && VelocityNed.Size() > .001)
	{
		const FVector From = DroneActor->GetActorLocation() + FVector(0., 0., ArrowsAboveM * Scale);
		// No lifetime: the next frame draws the next moment's arrows.
		Lines->DrawDirectionalArrow(From, From + FVector(VelocityNed.X, VelocityNed.Y, -VelocityNed.Z) * Scale, 25.f, Colour, 0.f, SDPG_Foreground, Thickness);
	}
}

void UViewerSubsystem::Seek(double To)
{
	if (Flight && !bCovered)
	{
		T = FMath::Clamp(To, Flight->Start(), Flight->End());
		bPaused = true;
		ShowNow(true);
	}
}

void UViewerSubsystem::Jump(TOptional<double> To, const FString& Found, const FString& NotFound)
{
	if (To)
	{
		Seek(*To);
	}
	if (Hud)
	{
		Hud->JumpBar()->SetNote(To ? FString::Printf(TEXT("%s at %.2f s"), *Found, T - Flight->Start()) : NotFound);
	}
}

void UViewerSubsystem::Act(EViewerAction Action)
{
	if (!Flight || bCovered)
	{
		return;
	}
	switch (Action)
	{
	case EViewerAction::PlayPause:
		if (T >= Flight->End())
		{
			T = Flight->Start();
		}
		bPaused = !bPaused;
		break;
	case EViewerAction::Back5: T = FMath::Max(T - SkipS, Flight->Start()); break;
	case EViewerAction::Forward5: T = FMath::Min(T + SkipS, Flight->End()); break;
	case EViewerAction::Start: T = Flight->Start(); break;
	case EViewerAction::Slower: RateIndex = FMath::Max(RateIndex - 1, 0); break;
	case EViewerAction::Faster: RateIndex = FMath::Min(RateIndex + 1, static_cast<int32>(UE_ARRAY_COUNT(Rates)) - 1); break;
	case EViewerAction::PreviousDecision: Seek(Flight->StepDecision(T, true)); break;
	case EViewerAction::NextDecision: Seek(Flight->StepDecision(T, false)); break;
	case EViewerAction::Help: bHelp = !bHelp; break;
	case EViewerAction::Picture: bSidebar = !bSidebar; break;
	case EViewerAction::DroneEye: Look(!bThroughDrone); break;
	case EViewerAction::OrbitView: Orbit.Reset(DroneActor->GetActorRotation().Yaw); Look(false); break;
	case EViewerAction::JumpLowestClearance:
	{
		const TOptional<double> At = Flight->LowestClearance();
		Jump(At, At ? FString::Printf(TEXT("%.2f m from a sphere"), *Flight->Clearance(Flight->Position(*At))) : FString(), TEXT("This flight has no spheres"));
		break;
	}
	case EViewerAction::JumpFirstContact:
	{
		const FContact* Contact = Flight->FirstContact();
		Jump(Contact ? Contact->T : TOptional<double>(), Contact ? TEXT("Touched ") + Contact->Object : FString(), TEXT("The drone touched nothing in the air"));
		break;
	}
	case EViewerAction::Close:
	{
		const FSimpleDelegate Closed = Watch.OnClosed;
		Close();
		Closed.ExecuteIfBound();
		return;
	}
	}
	ShowNow(true);
}

void UViewerSubsystem::SetViewShare(FVector2D Share)
{
	// The level is drawn only beside the panels, as split screen would place one player.
	UGameViewportClient* Viewport = GEngine && GetWorld() ? GetWorld()->GetGameViewport() : nullptr;
	const bool bWhole = Share.X >= 1. && Share.Y >= 1.;
	if (!Viewport || (bWhole && !bNarrowed))
	{
		return;
	}
	const int32 Type = static_cast<int32>(Viewport->GetCurrentSplitscreenConfiguration());
	if (!Viewport->SplitscreenInfo.IsValidIndex(Type) || Viewport->SplitscreenInfo[Type].PlayerData.IsEmpty())
	{
		return;
	}
	FPerPlayerSplitscreenData& View = Viewport->SplitscreenInfo[Type].PlayerData[0];
	if (!FMath::IsNearlyEqual(View.SizeX, float(Share.X), 1e-3f) || !FMath::IsNearlyEqual(View.SizeY, float(Share.Y), 1e-3f))
	{
		View.SizeX = Share.X;
		View.SizeY = Share.Y;
		View.OriginX = View.OriginY = 0.f;
		Viewport->LayoutPlayers();
	}
	bNarrowed = !bWhole;
}

TArray<FViewerValueRow> UViewerSubsystem::ValueRows() const
{
	const FVector At = Flight->Position(T);
	TArray<FViewerValueRow> Rows;
	Rows.Add({TEXT("Position"), FString::Printf(TEXT("north %.2f   east %.2f   up %.2f m"), At.X, At.Y, -At.Z), ViewerStyle::Text()});
	const FRotator Level(ToUnreal(Flight->Attitude(T)));
	Rows.Add({TEXT("Attitude"), FString::Printf(TEXT("roll %+.1f   pitch %+.1f   heading %.0f degrees"), Level.Roll, Level.Pitch, FRotator::ClampAxis(Level.Yaw)), ViewerStyle::Text()});
	Rows.Add({TEXT("Velocity"), VelocityText(Flight->Velocity(T)), ViewerStyle::Actual()});
	const int32 I = Flight->Decision(T);
	Rows.Add({TEXT("Pilot's choice"), I != INDEX_NONE ? VelocityText(Flight->Decisions[I].VelocityNed)
		: Flight->Decisions.IsEmpty() ? FString(TEXT("this pilot reported no decisions")) : FString(TEXT("none now")),
		I != INDEX_NONE ? ViewerStyle::Decided() : ViewerStyle::QuietText()});
	if (const TOptional<double> Distance = Flight->Clearance(At))
	{
		Rows.Add({TEXT("Nearest sphere"), FString::Printf(TEXT("%.2f m from the drone's centre"), *Distance), ViewerStyle::Text()});
	}
	if (!Flight->Reason.IsEmpty())
	{
		Rows.Add({TEXT("Failed"), Flight->Reason, ViewerStyle::Warning()});
	}
	return Rows;
}

void UViewerSubsystem::ShowNow(bool bAll)
{
	if (!Hud)
	{
		return;
	}
	Hud->Timeline()->SetTime(T);
	Hud->SpeedStrip()->SetTime(T);
	Hud->ClearanceStrip()->SetTime(T);
	Hud->Transport()->SetPlaying(!bPaused);
	Hud->Transport()->SetRate(Rates[RateIndex]);
	Hud->ShowHelp(bHelp);
	Hud->ShowSidebar(bSidebar);
	Capture->bCaptureEveryFrame = bSidebar;
	const int32 Decision = Flight->Decision(T);
	if (ShownDecision != Decision)
	{
		ShownDecision = Decision;
		const FDecision Now = Decision == INDEX_NONE ? FDecision() : Flight->Decisions[Decision];
		Hud->Depth()->SetDepth(Now.Width, Now.Height, Now.Depth);		// clears it when there is none
		Hud->SetDepthNow(!Now.Depth.IsEmpty());
	}
	if (!bAll)
	{
		return;
	}
	TextAge = 0.f;
	const FString State = T >= Flight->End() ? FString(TEXT("the end")) : bPaused ? FString(TEXT("paused")) : FString::Printf(TEXT("%gx"), Rates[RateIndex]);
	Hud->TopLine()->SetLine(FString::Printf(TEXT("%s: %s, %s"), *FPaths::GetCleanFilename(Watch.Folder), *Flight->Vehicle.ToUpper(), Flight->Status == TEXT("pass") ? TEXT("passed") : TEXT("failed")),
		FString::Printf(TEXT("%.1f of %.1f s   %s   %s   H = help"), T - Flight->Start(), Flight->End() - Flight->Start(), *State, *Flight->Phase(T)));
	Hud->Values()->SetRows(ValueRows());
}

bool UaviaryViewer::Watch(UWorld& World, const FWatch& Options, FString& Error)
{
	UViewerSubsystem* Viewer = World.GetSubsystem<UViewerSubsystem>();
	if (!Viewer)
	{
		Error = TEXT("recordings can only be watched in a running game");
		return false;
	}
	return Viewer->Open(Options, Error);
}

bool UaviaryViewer::IsWatching(const UWorld& World)
{
	const UViewerSubsystem* Viewer = World.GetSubsystem<UViewerSubsystem>();
	return Viewer && Viewer->IsOpen();
}

void UaviaryViewer::SetCovered(UWorld& World, bool bCovered)
{
	if (UViewerSubsystem* Viewer = World.GetSubsystem<UViewerSubsystem>())
	{
		Viewer->SetCovered(bCovered);
	}
}

void UaviaryViewer::Close(UWorld& World)
{
	if (UViewerSubsystem* Viewer = World.GetSubsystem<UViewerSubsystem>())
	{
		Viewer->Close();
	}
}
