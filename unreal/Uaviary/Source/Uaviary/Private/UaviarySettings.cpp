#include "UaviarySettings.h"

#include "Interfaces/IPluginManager.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "Serialization/JsonWriter.h"
#include "SimHUD/SimHUD.h"

namespace Uaviary
{
	namespace
	{
		TSharedPtr<FJsonObject> ReadResource(const TCHAR* Name)
		{
			const TSharedPtr<IPlugin> Plugin = IPluginManager::Get().FindPlugin(TEXT("Uaviary"));
			FString Text;
			TSharedPtr<FJsonObject> Root;
			if (!Plugin || !FFileHelper::LoadFileToString(Text, *FPaths::Combine(Plugin->GetBaseDir(), TEXT("Resources"), Name)) ||
				!FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Text), Root)) return nullptr;
			return Root;
		}

		TArray<TSharedPtr<FJsonValue>> ReadAircraft()
		{
			const TSharedPtr<FJsonObject> Root = ReadResource(TEXT("aircraft.json"));
			const TArray<TSharedPtr<FJsonValue>>* Items;
			int32 Schema = 0;
			if (!Root || !Root->TryGetNumberField(TEXT("schema"), Schema) || Schema != 1 ||
				!Root->TryGetArrayField(TEXT("aircraft"), Items)) return {};
			return *Items;
		}

		void Merge(FJsonObject& Target, const FJsonObject& Changes)
		{
			for (const auto& Change : Changes.Values)
			{
				const FString Key(Change.Key);
				const TSharedPtr<FJsonObject>*Inner, *Existing;
				if (Change.Value->TryGetObject(Inner) && Target.TryGetObjectField(Key, Existing)) Merge(**Existing, **Inner);
				else Target.SetField(Key, Change.Value);
			}
		}
	}

	TArray<FAircraft> ListAircraft()
	{
		TArray<FAircraft> Out;
		for (const TSharedPtr<FJsonValue>& Value : ReadAircraft())
		{
			const TSharedPtr<FJsonObject>* Item;
			FAircraft Next;
			if (!Value->TryGetObject(Item) || !(*Item)->TryGetStringField(TEXT("name"), Next.Name) ||
				!(*Item)->TryGetStringField(TEXT("title"), Next.Title) || !(*Item)->TryGetNumberField(TEXT("mass_kg"), Next.MassKg) ||
				!(*Item)->TryGetNumberField(TEXT("wheelbase_m"), Next.WheelbaseM) || !(Next.WheelbaseM > 0.) ||
				!(*Item)->TryGetNumberField(TEXT("propeller_m"), Next.PropellerM) ||
				!(*Item)->TryGetNumberField(TEXT("body_height_m"), Next.BodyHeightM) ||
				!(*Item)->TryGetNumberField(TEXT("hover_throttle"), Next.HoverThrottle)) return {};
			Out.Add(MoveTemp(Next));
		}
		return Out;
	}

	TSharedPtr<FJsonObject> X650Settings(const FSession& Session) { return AircraftSettings(TEXT("x650"), Session); }

	TSharedPtr<FJsonObject> AircraftSettings(const FString& Name, const FSession& Session)
	{
		if (Session.Instance < 0 || Session.Instance > 99 || Session.StartNed.ContainsNaN()) return nullptr;

		const TSharedPtr<FJsonObject> Settings = ReadResource(TEXT("x650.json"));
		if (!Settings) return nullptr;
		const TSharedPtr<FJsonObject>*Vehicles, *Vehicle, *Px4, *Cameras;
		if (!Settings->TryGetObjectField(TEXT("Vehicles"), Vehicles) || !(*Vehicles)->TryGetObjectField(TEXT("x650"), Vehicle) ||
			!(*Vehicle)->TryGetObjectField(TEXT("Px4"), Px4) || !(*Vehicle)->TryGetObjectField(TEXT("Cameras"), Cameras)) return nullptr;

		bool bKnown = false;
		for (const TSharedPtr<FJsonValue>& Value : ReadAircraft())
		{
			const TSharedPtr<FJsonObject>*Item, *Changes;
			FString Found;
			if (!Value->TryGetObject(Item) || !(*Item)->TryGetStringField(TEXT("name"), Found) ||
				!Found.Equals(Name, ESearchCase::CaseSensitive) || !(*Item)->TryGetObjectField(TEXT("settings"), Changes)) continue;
			Merge(**Vehicle, **Changes);
			bKnown = true;
		}
		if (!bKnown) return nullptr;

		auto Offset = [&](FJsonObject& Object, const TCHAR* Port)
		{
			Object.SetNumberField(Port, Object.GetNumberField(Port) + Session.Instance);
		};
		Offset(*Settings, TEXT("ApiServerPort"));
		Offset(**Vehicle, TEXT("TcpPort"));
		Offset(**Vehicle, TEXT("ControlPortLocal"));
		Offset(**Vehicle, TEXT("ControlPortRemote"));
		(*Px4)->SetNumberField(TEXT("Instance"), Session.Instance);
		(*Px4)->SetBoolField(TEXT("GroundStationLink"), Session.bGroundStation);
		(*Vehicle)->SetNumberField(TEXT("X"), Session.StartNed.X);
		(*Vehicle)->SetNumberField(TEXT("Y"), Session.StartNed.Y);
		(*Vehicle)->SetNumberField(TEXT("Z"), Session.StartNed.Z);
		if (!Session.bCameras)
		{
			(*Cameras)->RemoveField(TEXT("d455"));
			(*Cameras)->RemoveField(TEXT("d455_color"));
		}
		const TSharedPtr<FJsonObject> Flown = *Vehicle;
		(*Vehicles)->RemoveField(TEXT("x650"));
		(*Vehicles)->SetObjectField(Name, Flown);
		return Settings;
	}

	void UseSettings(const TSharedRef<FJsonObject>& Settings)
	{
		FString Text;
		FJsonSerializer::Serialize(Settings, TJsonWriterFactory<>::Create(&Text));
		ASimHUD::SetSettingsOverride(Text);
	}
}
