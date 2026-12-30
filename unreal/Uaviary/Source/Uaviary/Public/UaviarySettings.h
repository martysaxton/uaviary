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

	/** AirSim settings for one X650 with PX4 in lockstep, read from Resources/x650.json. Change the result freely
	 *  before UseSettings. Null when the file is missing or damaged, or the session is invalid. */
	UAVIARY_API TSharedPtr<FJsonObject> X650Settings(const FSession& Session = {});

	/** Hand AirSim the settings for the next level it starts in. Call before opening the level. */
	UAVIARY_API void UseSettings(const TSharedRef<FJsonObject>& Settings);
}
