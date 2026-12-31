#include "UaviaryCourse.h"

#include "CourseSubsystem.h"
#include "Dom/JsonObject.h"
#include "Engine/CollisionProfile.h"
#include "Engine/StaticMesh.h"
#include "Engine/StaticMeshActor.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "GameFramework/PlayerStart.h"
#include "GameFramework/WorldSettings.h"
#include "Materials/MaterialInterface.h"
#include "Misc/CommandLine.h"
#include "Misc/FileHelper.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "UObject/ConstructorHelpers.h"

DEFINE_LOG_CATEGORY_STATIC(LogUaviaryCourse, Log, All);

bool Uaviary::ParseCourse(const FString& Json, FCourse& Out, FString& Error)
{
	TSharedPtr<FJsonObject> Root;
	const TSharedPtr<FJsonObject>* Settings = nullptr;
	const TArray<TSharedPtr<FJsonValue>>* Spheres = nullptr;
	int32 Schema = 0;
	if (!FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Json), Root) || !Root.IsValid()
		|| !Root->TryGetNumberField(TEXT("schema"), Schema) || Schema != 1)
	{
		Error = TEXT("it is not a version 1 course");
		return false;
	}
	Out = {};
	Root->TryGetStringField(TEXT("name"), Out.Name);
	if (!Root->TryGetObjectField(TEXT("settings"), Settings) || !(*Settings)->TryGetNumberField(TEXT("length_m"), Out.Length)
		|| !(*Settings)->TryGetNumberField(TEXT("width_m"), Out.Width) || !(*Settings)->TryGetNumberField(TEXT("height_m"), Out.Height)
		|| !Root->TryGetArrayField(TEXT("spheres"), Spheres))
	{
		Error = TEXT("its settings or spheres are missing");
		return false;
	}
	for (const TSharedPtr<FJsonValue>& Value : *Spheres)
	{
		const TSharedPtr<FJsonObject>* Item = nullptr;
		const TArray<TSharedPtr<FJsonValue>>* Position = nullptr;
		FSphere Sphere;
		if (!Value->TryGetObject(Item) || !(*Item)->TryGetArrayField(TEXT("position_ned_m"), Position) || Position->Num() != 3
			|| !(*Position)[0]->TryGetNumber(Sphere.PositionNed.X) || !(*Position)[1]->TryGetNumber(Sphere.PositionNed.Y)
			|| !(*Position)[2]->TryGetNumber(Sphere.PositionNed.Z) || !(*Item)->TryGetNumberField(TEXT("radius_m"), Sphere.Radius)
			|| Sphere.PositionNed.ContainsNaN() || !(Sphere.Radius > 0.))
		{
			Error = FString::Printf(TEXT("sphere %d is not valid"), Out.Spheres.Num());
			return false;
		}
		Out.Spheres.Add(Sphere);
	}
	return true;
}

bool Uaviary::PlaceCourse(UWorld& World, const FCourse& Course, const FVector& Ground, TArray<AActor*>& Out, FString& Error)
{
	const UCourseSubsystem* Assets = GetDefault<UCourseSubsystem>();
	if (!Assets->Ball || !Assets->Paint)
	{
		Error = TEXT("Unreal's basic sphere is missing");
		return false;
	}
	const double Scale = World.GetWorldSettings()->WorldToMeters;
	for (int32 Index = 0; Index < Course.Spheres.Num(); ++Index)
	{
		const FSphere& Sphere = Course.Spheres[Index];
		const FVector Up(Sphere.PositionNed.X, Sphere.PositionNed.Y, -Sphere.PositionNed.Z);
		// The basic sphere is 1 m across.
		const FTransform Place(FQuat::Identity, Ground + Up * Scale, FVector(2. * Sphere.Radius * Scale / 100.));
		FActorSpawnParameters Options;
		Options.Name = *FString::Printf(TEXT("Sphere%d"), Index);
		Options.NameMode = FActorSpawnParameters::ESpawnActorNameMode::Requested;
		Options.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
		Options.bDeferConstruction = true;
		AStaticMeshActor* Actor = World.SpawnActor<AStaticMeshActor>(AStaticMeshActor::StaticClass(), Place, Options);
		if (!Actor)
		{
			Error = FString::Printf(TEXT("sphere %d could not be placed"), Index);
			return false;
		}
		UStaticMeshComponent* Mesh = Actor->GetStaticMeshComponent();
		Mesh->SetMobility(EComponentMobility::Movable);
		Mesh->SetStaticMesh(Assets->Ball);
		Mesh->SetMaterial(0, Assets->Paint);
		Mesh->SetCollisionProfileName(UCollisionProfile::BlockAll_ProfileName);
		Mesh->SetNotifyRigidBodyCollision(true);
		Actor->FinishSpawning(Place);
		Out.Add(Actor);
	}
	return true;
}

UCourseSubsystem::UCourseSubsystem()
{
	static ConstructorHelpers::FObjectFinder<UStaticMesh> FoundBall(TEXT("/Engine/BasicShapes/Sphere"));
	static ConstructorHelpers::FObjectFinder<UMaterialInterface> FoundPaint(TEXT("/Engine/BasicShapes/BasicShapeMaterial"));
	Ball = FoundBall.Object;
	Paint = FoundPaint.Object;
}

void UCourseSubsystem::OnWorldBeginPlay(UWorld& World)
{
	Super::OnWorldBeginPlay(World);
	FString File, Json, Error;
	if (!FParse::Value(FCommandLine::Get(), TEXT("UaviaryCourse="), File))
	{
		return;
	}
	Uaviary::FCourse Course;
	TArray<AActor*> Placed;
	const TActorIterator<APlayerStart> Start(&World);
	FHitResult Ground;
	if (!Start)
	{
		Error = TEXT("the level has no player start");
	}
	else if (!World.LineTraceSingleByChannel(Ground, Start->GetActorLocation(), Start->GetActorLocation() - FVector(0., 0., 10000.), ECC_Visibility))
	{
		Error = TEXT("there is no ground under the start");
	}
	else if (!FFileHelper::LoadFileToString(Json, *File))
	{
		Error = TEXT("the file cannot be read");
	}
	else if (Uaviary::ParseCourse(Json, Course, Error) && Uaviary::PlaceCourse(World, Course, Ground.ImpactPoint, Placed, Error))
	{
		UE_LOG(LogUaviaryCourse, Display, TEXT("Placed %d spheres"), Placed.Num());
		return;
	}
	UE_LOG(LogUaviaryCourse, Error, TEXT("The course cannot be used: %s"), *Error);
	FPlatformMisc::RequestExitWithStatus(false, 1);
}
