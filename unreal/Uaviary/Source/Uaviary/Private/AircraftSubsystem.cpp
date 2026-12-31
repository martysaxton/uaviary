#include "AircraftSubsystem.h"

#include "Engine/World.h"
#include "UaviarySettings.h"
#include "Vehicles/Multirotor/FlyingPawn.h"

void UAircraftSubsystem::Initialize(FSubsystemCollectionBase& Collection)
{
	Super::Initialize(Collection);
	SpawnHandle = GetWorld()->AddOnActorSpawnedHandler(FOnActorSpawned::FDelegate::CreateUObject(this, &UAircraftSubsystem::HandleSpawn));
}

void UAircraftSubsystem::Deinitialize()
{
	GetWorld()->RemoveOnActorSpawnedHandler(SpawnHandle);
	Super::Deinitialize();
}

bool UAircraftSubsystem::DoesSupportWorldType(const EWorldType::Type Type) const
{
	return Type == EWorldType::Game || Type == EWorldType::PIE;
}

void UAircraftSubsystem::HandleSpawn(AActor* Actor)
{
	if (!Actor || !Actor->IsA<AFlyingPawn>()) return;
	const TArray<Uaviary::FAircraft> Known = Uaviary::ListAircraft();
	const Uaviary::FAircraft* Aircraft = Known.FindByPredicate(
		[&](const Uaviary::FAircraft& Item) { return Actor->GetFName() == FName(*Item.Name); });
	// AirSim's drone has the size of the X650, which is the first.
	if (Aircraft && Aircraft != &Known[0])
	{
		Actor->SetActorScale3D(Actor->GetActorScale3D() * (Aircraft->WheelbaseM / Known[0].WheelbaseM));
	}
}
