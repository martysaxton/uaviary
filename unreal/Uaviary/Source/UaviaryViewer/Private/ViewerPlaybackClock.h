#pragma once

#include "Math/UnrealMathUtility.h"
#include "Misc/Optional.h"

inline void AdvanceViewerClock(double& Time, bool& bPaused, double DeltaTime, double Rate, double End,
	TOptional<double> ContactTime, bool bMenuCovered)
{
	if (bMenuCovered || bPaused)
	{
		return;
	}
	const double Previous = Time;
	Time = FMath::Min(End, Time + DeltaTime * Rate);
	if (ContactTime.IsSet() && Previous < ContactTime.GetValue() && ContactTime.GetValue() <= Time)
	{
		Time = ContactTime.GetValue();
		bPaused = true;
	}
	bPaused = bPaused || Time >= End;
}
