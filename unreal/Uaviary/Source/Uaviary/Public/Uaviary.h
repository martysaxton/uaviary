#pragma once

#include "CoreMinimal.h"
#include "Modules/ModuleManager.h"

class AActor;

namespace Uaviary
{
	enum class EEvent : uint8
	{
		/** PX4 started. */
		ControllerStarted,
		/** PX4 stopped. */
		ControllerExited,
		/** Simulated time now waits for PX4 at every step. */
		LockstepOn,
		/** Simulated time no longer waits for PX4. */
		LockstepOff,
		/** A vehicle has appeared in the level. PX4 may still be starting. */
		VehicleReady,
	};

	/** Instance is the PX4 instance, or -1 when unknown. Detail is the vehicle's name for VehicleReady and
	 *  otherwise AirSim's message. */
	DECLARE_MULTICAST_DELEGATE_ThreeParams(FOnEvent, EEvent, int32 /*Instance*/, const FString& /*Detail*/);

	/** A spinning propeller's movement since the previous frame, in Unreal world space. */
	struct FRotorSweep
	{
		const AActor* Vehicle = nullptr;
		/** In PX4 motor order. */
		int32 Rotor = 0;
		FVector From = FVector::ZeroVector, To = FVector::ZeroVector;
		FVector FromNormal = FVector::UpVector, ToNormal = FVector::UpVector;
		double RadiusCm = 0.;
		/** Simulated time covered. */
		double Seconds = 0.;
		/** The rotor just spun up, or the vehicle was reset or moved. From equals To. Forget earlier contact. */
		bool bRestarted = false;
	};

	/** Return the share of thrust the rotor loses until the next frame, from 0 (none) to 1 (all). */
	DECLARE_DELEGATE_RetVal_OneParam(float, FRotorContact, const FRotorSweep&);
}

/** What a game or level can hook into. Use from the game thread. */
class IUaviary : public IModuleInterface
{
public:
	static IUaviary& Get() { return FModuleManager::LoadModuleChecked<IUaviary>("Uaviary"); }

	virtual Uaviary::FOnEvent& OnEvent() = 0;

	/** Called for every spinning rotor each frame while bound. Unbound, propellers pass through things unharmed. */
	virtual Uaviary::FRotorContact& RotorContact() = 0;
};
