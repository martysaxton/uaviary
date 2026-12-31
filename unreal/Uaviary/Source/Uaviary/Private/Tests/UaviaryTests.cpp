#include "Misc/AutomationTest.h"

#if WITH_DEV_AUTOMATION_TESTS
#include "Components/BoxComponent.h"
#include "Engine/StaticMeshActor.h"
#include "Engine/World.h"
#include "GameFramework/Pawn.h"
#include "Misc/ScopeExit.h"
#include "PhysicsEngine/BodySetup.h"
#include "Tests/AutomationCommon.h"
#include "UaviaryCourse.h"
#include "UaviaryPlacement.h"
#include "UaviarySettings.h"

using namespace Uaviary;

constexpr EAutomationTestFlags Flags = EAutomationTestFlags::EditorContext | EAutomationTestFlags::ProductFilter;

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FUaviarySettingsTest, "Uaviary.Settings", Flags)
bool FUaviarySettingsTest::RunTest(const FString&)
{
	using FJson = TSharedPtr<FJsonObject>;
	auto Number = [&](const TCHAR* What, const FJson& Object, double Expected)
	{
		TestEqual(What, Object->GetNumberField(What), Expected);
	};
	const FJson First = X650Settings();
	if (!TestTrue(TEXT("Settings file"), First.IsValid())) return false;
	FJson Vehicle = First->GetObjectField(TEXT("Vehicles"))->GetObjectField(TEXT("x650"));
	FJson Px4 = Vehicle->GetObjectField(TEXT("Px4"));
	TestTrue(TEXT("Lockstep"), Vehicle->GetBoolField(TEXT("LockStep")));
	TestTrue(TEXT("AirSim starts PX4"), Px4->GetBoolField(TEXT("Launch")));
	TestFalse(TEXT("Closed to ground stations"), Px4->GetBoolField(TEXT("GroundStationLink")));
	Number(TEXT("Autostart"), Px4, 4990);
	auto Camera = [&](const TCHAR* Name, double Type, double Width, double Height, double Fov)
	{
		const FJson Capture = Vehicle->GetObjectField(TEXT("Cameras"))->GetObjectField(Name)
			->GetArrayField(TEXT("CaptureSettings"))[0]->AsObject();
		Number(TEXT("ImageType"), Capture, Type);
		Number(TEXT("Width"), Capture, Width);
		Number(TEXT("Height"), Capture, Height);
		Number(TEXT("FOV_Degrees"), Capture, Fov);
		TestTrue(TEXT("The vehicle stays out of its own pictures"), Capture->GetBoolField(TEXT("HideVehicle")));
	};
	Camera(TEXT("d455"), 1, 1280, 748, 87);
	Camera(TEXT("d455_color"), 0, 1280, 815, 90);

	FSession Session;
	Session.Instance = 3;
	Session.StartNed = {1.5, -2., -.25};
	Session.bCameras = false;
	Session.bGroundStation = true;
	const FJson Second = X650Settings(Session);
	if (!TestTrue(TEXT("Second session"), Second.IsValid())) return false;
	Vehicle = Second->GetObjectField(TEXT("Vehicles"))->GetObjectField(TEXT("x650"));
	Px4 = Vehicle->GetObjectField(TEXT("Px4"));
	Number(TEXT("ApiServerPort"), Second, 41454);
	Number(TEXT("TcpPort"), Vehicle, 4563);
	Number(TEXT("ControlPortLocal"), Vehicle, 14543);
	Number(TEXT("ControlPortRemote"), Vehicle, 14583);
	Number(TEXT("Instance"), Px4, 3);
	Number(TEXT("X"), Vehicle, 1.5);
	Number(TEXT("Y"), Vehicle, -2.);
	Number(TEXT("Z"), Vehicle, -.25);
	TestTrue(TEXT("Ground station allowed"), Px4->GetBoolField(TEXT("GroundStationLink")));
	const FJson Cameras = Vehicle->GetObjectField(TEXT("Cameras"));
	TestTrue(TEXT("Only the pilot's view is left"), Cameras->Values.Num() == 1 && Cameras->HasField(TEXT("fpv")));

	Session.Instance = -1;
	TestFalse(TEXT("Negative instance"), X650Settings(Session).IsValid());
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FUaviaryAircraftTest, "Uaviary.Aircraft", Flags)
bool FUaviaryAircraftTest::RunTest(const FString&)
{
	const TArray<FAircraft> Known = ListAircraft();
	if (!TestEqual(TEXT("Aircraft"), Known.Num(), 2)) return false;
	TestTrue(TEXT("Their names"), Known[0].Name == TEXT("x650") && Known[1].Name == TEXT("fpv5"));
	TestTrue(TEXT("Their sizes"), Known[0].WheelbaseM == .65 && Known[1].WheelbaseM == .24);
	TestFalse(TEXT("An unknown name"), AircraftSettings(TEXT("x500")).IsValid());

	FSession Session;
	Session.Instance = 2;
	const TSharedPtr<FJsonObject> Settings = AircraftSettings(TEXT("fpv5"), Session);
	if (!TestTrue(TEXT("Settings"), Settings.IsValid())) return false;
	const TSharedPtr<FJsonObject> Vehicles = Settings->GetObjectField(TEXT("Vehicles"));
	if (!TestTrue(TEXT("One vehicle, by its name"), Vehicles->Values.Num() == 1 && Vehicles->HasField(TEXT("fpv5")))) return false;
	const TSharedPtr<FJsonObject> Vehicle = Vehicles->GetObjectField(TEXT("fpv5")), Px4 = Vehicle->GetObjectField(TEXT("Px4"));
	TestEqual(TEXT("Its mass"), Vehicle->GetObjectField(TEXT("Airframe"))->GetNumberField(TEXT("Mass")), Known[1].MassKg);
	TestEqual(TEXT("Its hover"), Px4->GetObjectField(TEXT("BootParameters"))->GetNumberField(TEXT("MPC_THR_HOVER")), Known[1].HoverThrottle);
	TestEqual(TEXT("The rest as for the X650"), Px4->GetNumberField(TEXT("Autostart")), 4990.);
	TestEqual(TEXT("Its port"), Vehicle->GetNumberField(TEXT("TcpPort")), 4562.);

	FTestWorldWrapper Wrapper;
	if (!TestTrue(TEXT("World"), Wrapper.CreateTestWorld(EWorldType::Game))) return false;
	UClass* Class = LoadClass<APawn>(nullptr, TEXT("/AirSim/CosysAirSim/Blueprints/Vehicles/Multirotor/BP_FlyingPawn.BP_FlyingPawn_C"));
	if (!TestNotNull(TEXT("AirSim's drone"), Class)) return false;
	for (const FAircraft& Aircraft : Known)
	{
		FActorSpawnParameters Options;
		Options.Name = *Aircraft.Name;
		APawn* Pawn = Wrapper.GetTestWorld()->SpawnActor<APawn>(Class, FTransform::Identity, Options);
		if (!TestNotNull(TEXT("Drone"), Pawn)) return false;
		TestEqual(TEXT("Its size beside the X650"), Pawn->GetActorScale3D().X, Aircraft.WheelbaseM / .65, 1.e-6);
		// AirSim rests the lowest point of the collision shape on the ground.
		UPrimitiveComponent* Shape = Cast<UPrimitiveComponent>(Pawn->GetRootComponent());
		const double Below = -Shape->GetBodySetup()->AggGeom.CalcAABB(Shape->GetComponentTransform()).Min.Z / 100.;
		TestEqual(TEXT("Its middle above the ground"), Below, Aircraft.BodyHeightM, .002);
		Pawn->Destroy();
	}
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FUaviarySamplesTest, "Uaviary.Placement.Samples", Flags)
bool FUaviarySamplesTest::RunTest(const FString&)
{
	FStartRequest Request;
	Request.RadiusCm = 100.;
	Request.Anchors = {{0., 0., 100.}, {100., 0., 100.}, {100., 0., 500.}};
	TArray<FStartSample> Samples;
	TestTrue(TEXT("Complete"), StartSamples(Request, Samples));
	if (!TestEqual(TEXT("Shared points on one floor count once"), Samples.Num(), 13)) return false;
	for (int32 I = 0; I < 3; ++I) TestTrue(TEXT("Anchors first"), Samples[I].Point == Request.Anchors[I]);
	TestTrue(TEXT("Then the nearest"), Samples[3].Point == FVector(-100., 0., 100.));
	const FVector Fifth = Samples[4].Point;
	Request.Cursor = 4;
	TestTrue(TEXT("Continue"), StartSamples(Request, Samples));
	TestTrue(TEXT("Nothing skipped"), Samples[0].Point == Fifth);
	Request.Limit = 5;
	TestFalse(TEXT("The limit is reported"), StartSamples(Request, Samples));
	TestEqual(TEXT("Samples up to the limit"), Samples.Num(), 1);
	Request.Anchors.Reset();
	TestFalse(TEXT("No anchors"), StartSamples(Request, Samples));
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FUaviaryStartTest, "Uaviary.Placement.Start", Flags)
bool FUaviaryStartTest::RunTest(const FString&)
{
	FTestWorldWrapper Wrapper;
	if (!TestTrue(TEXT("World"), Wrapper.CreateTestWorld(EWorldType::Game))) return false;
	UWorld* World = Wrapper.GetTestWorld();
	auto Box = [&](FVector Center, FVector Extent)
	{
		auto* Owner = World->SpawnActor<AActor>();
		auto* Shape = NewObject<UBoxComponent>(Owner);
		Owner->SetRootComponent(Shape);
		Shape->SetMobility(EComponentMobility::Static);
		Shape->SetBoxExtent(Extent);
		Shape->SetCollisionProfileName(TEXT("BlockAll"));
		Shape->SetCollisionObjectType(ECC_WorldStatic);
		Shape->SetWorldLocation(Center);
		Shape->RegisterComponent();
		return Shape;
	};
	UBoxComponent* Floor = Box({0., 0., -25.}, {500., 500., 25.});
	FStartProbe Probe;
	FString Error;
	if (!TestTrue(TEXT("Probe"), Probe.Create(*World, Error))) { AddError(Error); return false; }

	FStartRequest Request;
	Request.HalfExtentCm = Probe.HalfExtentCm();
	FStartSample Sample{{0., 0., 150.}, 0, 0};
	Request.Anchors = {Sample.Point};
	FStart Start;
	FString WhyNot, Blocker;
	bool bTouches = false;
	auto Check = [&]
	{
		return CheckStart(*World, *Probe.Body(), *Probe.Shape(), Request, Sample,
			[&](const FVector&, const FVector&, double) { return bTouches; }, 0, Start, WhyNot, &Blocker);
	};
	const FVector Before = Probe.Body()->GetActorLocation();
	if (!TestTrue(TEXT("Open floor"), Check())) { AddError(WhyNot); return false; }
	TestTrue(TEXT("Ground"), FMath::Abs(Start.Ground.Z) < 1.);
	TestTrue(TEXT("Spawn height"), FMath::IsNearlyEqual(Start.Spawn.Z - Start.Rest.Z, 50.));
	TestTrue(TEXT("Probe is put back"), Probe.Body()->GetActorLocation().Equals(Before));

	Floor->SetFlags(RF_Transient);
	TestFalse(TEXT("A temporary surface is refused"), Check());
	Floor->ComponentTags = {TEXT("Uaviary.Support.test")};
	TestTrue(TEXT("Unless it is named"), Check());
	TestEqual(TEXT("Its name"), Start.Support, FString(TEXT("Uaviary.Support.test")));

	bTouches = true;
	TestFalse(TEXT("The host can veto"), Check());
	TestEqual(TEXT("Veto reason"), WhyNot, FString(TEXT("rotor_path")));
	bTouches = false;

	UBoxComponent* Post = Box({222., 0., 110.}, {8., 10., 100.});
	TestTrue(TEXT("Post outside the X650's clearance"), Check());
	const TArray<FVector> X650 = Request.RotorCentersCm;
	Request.RotorCentersCm.Add({0., -210., 0.});
	TestFalse(TEXT("Same post, wider vehicle"), Check());
	Request.RotorCentersCm = X650;
	Post->GetOwner()->Destroy();

	UBoxComponent* Lid = Box({0., 0., 170.}, {30., 30., 15.});
	TestFalse(TEXT("Something overhead"), Check());
	TestEqual(TEXT("Names what is overhead"), Blocker, Lid->GetOwner()->GetPathName());
	Lid->GetOwner()->Destroy();

	UBoxComponent* Crate = Box({0., 0., 30.}, {55., 55., 30.});
	TestFalse(TEXT("On top of a crate"), Check());
	Crate->GetOwner()->Destroy();

	Box({0., 0., 550.}, {500., 500., 10.});
	TestTrue(TEXT("High ceiling"), Check());
	Sample.Point.Z = 700.;
	Request.Anchors = {Sample.Point};
	TestTrue(TEXT("Upper floor"), Check());
	TestTrue(TEXT("Stays on the upper floor"), FMath::Abs(Start.Ground.Z - 560.) < 1.);
	Sample.Point.X = 490.;
	TestFalse(TEXT("Edge of the floor"), Check());

	FVector Ned;
	TestTrue(TEXT("Convert a start"), ToStartNed(FTransform(FVector(100., 200., 300.)), {600., 0., 400.}, 100., Ned));
	TestTrue(TEXT("North, east, down in metres"), Ned.Equals({5., -2., -1.}, 1.e-4));
	TestFalse(TEXT("Invalid scale"), ToStartNed(FTransform::Identity, FVector::ZeroVector, 0., Ned));
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FUaviaryCourseTest, "Uaviary.Course", Flags)
bool FUaviaryCourseTest::RunTest(const FString&)
{
	const FString Text = TEXT(R"({"schema": 1, "seed": 1, "name": "two", "settings": {"length_m": 50, "width_m": 16, "height_m": 8},
		"spheres": [{"position_ned_m": [10, -2, -3], "radius_m": 1.5}, {"position_ned_m": [20, 4, -1], "radius_m": 0.5}]})");
	FCourse Course;
	FString Error;
	if (!TestTrue(TEXT("Course"), ParseCourse(Text, Course, Error))) { AddError(Error); return false; }
	TestTrue(TEXT("Its size"), Course.Name == TEXT("two") && Course.Length == 50. && Course.Width == 16. && Course.Height == 8.);
	const TPair<const TCHAR*, const TCHAR*> Damages[] = {{TEXT("\"schema\": 1"), TEXT("\"schema\": 2")}, {TEXT("length_m"), TEXT("length")},
		{TEXT("\"spheres\""), TEXT("\"balls\"")}, {TEXT("[10, -2, -3]"), TEXT("[10, -2]")}, {TEXT("0.5}"), TEXT("0}")}, {TEXT("}]}"), TEXT("}]")}};
	for (const auto& [Good, Bad] : Damages)
	{
		FCourse Refused;
		TestFalse(FString::Printf(TEXT("With %s"), Bad), ParseCourse(Text.Replace(Good, Bad), Refused, Error));
	}

	UWorld* World = UWorld::CreateWorld(EWorldType::Game, false);
	ON_SCOPE_EXIT { World->DestroyWorld(false); };
	TArray<AActor*> Placed;
	if (!TestTrue(TEXT("Placed"), PlaceCourse(*World, Course, {100., 0., 50.}, Placed, Error))) { AddError(Error); return false; }
	if (!TestEqual(TEXT("Every sphere"), Placed.Num(), 2)) return false;
	const FBox Bounds = Placed[0]->GetComponentsBoundingBox();
	TestTrue(TEXT("Position"), Bounds.GetCenter().Equals({1100., -200., 350.}, .5));
	TestTrue(TEXT("Size"), Bounds.GetExtent().Equals(FVector(150.), .5));
	TestEqual(TEXT("Name"), Placed[1]->GetName(), FString(TEXT("Sphere1")));
	TestTrue(TEXT("Solid"), Placed[0]->GetActorEnableCollision() && Placed[0]->GetComponentByClass<UStaticMeshComponent>()->GetCollisionEnabled() == ECollisionEnabled::QueryAndPhysics);
	return true;
}
#endif
