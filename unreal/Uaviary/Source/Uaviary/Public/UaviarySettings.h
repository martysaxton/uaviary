#pragma once

#include "CoreMinimal.h"
#include "Dom/JsonObject.h"

namespace Uaviary
{
	struct FSession
	{
		/** PX4 instance. Every port moves up by this number, so sessions can run side by side. */
		int32 Instance = 0;
		/** Start position in metres north, east and down from the level's Player Start. */
		FVector StartNed = FVector::ZeroVector;
		/** Include the simulated D455: d455 for depth and d455_color for color. */
		bool bCameras = true;
		/** Let a ground station such as QGroundControl connect to PX4. */
		bool bGroundStation = false;
	};

	/** An aircraft of Resources/aircraft.json. Lengths are in metres. */
	struct FAircraft
	{
		/** What to call it in AircraftSettings and in AirSim, such as fpv5. */
		FString Name;
		/** What to show people. */
		FString Title;
		double MassKg = 0.;
		/** From one motor to the one diagonally opposite. */
		double WheelbaseM = 0.;
		double PropellerM = 0.;
		/** From the ground to the middle of the body, standing on level ground. */
		double BodyHeightM = 0.;
		/** From 0 to 1. */
		double HoverThrottle = 0.;
	};

	/** Every aircraft to choose from, the X650 first. Empty when the file is missing or damaged. */
	UAVIARY_API TArray<FAircraft> ListAircraft();

	/** AirSim settings for one aircraft with PX4 in lockstep, read from Resources/x650.json and aircraft.json. Change
	 *  the result freely before UseSettings, but keep the vehicle's name: it decides the size of the drone in the level.
	 *  PX4 refuses to arm until it has a position, about 5 simulated seconds after its start. Ask it again then.
	 *  Null when a file is missing or damaged, the aircraft is unknown or the session is invalid. */
	UAVIARY_API TSharedPtr<FJsonObject> AircraftSettings(const FString& Name, const FSession& Session = {});

	/** The same for the X650. */
	UAVIARY_API TSharedPtr<FJsonObject> X650Settings(const FSession& Session = {});

	/** Hand AirSim the settings for the next level it starts in. Call before opening the level. */
	UAVIARY_API void UseSettings(const TSharedRef<FJsonObject>& Settings);
}
