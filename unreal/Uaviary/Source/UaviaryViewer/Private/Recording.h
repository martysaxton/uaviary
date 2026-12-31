#pragma once

#include "CoreMinimal.h"
#include "UaviaryCourse.h"

/** What the pilot decided at a moment. Depth is in millimetres, 0 for no measurement, and may be empty. */
struct FDecision
{
	double T = 0.;
	FVector VelocityNed = FVector::ZeroVector;
	int32 Width = 0, Height = 0;
	TArray<uint16> Depth;
};

struct FCommandReport
{
	double T = 0.;
	FString Name;
	bool bResult = false;
	bool bOk = false;
};

struct FContact
{
	double T = 0.;
	FString Object;
};

/** One recorded flight. Metres, seconds and north, east, down from where the drone rested. */
class FRecording
{
public:
	/** Null with "missing: <file>" or "damaged: <file>: <why>". */
	static TSharedPtr<FRecording> Read(const FString& Folder, FString& Error);
	/** Reads only recording.json, for a list. */
	static bool ReadHeader(const FString& Folder, FRecording& Out, FString& Error);
	/** In lower-case hexadecimal, as in recording.json. */
	static FString Sha256(TConstArrayView<uint8> Bytes);

	FString RunId, Vehicle, StartedUtc, Status, Reason;
	double BodyHeight = 0.;		// of the body's centre above the ground at rest
	double Wheelbase = 0.;
	TOptional<Uaviary::FCourse> Course;
	TArray<FContact> Contacts;
	TMap<FString, FString> Digests;		// SHA-256 of the other three files
	TArray<double> Times;
	TArray<FVector> Positions;
	TArray<FQuat> Attitudes;	// the body's forward, right, down to north, east, down
	TArray<FVector> Velocities;
	TArray<FCommandReport> Commands;
	TArray<FDecision> Decisions;

	double Start() const { return Times[0]; }
	double End() const { return Times.Last(); }
	FVector Position(double T) const;
	FQuat Attitude(double T) const;
	FVector Velocity(double T) const;
	/** The decision in force at T: the latest one, for up to a second. INDEX_NONE if there is none. */
	int32 Decision(double T) const;
	/** The moment of the decision before or after T, or T when there is no other. */
	double StepDecision(double T, bool bBack) const;
	/** The last command the pilot reported by T, in words. */
	FString Phase(double T) const;
	/** From the body's centre to the nearest sphere's surface. Unset without spheres. */
	TOptional<double> Clearance(const FVector& Position) const;
	/** The moment closest to a sphere. */
	TOptional<double> LowestClearance() const;
	/** The first touch of a sphere, or of anything else between takeoff and landing. */
	const FContact* FirstContact() const;
};
