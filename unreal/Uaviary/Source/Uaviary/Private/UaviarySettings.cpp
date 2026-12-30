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
	TSharedPtr<FJsonObject> X650Settings(const FSession& Session)
	{
		if (Session.Instance < 0 || Session.Instance > 99 || Session.StartNed.ContainsNaN()) return nullptr;

		const TSharedPtr<IPlugin> Plugin = IPluginManager::Get().FindPlugin(TEXT("Uaviary"));
		FString Text;
		TSharedPtr<FJsonObject> Settings;
		if (!Plugin || !FFileHelper::LoadFileToString(Text, *FPaths::Combine(Plugin->GetBaseDir(), TEXT("Resources/x650.json"))) ||
			!FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Text), Settings) || !Settings) return nullptr;
		const TSharedPtr<FJsonObject>*Vehicles, *Vehicle, *Px4, *Cameras;
		if (!Settings->TryGetObjectField(TEXT("Vehicles"), Vehicles) || !(*Vehicles)->TryGetObjectField(TEXT("x650"), Vehicle) ||
			!(*Vehicle)->TryGetObjectField(TEXT("Px4"), Px4) || !(*Vehicle)->TryGetObjectField(TEXT("Cameras"), Cameras)) return nullptr;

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
		return Settings;
	}

	void UseSettings(const TSharedRef<FJsonObject>& Settings)
	{
		FString Text;
		FJsonSerializer::Serialize(Settings, TJsonWriterFactory<>::Create(&Text));
		ASimHUD::SetSettingsOverride(Text);
	}
}
