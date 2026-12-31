#include "OrbitCamera.h"

void FViewerOrbit::Reset(double DroneYawDeg)
{
	YawDeg = FRotator::NormalizeAxis(DroneYawDeg);
	ElevationDeg = DefaultElevationDeg;
	DistanceM = DefaultDistanceM;
}

void FViewerOrbit::Drag(double Dx, double Dy)
{
	YawDeg = FRotator::NormalizeAxis(YawDeg + Dx * DegreesPerPixel);
	ElevationDeg = FMath::Clamp(ElevationDeg + Dy * DegreesPerPixel, -MaxElevationDeg, MaxElevationDeg);
}

void FViewerOrbit::Zoom(double Notches)
{
	DistanceM = FMath::Clamp(DistanceM * FMath::Pow(ZoomPerNotch, Notches), MinDistanceM, MaxDistanceM);
}

void FViewerOrbit::Pose(const FVector& Target, FVector& OutLocation, FRotator& OutRotation) const
{
	OutRotation = FRotator(-ElevationDeg, YawDeg, 0.);
	OutLocation = Target - OutRotation.Vector() * (DistanceM * 100.);
}
