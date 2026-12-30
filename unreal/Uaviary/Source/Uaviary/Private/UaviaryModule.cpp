#include "Uaviary.h"

#include "AirBlueprintLib.h"
#include "Engine/World.h"
#include "GameFramework/Pawn.h"
#include "SimMode/SimModeBase.h"
#include "Vehicles/Multirotor/FlyingPawn.h"
#include "Vehicles/Multirotor/MultirotorPawnSimApi.h"

namespace
{
	/** Where one vehicle's rotors were in the previous frame. */
	struct FRotors
	{
		struct FDisc
		{
			FVector Center, Normal;
			bool bKnown = false;
		};
		TArray<FDisc> Discs;
		uint64 TimeNs = 0;
		uint32 Epoch = 0;

		void Update(const APawn& Pawn, MultirotorPawnSimApi& Api, const Uaviary::FRotorContact& Contact)
		{
			const auto& Frame = Api.airframeParams();
			const auto& State = Api.getVehicleApi()->getRotorStates();
			const int32 Count = int32(Frame.rotor_poses.size());
			const double Seconds = State.timestamp > TimeNs ? (State.timestamp - TimeNs) * 1.e-9 : 0.;
			// AirSim starts a new epoch when the vehicle is reset, moved by command or given another airframe.
			if (Epoch != Api.contactEpoch() || Discs.Num() != Count || State.timestamp < TimeNs || Seconds > .25)
			{
				Discs.Reset();
				Discs.SetNum(Count);
			}
			Epoch = Api.contactEpoch();
			TimeNs = State.timestamp;

			std::vector<float> Losses(Count, 0.f);
			bool bLoss = false;
			const FVector Location = Pawn.GetActorLocation();
			const FQuat Attitude = Pawn.GetActorQuat();
			for (int32 Index = 0; Index < Count; ++Index)
			{
				FDisc& Disc = Discs[Index];
				if (size_t(Index) >= State.rotors.size() || State.rotors[Index].speed < 1.f)
				{
					Disc.bKnown = false;
					continue;
				}
				// AirLib measures in metres with down positive.
				const auto& Position = Frame.rotor_poses[Index].position;
				const auto& Normal = Frame.rotor_poses[Index].normal;
				Uaviary::FRotorSweep Sweep;
				Sweep.Vehicle = &Pawn;
				Sweep.Rotor = Index;
				Sweep.To = Location + Attitude.RotateVector(FVector(Position.x(), Position.y(), -Position.z()) * 100.);
				Sweep.ToNormal = Attitude.RotateVector(FVector(Normal.x(), Normal.y(), -Normal.z()).GetSafeNormal());
				Sweep.From = Disc.bKnown ? Disc.Center : Sweep.To;
				Sweep.FromNormal = Disc.bKnown ? Disc.Normal : Sweep.ToNormal;
				Sweep.RadiusCm = Frame.rotor_params.propeller_diameter * 50.;
				Sweep.Seconds = Disc.bKnown ? Seconds : 0.;
				Sweep.bRestarted = !Disc.bKnown;
				Disc = {Sweep.To, Sweep.ToNormal, true};

				const float Loss = Contact.Execute(Sweep);
				if (FMath::IsFinite(Loss) && Loss > 0.f)
				{
					Losses[Index] = FMath::Min(Loss, 1.f);
					bLoss = true;
				}
			}
			if (bLoss) Api.pendingRotorLoss() = MoveTemp(Losses);
		}
	};

	class FUaviaryModule final : public IUaviary
	{
	public:
		virtual void StartupModule() override
		{
			MessageHandle = UAirBlueprintLib::OnLogMessage.AddRaw(this, &FUaviaryModule::HandleMessage);
			TickHandle = FWorldDelegates::OnWorldPostActorTick.AddRaw(this, &FUaviaryModule::HandleTick);
		}

		virtual void ShutdownModule() override
		{
			UAirBlueprintLib::OnLogMessage.Remove(MessageHandle);
			FWorldDelegates::OnWorldPostActorTick.Remove(TickHandle);
		}

		virtual Uaviary::FOnEvent& OnEvent() override { return Event; }
		virtual Uaviary::FRotorContact& RotorContact() override { return Contact; }

	private:
		void HandleMessage(EAirSimMessageKind Kind, int32 Instance, const FString& Title, const FString& Message, LogDebugLevel)
		{
			using Uaviary::EEvent;
			const FString Text = Title + Message;
			switch (Kind)
			{
			case EAirSimMessageKind::Px4Started: Event.Broadcast(EEvent::ControllerStarted, Instance, Text); break;
			case EAirSimMessageKind::Px4Exited: Event.Broadcast(EEvent::ControllerExited, Instance, Text); break;
			case EAirSimMessageKind::LockstepOn: Event.Broadcast(EEvent::LockstepOn, Instance, Text); break;
			case EAirSimMessageKind::LockstepOff: Event.Broadcast(EEvent::LockstepOff, Instance, Text); break;
			default: break;
			}
		}

		// AirSim moves its vehicles in its own actor tick, so their poses are current by now.
		void HandleTick(UWorld* World, ELevelTick, float)
		{
			ASimModeBase* Sim = ASimModeBase::getSimMode();
			if (!Sim || Sim->GetWorld() != World || !Sim->getApiProvider()) return;
			if (Mode.Get() != Sim)
			{
				Mode = Sim;
				Vehicles.Reset();
			}

			TArray<FString> Ready;
			for (msr::airlib::VehicleSimApiBase* Base : Sim->getApiProvider()->getVehicleSimApis())
			{
				auto* Api = static_cast<PawnSimApi*>(Base);
				if (!Api || !Api->getPawn()) continue;
				const FString Name = UTF8_TO_TCHAR(Api->getVehicleName().c_str());
				FRotors* Rotors = Vehicles.Find(Name);
				if (!Rotors)
				{
					Rotors = &Vehicles.Add(Name);
					Ready.Add(Name);
				}
				if (!Contact.IsBound()) Rotors->Discs.Reset();
				else if (Api->getPawn()->IsA<AFlyingPawn>())
					Rotors->Update(*Api->getPawn(), *static_cast<MultirotorPawnSimApi*>(Api), Contact);
			}
			// Last, because a listener may open another level.
			for (const FString& Name : Ready) Event.Broadcast(Uaviary::EEvent::VehicleReady, -1, Name);
		}

		Uaviary::FOnEvent Event;
		Uaviary::FRotorContact Contact;
		FDelegateHandle MessageHandle, TickHandle;
		TWeakObjectPtr<ASimModeBase> Mode;
		TMap<FString, FRotors> Vehicles;
	};
}

IMPLEMENT_MODULE(FUaviaryModule, Uaviary)
