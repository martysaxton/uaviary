#pragma once

#include "CoreMinimal.h"
#include "Subsystems/WorldSubsystem.h"
#include "AircraftSubsystem.generated.h"

/** Gives AirSim's drone the size of the aircraft it is named after, before AirSim sets it on the ground. */
UCLASS()
class UAircraftSubsystem final : public UWorldSubsystem
{
	GENERATED_BODY()

public:
	virtual void Initialize(FSubsystemCollectionBase& Collection) override;
	virtual void Deinitialize() override;

protected:
	virtual bool DoesSupportWorldType(const EWorldType::Type Type) const override;

private:
	void HandleSpawn(AActor* Actor);

	FDelegateHandle SpawnHandle;
};
