#pragma once

#include "CoreMinimal.h"
#include "OrbitCamera.h"
#include "Recording.h"
#include "Subsystems/WorldSubsystem.h"
#include "UaviaryViewer.h"
#include "ViewerWidgets.h"
#include "ViewerSubsystem.generated.h"

class ACameraActor;
class IInputProcessor;
class ISceneViewExtension;
class UStaticMesh;
class USceneCaptureComponent2D;
class UTextureRenderTarget2D;
class UViewerHud;

/** Plays one recording: puts the drone and the spheres into the level, moves the drone, and answers keys and buttons. */
UCLASS()
class UViewerSubsystem : public UTickableWorldSubsystem
{
	GENERATED_BODY()

public:
	UViewerSubsystem();
	bool Open(const UaviaryViewer::FWatch& Options, FString& Error);
	void Close();
	bool IsOpen() const { return Flight.IsValid(); }
	bool IsCovered() const { return bCovered; }
	void SetCovered(bool bIn);
	void Act(EViewerAction Action);
	/** Goes to a moment of the recording and pauses there. */
	void Seek(double T);
	double Time() const { return T; }
	AActor* Drone() const { return DroneActor; }

	virtual bool DoesSupportWorldType(const EWorldType::Type Type) const override;
	virtual void Deinitialize() override;
	virtual void Tick(float DeltaTime) override;
	virtual TStatId GetStatId() const override;
	virtual bool IsTickableWhenPaused() const override { return true; }

private:
	FVector ToLevel(const FVector& Ned) const;
	/** The drone's camera from the body's centre, in the drone's own directions and Unreal units. */
	FVector Lens() const;
	void AddDrone(TSubclassOf<AActor> Class);
	void AddPath();
	void AddHud(APlayerController& Player);
	void Place();
	void PlaceOrbit();
	void Look(bool bThroughDrone);
	void DrawArrow(const FVector& VelocityNed, const FLinearColor& Colour, float Thickness) const;
	void Jump(TOptional<double> To, const FString& Found, const FString& NotFound);
	void ShowNow(bool bAll);
	void SetViewShare(FVector2D Share);
	TArray<FViewerValueRow> ValueRows() const;

	TSharedPtr<FRecording> Flight;
	UaviaryViewer::FWatch Watch;
	FVector Ground = FVector::ZeroVector;
	double Scale = 100.;
	double T = 0.;
	int32 RateIndex = 0;
	TOptional<int32> ShownDecision;
	float TextAge = 0.f;
	bool bPaused = false, bHelp = false, bSidebar = true, bThroughDrone = false, bCovered = false, bNarrowed = false;
	bool bCursorBefore = false;
	FViewerOrbit Orbit;
	TSharedPtr<IInputProcessor> Keys;
	TSharedPtr<ISceneViewExtension, ESPMode::ThreadSafe> OrbitRendering;
	TWeakObjectPtr<AActor> ViewBefore;

	UPROPERTY(Transient) TObjectPtr<UViewerHud> Hud;
	UPROPERTY(Transient) TObjectPtr<AActor> DroneActor;
	UPROPERTY(Transient) TArray<TObjectPtr<USceneComponent>> Propellers;
	UPROPERTY(Transient) TObjectPtr<ACameraActor> OrbitCamera;
	UPROPERTY(Transient) TObjectPtr<ACameraActor> Eye;
	UPROPERTY(Transient) TObjectPtr<USceneCaptureComponent2D> Capture;
	UPROPERTY(Transient) TObjectPtr<UTextureRenderTarget2D> Picture;
	UPROPERTY(Transient) TArray<TObjectPtr<AActor>> Spheres;
	UPROPERTY(Transient) TObjectPtr<AActor> Path;

	/** AirSim's quadcopter. Held here so that a packaged game includes it. */
	UPROPERTY() TObjectPtr<UStaticMesh> BodyMesh;
	UPROPERTY() TObjectPtr<UStaticMesh> PropellerMesh;
};
