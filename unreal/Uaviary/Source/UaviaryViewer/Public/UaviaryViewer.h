#pragma once

#include "CoreMinimal.h"
#include "Delegates/Delegate.h"
#include "Templates/SubclassOf.h"

class AActor;
class UWorld;

/** Plays recorded flights in any level. docs/recording.md describes a recording. */
namespace UaviaryViewer
{
	struct FWatch
	{
		/** The folder with recording.json. */
		FString Folder;
		/** The point on the ground where the drone rested, in the level. Unset: under the level's first player start. */
		TOptional<FVector> Ground;
		/** What to show as the drone, facing its own X axis with its origin at the body's centre. Unset: AirSim's quadcopter. */
		TSubclassOf<AActor> Drone;
		/** Start paused at this moment, in seconds from the beginning. */
		TOptional<double> At;
		/** Called when the person closes the viewer with its button or Escape. The recording is already gone from the level
		 *  then. Close does not call this. */
		FSimpleDelegate OnClosed;
	};

	/** Opens a recording over the level, in place of any other, and plays it. No simulator is needed.
	 *  False with a reason when it cannot be shown. Then nothing changes. "missing: <file>" and "damaged: <file>: <why>"
	 *  name the file at fault. Any change to track.csv, commands.jsonl or decisions.jsonl since the flight is noticed.
	 *  In recording.json only parts that are missing or make no sense are, because nothing vouches for that file. */
	UAVIARYVIEWER_API bool Watch(UWorld& World, const FWatch& Options, FString& Error);
	/** Whether a recording is open, playing or not. */
	UAVIARYVIEWER_API bool IsWatching(const UWorld& World);
	/** Stops time, keys and clicks while a menu of the game is in front of the viewer. */
	UAVIARYVIEWER_API void SetCovered(UWorld& World, bool bCovered);
	/** Removes everything the viewer put into the level and gives the view back. */
	UAVIARYVIEWER_API void Close(UWorld& World);

	/** A recording that can be offered to a person. */
	struct FRun
	{
		FString Folder;
		FString Title;
		FString StartedUtc;
		FString Status;
		/** Why it cannot be watched, or empty. Only Watch notices a damaged track, command or decision file. */
		FString Problem;
	};

	/** The recordings listed in a samples.json, in its order. An empty list is fine. False when the list is unusable. */
	UAVIARYVIEWER_API bool ListSamples(const FString& SamplesFile, TArray<FRun>& Out, FString& Error);
	/** The recordings in the folders of a flight folder, newest first. */
	UAVIARYVIEWER_API TArray<FRun> ListFlights(const FString& Folder);
}
