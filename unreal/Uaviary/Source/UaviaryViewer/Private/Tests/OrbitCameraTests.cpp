#include "OrbitCamera.h"
#include "SampleFlight.h"

#if WITH_DEV_AUTOMATION_TESTS

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FViewerOrbitStartTest, "Uaviary.Viewer.Orbit.StartsBehindAndAbove", ViewerTests::Flags)
bool FViewerOrbitStartTest::RunTest(const FString&)
{
	FViewerOrbit Orbit;
	Orbit.Reset(90.);
	FVector Location;
	FRotator Rotation;
	const FVector Drone(1000., 2000., 300.);
	Orbit.Pose(Drone, Location, Rotation);
	TestTrue(TEXT("Behind"), Location.Y < Drone.Y);
	TestTrue(TEXT("Above"), Location.Z > Drone.Z);
	TestEqual(TEXT("3 m away"), FVector::Dist(Location, Drone), 300., 1e-6);
	TestTrue(TEXT("Looks at the drone"), Rotation.Vector().Equals((Drone - Location).GetSafeNormal(), 1e-9));
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FViewerOrbitDragTest, "Uaviary.Viewer.Orbit.DragTurnsAndLifts", ViewerTests::Flags)
bool FViewerOrbitDragTest::RunTest(const FString&)
{
	FViewerOrbit Orbit;
	Orbit.Reset(0.);
	Orbit.Drag(300., 0.);
	TestEqual(TEXT("Right turns by 0.3 degrees a pixel"), Orbit.YawDeg, 90., 1e-9);
	Orbit.Drag(600., 0.);
	TestEqual(TEXT("The heading wraps"), Orbit.YawDeg, -90., 1e-9);
	Orbit.Drag(0., 100.);
	TestEqual(TEXT("Down lifts"), Orbit.ElevationDeg, 45., 1e-9);
	Orbit.Drag(0., 10000.);
	TestEqual(TEXT("Not past straight above"), Orbit.ElevationDeg, FViewerOrbit::MaxElevationDeg);
	Orbit.Drag(0., -10000.);
	TestEqual(TEXT("Not past straight below"), Orbit.ElevationDeg, -FViewerOrbit::MaxElevationDeg);
	FVector Location;
	FRotator Rotation;
	Orbit.Pose(FVector::ZeroVector, Location, Rotation);
	TestTrue(TEXT("Below, it looks up"), Location.Z < 0. && Rotation.Pitch > 0.);
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FViewerOrbitZoomTest, "Uaviary.Viewer.Orbit.WheelZooms", ViewerTests::Flags)
bool FViewerOrbitZoomTest::RunTest(const FString&)
{
	FViewerOrbit Orbit;
	Orbit.Reset(0.);
	Orbit.Zoom(1.);
	TestEqual(TEXT("A notch forward comes closer"), Orbit.DistanceM, 3. * .85, 1e-9);
	Orbit.Zoom(-2.);
	TestEqual(TEXT("Notches back go farther"), Orbit.DistanceM, 3. / .85, 1e-9);
	Orbit.Zoom(100.);
	TestEqual(TEXT("Not closer than the nearest"), Orbit.DistanceM, FViewerOrbit::MinDistanceM);
	Orbit.Zoom(-1000.);
	TestEqual(TEXT("Not farther than the farthest"), Orbit.DistanceM, FViewerOrbit::MaxDistanceM);
	return true;
}
#endif
