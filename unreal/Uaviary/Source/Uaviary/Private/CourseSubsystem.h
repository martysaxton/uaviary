#pragma once

#include "CoreMinimal.h"
#include "Subsystems/WorldSubsystem.h"
#include "CourseSubsystem.generated.h"

class UMaterialInterface;
class UStaticMesh;

/** Places the course named on the command line with -UaviaryCourse=<file> when a level starts. */
UCLASS()
class UCourseSubsystem final : public UWorldSubsystem
{
	GENERATED_BODY()

public:
	UCourseSubsystem();
	virtual void OnWorldBeginPlay(UWorld& World) override;

	/** Held here so that a packaged game includes them. */
	UPROPERTY() TObjectPtr<UStaticMesh> Ball;
	UPROPERTY() TObjectPtr<UMaterialInterface> Paint;
};
