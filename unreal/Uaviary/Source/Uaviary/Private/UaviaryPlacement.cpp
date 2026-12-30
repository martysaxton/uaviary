#include "UaviaryPlacement.h"

#include "Components/StaticMeshComponent.h"
#include "Engine/BlueprintGeneratedClass.h"
#include "Engine/SCS_Node.h"
#include "Engine/SimpleConstructionScript.h"
#include "Engine/StaticMesh.h"
#include "Engine/World.h"
#include "GameFramework/Pawn.h"
#include "LandscapeHeightfieldCollisionComponent.h"
#include "Misc/ScopeExit.h"
#include "NedTransform.h"
#include "PhysicsEngine/BodySetup.h"

namespace Uaviary
{
	namespace
	{
		int64 Distance(FIntPoint P) { return int64(P.X) * P.X + int64(P.Y) * P.Y; }

		bool Nearer(FIntPoint A, FIntPoint B)
		{
			if (Distance(A) != Distance(B)) return Distance(A) < Distance(B);
			return A.X == B.X ? A.Y < B.Y : A.X < B.X;
		}

		// A packaged World Partition level has an extra directory between the world and the cell.
		FString WithoutGeneratedFolder(FString Path)
		{
			const FString Folder = TEXT("/_Generated_");
			const int32 Start = Path.Find(Folder + TEXT("/"), ESearchCase::CaseSensitive, ESearchDir::FromEnd);
			if (Start == INDEX_NONE) return Path;
			const int32 Cell = Start + Folder.Len() + 1;
			const int32 Dot = Path.Find(TEXT("."), ESearchCase::CaseSensitive, ESearchDir::FromStart, Cell);
			if (Dot > Cell && Path.Find(TEXT("/"), ESearchCase::CaseSensitive, ESearchDir::FromStart, Cell) == INDEX_NONE &&
				Path.Contains(TEXT(":PersistentLevel."), ESearchCase::CaseSensitive))
				Path.RemoveAt(Start, Folder.Len());
			return Path;
		}

		// Lowers the body the way AirSim does when a flight starts. Each move also covers the small gap the
		// previous one left, down to 1 mm.
		bool Settle(AActor& Body, FHitResult& Support)
		{
			const FVector Start = Body.GetActorLocation();
			for (double Reach : {75., 25., 2.5, 1.})
			{
				FHitResult Hit;
				Body.SetActorLocation(Body.GetActorLocation() - FVector(0., 0., Reach), true, &Hit);
				if (!Hit.bBlockingHit || Hit.bStartPenetrating || Hit.ImpactNormal.Z < .75)
				{
					Body.SetActorLocation(Start, false, nullptr, ETeleportType::TeleportPhysics);
					return false;
				}
				Support = Hit;
			}
			return true;
		}

		bool IsValid(const FStartRequest& R)
		{
			return !R.Anchors.IsEmpty() && !R.Anchors.ContainsByPredicate([](const FVector& P) { return P.ContainsNaN(); }) &&
				FMath::IsFinite(R.RadiusCm) && R.RadiusCm >= 0. && FMath::IsFinite(R.GridCm) && R.GridCm >= 1. &&
				R.Cursor >= 0 && R.Limit >= 1 && R.Limit <= 1000000;
		}
	}

	FString SupportName(const FHitResult& Hit)
	{
		const UPrimitiveComponent* Part = Hit.GetComponent();
		const AActor* Owner = Part ? Part->GetOwner() : nullptr;
		if (!Owner || !Part->IsRegistered() || !Part->IsQueryCollisionEnabled() || Part->IsEditorOnly() ||
			Part->Mobility != EComponentMobility::Static || Owner->IsA<APawn>()) return {};
		for (FName Tag : Part->ComponentTags)
			if (Tag.ToString().StartsWith(TEXT("Uaviary.Support."))) return Tag.ToString();
		if (Part->HasAnyFlags(RF_Transient) || Owner->HasAnyFlags(RF_Transient) || Owner->GetLifeSpan() > 0.) return {};
		return WithoutGeneratedFolder(Part->GetPathName());
	}

	bool ToStartNed(const FTransform& PlayerStart, const FVector& Point, double WorldToMeters, FVector& Out)
	{
		if (!PlayerStart.IsValid() || Point.ContainsNaN() || !FMath::IsFinite(WorldToMeters) || WorldToMeters <= 0.) return false;
		const NedTransform Frame(PlayerStart, float(WorldToMeters));
		const auto Ned = Frame.toGlobalNed(Point);
		Out = FVector(Ned.x(), Ned.y(), Ned.z());
		// AirSim uses single precision, which is too coarse very far from the player start.
		return !Out.ContainsNaN() && FVector::Dist(Point, Frame.fromGlobalNed(Ned)) <= 1.;
	}

	bool StartSamples(const FStartRequest& R, TArray<FStartSample>& Out)
	{
		Out.Reset();
		if (!IsValid(R)) return false;

		// Walk outward in rings, keeping only the next point of each grid column in the heap. A huge radius
		// then costs no more than Limit allows.
		const double Radius = R.RadiusCm / R.GridCm;
		const int32 Reach = FMath::FloorToInt(FMath::Min(Radius, double(R.Limit)));
		TArray<FIntPoint> Heap;
		for (int32 X = -Reach; X <= Reach; ++X) Heap.HeapPush(FIntPoint(X, 0), Nearer);
		TSet<FVector> Seen;
		int32 Cursor = 0;
		while (!Heap.IsEmpty())
		{
			const int64 Ring = Distance(Heap.HeapTop());
			if (Ring > Radius * Radius) break;
			TArray<FIntPoint> Points;
			while (!Heap.IsEmpty() && Distance(Heap.HeapTop()) == Ring)
			{
				FIntPoint P;
				Heap.HeapPop(P, Nearer, EAllowShrinking::No);
				Points.Add(P);
				P.Y = P.Y >= 0 ? -P.Y - 1 : -P.Y;
				if (FMath::Abs(P.Y) <= Reach) Heap.HeapPush(P, Nearer);
			}
			for (int32 Anchor = 0; Anchor < R.Anchors.Num(); ++Anchor)
			{
				for (FIntPoint P : Points)
				{
					const FVector Point = R.Anchors[Anchor] + FVector(P.X * R.GridCm, P.Y * R.GridCm, 0.);
					bool bDuplicate = false;
					Seen.Add(Point.GridSnap(.01), &bDuplicate);
					if (bDuplicate) continue;
					if (Cursor >= R.Limit) return false;
					if (Cursor >= R.Cursor) Out.Add({Point, Anchor, Cursor});
					++Cursor;
				}
			}
		}
		return true;
	}

	bool CheckStart(UWorld& World, AActor& Body, UPrimitiveComponent& Shape, const FStartRequest& R, const FStartSample& Sample,
		const FTouches& Touches, int32 FirstFloor, FStart& Out, FString& WhyNot, FString* Blocker)
	{
		WhyNot = TEXT("invalid_request");
		if (!IsValid(R) || !R.Anchors.IsValidIndex(Sample.Anchor) || Sample.Point.ContainsNaN() || FirstFloor < 0 ||
			R.RotorCentersCm.IsEmpty() || R.RotorRadiusCm <= 0. || R.HalfExtentCm.GetMin() <= 0. ||
			R.SlopeDegrees < 0. || R.SlopeDegrees > 40. || R.ClearanceCm <= 0. || R.AscentCm <= 0. ||
			R.SpawnHeightCm <= 0. || R.SpawnHeightCm > 74. ||
			Body.GetWorld() != &World || Body.GetRootComponent() != &Shape || !Shape.IsRegistered()) return false;

		const FTransform Before = Body.GetActorTransform();
		const ECollisionEnabled::Type Collision = Shape.GetCollisionEnabled();
		ON_SCOPE_EXIT
		{
			Shape.SetCollisionEnabled(ECollisionEnabled::NoCollision);
			Body.SetActorTransform(Before, false, nullptr, ETeleportType::TeleportPhysics);
			Shape.SetCollisionEnabled(Collision);
		};

		const FCollisionQueryParams Query(SCENE_QUERY_STAT(UaviaryStart), false, &Body);
		const FCollisionResponseParams Responses(Shape.GetCollisionResponseToChannels());
		const ECollisionChannel Channel = Shape.GetCollisionObjectType();
		const double Slope = FMath::DegreesToRadians(R.SlopeDegrees);
		const double Foot = FMath::Max(R.HalfExtentCm.X, R.HalfExtentCm.Y) + 10.;
		double Buffer = R.ClearanceCm;
		for (const FVector& Center : R.RotorCentersCm) Buffer = FMath::Max(Buffer, Center.Size2D() + R.RotorRadiusCm + 10.);
		const FQuat Yaw = FRotator(0., R.HeadingDegrees, 0.).Quaternion();

		auto Surfaces = [&](const FVector& At, double Top, double Bottom)
		{
			TArray<FHitResult> Hits;
			World.LineTraceMultiByObjectType(Hits, FVector(At.X, At.Y, Top), FVector(At.X, At.Y, Bottom),
				FCollisionObjectQueryParams(FCollisionObjectQueryParams::AllStaticObjects), Query);
			Hits.RemoveAll([&](const FHitResult& Hit)
			{
				return Hit.bStartPenetrating || Hit.ImpactNormal.Z < FMath::Cos(Slope) || SupportName(Hit).IsEmpty() ||
					Hit.GetComponent()->GetCollisionResponseToChannel(Channel) != ECR_Block;
			});
			return Hits;
		};
		// How many of eight points around a centre have ground at about the same height.
		auto Supported = [&](const FVector& Center, double Radius)
		{
			int32 Count = 0;
			const double Tolerance = FMath::Max(5., Radius * FMath::Tan(Slope));
			for (int32 I = 0; I < 8; ++I)
			{
				const double Angle = I * UE_DOUBLE_PI * .25;
				const FVector At = Center + Radius * FVector(FMath::Cos(Angle), FMath::Sin(Angle), 0.);
				Count += Surfaces(At, Center.Z + Tolerance + 1., Center.Z - Tolerance - 1.).ContainsByPredicate(
					[&](const FHitResult& Hit) { return FMath::Abs(Hit.ImpactPoint.Z - Center.Z) <= Tolerance; });
			}
			return Count;
		};

		const FVector At = Sample.Point;
		const double Top = R.bAuthored ? At.Z : R.FloorBounds.Max.Z + 1.;
		const double Bottom = R.bAuthored ? At.Z - 1000. : R.FloorBounds.Min.Z - 1.;
		TArray<FHitResult> Floors = Surfaces(At, Top, Bottom);
		if (R.bAuthored && Floors.IsEmpty() && R.FloorBounds.IsValid && R.FloorBounds.Min.Z < Bottom)
		{
			// Some levels put their Player Start high above the terrain. Accept a longer drop only when it is open
			// all the way down to a Landscape, never through a roof or another floor.
			auto OpenTerrain = [&](const FVector& From, FHitResult& Hit)
			{
				const FVector End(From.X, From.Y, R.FloorBounds.Min.Z - 1.);
				return World.LineTraceSingleByChannel(Hit, From, End, Channel, Query, Responses) && !Hit.bStartPenetrating &&
					Hit.Distance > 1000. && Cast<ULandscapeHeightfieldCollisionComponent>(Hit.GetComponent());
			};
			const FVector& Anchor = R.Anchors[Sample.Anchor];
			FHitResult BelowAnchor, Terrain;
			if ((Anchor.Equals(At) || OpenTerrain(Anchor, BelowAnchor)) && OpenTerrain(At, Terrain) &&
				Terrain.ImpactNormal.Z >= FMath::Cos(Slope) && !SupportName(Terrain).IsEmpty()) Floors.Add(Terrain);
		}
		Floors.Sort([At](const FHitResult& A, const FHitResult& B)
		{
			const double HeightA = FMath::Abs(A.ImpactPoint.Z - At.Z), HeightB = FMath::Abs(B.ImpactPoint.Z - At.Z);
			return HeightA == HeightB ? SupportName(A) < SupportName(B) : HeightA < HeightB;
		});

		WhyNot = TEXT("no_support");
		TArray<double> Visited;
		for (const FHitResult& Floor : Floors)
		{
			const FVector Ground = Floor.ImpactPoint;
			if (Visited.ContainsByPredicate([&](double Z) { return FMath::Abs(Z - Ground.Z) <= 1.; })) continue;
			Visited.Add(Ground.Z);
			if (Visited.Num() <= FirstFloor) continue;
			if (Supported(Ground, Foot) != 8 || Supported(Ground, Buffer) < 5)
			{
				WhyNot = TEXT("edge");
				continue;
			}
			// From here on a floor below an authored start is the right one, so a problem with it ends the check.
			auto Reject = [&](const TCHAR* Reason)
			{
				WhyNot = Reason;
				return R.bAuthored;
			};

			const FString Support = SupportName(Floor);
			FHitResult Hit;
			Body.SetActorLocationAndRotation(Ground + FVector(0., 0., R.HalfExtentCm.Z + 50.), Yaw, false, nullptr, ETeleportType::TeleportPhysics);
			if (!Settle(Body, Hit) || SupportName(Hit) != Support ||
				FMath::Abs(Hit.ImpactPoint.Z - Ground.Z) > FMath::Max(5., Foot * FMath::Tan(Slope)))
			{
				if (Reject(TEXT("settling"))) return false;
				continue;
			}

			const FVector Rest = Body.GetActorLocation(), Rise(0., 0., R.AscentCm);
			FHitResult Above;
			Body.SetActorLocation(Rest + Rise, true, &Above);
			if (Above.bBlockingHit || !Body.GetActorLocation().Equals(Rest + Rise, 1.))
			{
				if (Blocker && Blocker->IsEmpty() && Above.GetActor()) *Blocker = Above.GetActor()->GetPathName();
				if (Reject(TEXT("body_path"))) return false;
				continue;
			}

			const bool bRotorBlocked = R.RotorCentersCm.ContainsByPredicate([&](const FVector& Rotor)
			{
				const FVector Hub = Rest + Yaw.RotateVector(Rotor);
				return (Touches && Touches(Hub, Hub + Rise, R.RotorRadiusCm)) ||
					World.SweepTestByChannel(Hub, Hub + Rise, FQuat::Identity, Channel,
						FCollisionShape::MakeBox(FVector(R.RotorRadiusCm, R.RotorRadiusCm, 1.)), Query, Responses);
			});
			if (bRotorBlocked)
			{
				if (Reject(TEXT("rotor_path"))) return false;
				continue;
			}

			// Tilt the clearance box with the ground, so a gentle slope is not an obstacle.
			const FVector Normal = Floor.ImpactNormal, Base = Ground + FVector(0., 0., 30.);
			const double Half = FMath::Max(1., (Rest.Z + Rise.Z + R.HalfExtentCm.Z - Base.Z) * .5);
			if (World.OverlapBlockingTestByChannel(Base + Normal * Half, FQuat::FindBetweenNormals(FVector::UpVector, Normal),
				Channel, FCollisionShape::MakeBox(FVector(Buffer, Buffer, Half)), Query, Responses))
			{
				if (Reject(TEXT("clearance"))) return false;
				continue;
			}

			const FVector Spawn = Rest + FVector(0., 0., R.SpawnHeightCm);
			Body.SetActorLocation(Spawn, false, nullptr, ETeleportType::TeleportPhysics);
			if (!Settle(Body, Hit) || SupportName(Hit) != Support || !Body.GetActorLocation().Equals(Rest, .1))
			{
				if (Reject(TEXT("changed_support"))) return false;
				continue;
			}
			Out = {Ground, Rest, Spawn, Support, FMath::RadiansToDegrees(FMath::Acos(Floor.ImpactNormal.Z)), Visited.Num() - 1};
			WhyNot.Reset();
			return true;
		}
		return false;
	}

	namespace
	{
		const UStaticMeshComponent* VehicleBody()
		{
			UClass* Class = LoadClass<APawn>(nullptr,
				TEXT("/AirSim/CosysAirSim/Blueprints/Vehicles/Multirotor/BP_FlyingPawn.BP_FlyingPawn_C"));
			if (!Class) return nullptr;
			if (const auto* Root = Cast<UStaticMeshComponent>(Class->GetDefaultObject<APawn>()->GetRootComponent())) return Root;
			auto* Blueprint = Cast<UBlueprintGeneratedClass>(Class);
			if (!Blueprint || !Blueprint->SimpleConstructionScript) return nullptr;
			for (USCS_Node* Node : Blueprint->SimpleConstructionScript->GetRootNodes())
				if (const auto* Part = Cast<UStaticMeshComponent>(Node->GetActualComponentTemplate(Blueprint))) return Part;
			return nullptr;
		}
	}

	FStartProbe::~FStartProbe()
	{
		if (AActor* Probe = Actor.Get()) Probe->Destroy();
	}

	AActor* FStartProbe::Body() const { return Actor.Get(); }
	UPrimitiveComponent* FStartProbe::Shape() const { return Component.Get(); }

	bool FStartProbe::Create(UWorld& World, FString& Error, double Scale)
	{
		const UStaticMeshComponent* Template = VehicleBody();
		UStaticMesh* Mesh = Template ? Template->GetStaticMesh() : nullptr;
		if (Actor.IsValid() || !Mesh || !Mesh->GetBodySetup() || !FMath::IsFinite(Scale) || Scale <= 0.)
		{
			Error = Actor.IsValid() ? TEXT("The probe already exists") : TEXT("AirSim's vehicle has no collision body, or the scale is invalid");
			return false;
		}
		FActorSpawnParameters Params;
		Params.ObjectFlags = RF_Transient;
		Params.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
		AActor* Probe = World.SpawnActor<AActor>(Params);
		if (!Probe)
		{
			Error = TEXT("The level did not accept the probe");
			return false;
		}
		Actor = Probe;
		Probe->SetActorHiddenInGame(true);
		auto* Part = NewObject<UStaticMeshComponent>(Probe, NAME_None, RF_Transient);
		Component = Part;
		Probe->SetRootComponent(Part);
		Probe->AddInstanceComponent(Part);
		Part->SetMobility(EComponentMobility::Movable);
		Part->SetStaticMesh(Mesh);
		Part->SetCanEverAffectNavigation(false);
		Part->SetGenerateOverlapEvents(false);
		Part->SetCollisionObjectType(Template->GetCollisionObjectType());
		Part->SetCollisionResponseToChannels(Template->GetCollisionResponseToChannels());
		Part->SetCollisionEnabled(ECollisionEnabled::QueryOnly);
		Part->SetWorldScale3D(Template->GetRelativeScale3D() * Scale);
		Part->RegisterComponent();
		HalfExtent = Mesh->GetBodySetup()->AggGeom.CalcAABB(Part->GetComponentTransform()).GetExtent();
		if (!Part->IsRegistered() || HalfExtent.ContainsNaN() || HalfExtent.GetMin() <= 0.)
		{
			Error = TEXT("AirSim's vehicle has no usable collision shape");
			Probe->Destroy();
			return false;
		}
		return true;
	}
}
