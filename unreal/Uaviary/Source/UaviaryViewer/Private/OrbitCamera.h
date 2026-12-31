#pragma once

#include "CoreMinimal.h"

/** Turns round the drone and moves closer or farther. Its direction stays fixed in the level while the drone turns. */
struct FViewerOrbit
{
	static constexpr double DegreesPerPixel = 0.3;      // a drag across 1200 pixels turns once round
	static constexpr double MaxElevationDeg = 89.;      // straight above or below, short of where the turn flips
	static constexpr double DefaultElevationDeg = 15.;
	static constexpr double DefaultDistanceM = 3.;
	static constexpr double MinDistanceM = 0.5;
	static constexpr double MaxDistanceM = 100.;
	static constexpr double ZoomPerNotch = 0.85;        // each wheel notch toward the drone takes 15 % off

	/** Where the camera looks from, round the drone: its heading (Unreal's yaw, degrees), its height above the
	 *  drone's level (degrees, + above) and its distance. */
	double YawDeg = 0.;
	double ElevationDeg = DefaultElevationDeg;
	double DistanceM = DefaultDistanceM;

	/** Behind the drone (heading DroneYawDeg), a little above, at the default distance. */
	void Reset(double DroneYawDeg);
	/** A drag by (Dx, Dy) pixels, as if the scene were grabbed: right swings the camera to its left round the drone, so
	 *  the scene turns right; down lifts it to look from above. */
	void Drag(double Dx, double Dy);
	/** Wheel notches: + (away from the player) comes closer. */
	void Zoom(double Notches);
	/** The camera's place (Unreal units, cm) and rotation, looking at Target. */
	void Pose(const FVector& Target, FVector& OutLocation, FRotator& OutRotation) const;
};
