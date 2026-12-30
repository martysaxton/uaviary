#pragma once

#include "CoreMinimal.h"
#include "Engine/HitResult.h"

class AActor;
class UPrimitiveComponent;
class UStaticMeshComponent;
class UWorld;

/** Finds places where a vehicle can stand and take off. Positions are Unreal world centimetres. */
namespace Uaviary
{
	struct FStartRequest
	{
		/** Search around these points, the first ones first. */
		TArray<FVector> Anchors;
		/** With bAuthored, look for the floor just below each anchor. Otherwise try every floor in FloorBounds. */
		bool bAuthored = true;
		FBox FloorBounds{ForceInit};

		/** Half the size of the vehicle's collision body. FStartProbe gives the X650's. */
		FVector HalfExtentCm = FVector::ZeroVector;
		/** The X650's propellers. Other vehicles need their own. */
		TArray<FVector> RotorCentersCm{
			{22.98097, 22.98097, 2.32607}, {-22.98097, -22.98097, 2.32607},
			{22.98097, -22.98097, 2.32607}, {-22.98097, 22.98097, 2.32607}};
		double RotorRadiusCm = 19.05;

		double HeadingDegrees = 90.;
		double RadiusCm = 3000.;
		double GridCm = 100.;
		double ClearanceCm = 200.;
		double SlopeDegrees = 10.;
		double AscentCm = 300.;
		/** How far above its resting place the vehicle appears. AirSim lowers it at most 75 cm in short mode. */
		double SpawnHeightCm = 50.;

		/** Skip this many positions, to continue an earlier search. */
		int32 Cursor = 0;
		int32 Limit = 200000;
	};

	struct FStartSample
	{
		FVector Point;
		int32 Anchor;
		int32 Cursor;
	};

	struct FStart
	{
		FVector Ground, Rest, Spawn;
		FString Support;
		double SlopeDegrees = 0.;
		int32 Floor = 0;
	};

	/** Whether a propeller of this radius touches anything between two points. */
	using FTouches = TFunction<bool(const FVector& From, const FVector& To, double RadiusCm)>;

	/** Positions to try, nearest to an anchor first. False when Limit cut the list short or the request is invalid. */
	UAVIARY_API bool StartSamples(const FStartRequest& Request, TArray<FStartSample>& Out);

	/** Whether Body can stand at a sample and climb from it. Body is moved for the test and put back. Touches adds
	 *  obstacles that have no Unreal collision. WhyNot is a short code and Blocker names what stopped the climb. */
	UAVIARY_API bool CheckStart(UWorld& World, AActor& Body, UPrimitiveComponent& Shape, const FStartRequest& Request,
		const FStartSample& Sample, const FTouches& Touches, int32 FirstFloor, FStart& Out, FString& WhyNot,
		FString* Blocker = nullptr);

	/** A name for the surface that stays the same between the editor and a packaged game. Empty for anything a
	 *  vehicle should not start on. Surfaces made at run time need a component tag "Uaviary.Support.<name>". */
	UAVIARY_API FString SupportName(const FHitResult& Hit);

	/** A point as the north, east, down start for FSession. PlayerStart is where the level puts its first player. */
	UAVIARY_API bool ToStartNed(const FTransform& PlayerStart, const FVector& Point, double WorldToMeters, FVector& Out);

	/** An invisible copy of the X650's collision body, for checking starts before the vehicle exists. */
	class UAVIARY_API FStartProbe
	{
	public:
		FStartProbe() = default;
		FStartProbe(const FStartProbe&) = delete;
		FStartProbe& operator=(const FStartProbe&) = delete;
		~FStartProbe();

		/** Scale is relative to the X650. */
		bool Create(UWorld& World, FString& Error, double Scale = 1.);
		AActor* Body() const;
		UPrimitiveComponent* Shape() const;
		FVector HalfExtentCm() const { return HalfExtent; }

	private:
		TWeakObjectPtr<AActor> Actor;
		TWeakObjectPtr<UStaticMeshComponent> Component;
		FVector HalfExtent = FVector::ZeroVector;
	};
}
