#pragma once

#include "CoreMinimal.h"

class AActor;
class UWorld;

namespace Uaviary
{
	/** A ball of a course. Metres north, east, down from the ground under the start. */
	struct FSphere
	{
		FVector PositionNed = FVector::ZeroVector;
		double Radius = 0.;
	};

	/** A sphere course made by uaviary/courses.py. */
	struct FCourse
	{
		FString Name;
		double Length = 0., Width = 0., Height = 0.;
		TArray<FSphere> Spheres;
	};

	/** Reads a course from JSON text. Error says what is wrong with it. */
	UAVIARY_API bool ParseCourse(const FString& Json, FCourse& Out, FString& Error);

	/** Puts the spheres into the level around a point on the ground, named Sphere0, Sphere1 and so on. */
	UAVIARY_API bool PlaceCourse(UWorld& World, const FCourse& Course, const FVector& Ground, TArray<AActor*>& Out, FString& Error);
}
