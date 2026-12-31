#pragma once

#include "Misc/AutomationTest.h"

#if WITH_DEV_AUTOMATION_TESTS
#include "HAL/FileManager.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Recording.h"

/** A small made-up flight: a second at rest, up 2 m, 10 m north past two spheres, down, and a second at rest. */
namespace ViewerTests
{
	inline constexpr EAutomationTestFlags Flags = EAutomationTestFlags::EditorContext | EAutomationTestFlags::ProductFilter;
	inline constexpr double StartS = 4., EndS = 13.;

	struct FSampleFlight
	{
		bool bCourse = true, bDecisions = true;
		FString Started = TEXT("2027-01-01T12:00:00.000+00:00");
		double Wheelbase = .65;
		TArray<TPair<double, FString>> Contacts;

		static FVector Position(double T)
		{
			const double Up = FMath::Clamp(T - 5., 0., 1.) - FMath::Clamp(T - 11., 0., 1.);
			return FVector(2. * FMath::Clamp(T - 6., 0., 5.), 0., -2. * Up);
		}

		static FString Ns(double T)
		{
			return FString::Printf(TEXT("%lld"), FMath::RoundToInt64(T * 1000.) * 1000000);
		}

		FString Track() const
		{
			FString Text = TEXT("sim_ns,north,east,down,qw,qx,qy,qz,v_north,v_east,v_down\n");
			for (int32 I = 0; I <= 180; ++I)
			{
				const double T = StartS + I * .05;
				const FVector P = Position(T), V = (Position(T + .025) - Position(T - .025)) / .05;
				// Facing east.
				Text += FString::Printf(TEXT("%s,%.6g,%.6g,%.6g,0.707107,0,0,0.707107,%.6g,%.6g,%.6g\n"), *Ns(T), P.X, P.Y, P.Z, V.X, V.Y, V.Z);
			}
			return Text;
		}

		FString Commands() const
		{
			FString Text;
			auto Add = [&](const TCHAR* Name, double From, double To)
			{
				Text += FString::Printf(TEXT("{\"sim_ns\":%s,\"command\":\"%s\",\"phase\":\"request\",\"args\":{}}\n"), *Ns(From), Name);
				Text += FString::Printf(TEXT("{\"sim_ns\":%s,\"command\":\"%s\",\"phase\":\"result\",\"ok\":true}\n"), *Ns(To), Name);
			};
			Add(TEXT("takeoffAsync"), 5., 6.);
			Add(TEXT("landAsync"), 11., 12.);
			return Text;
		}

		FString Decisions() const
		{
			FString Text;
			for (int32 I = 0; bDecisions && I < 10; ++I)
			{
				// A picture of 1500 mm beside 3000 mm.
				Text += FString::Printf(TEXT("{\"sim_ns\":%s,\"velocity_ned_m_s\":[2.0,0.25,-0.5],\"depth\":{\"width\":2,\"height\":1,\"depth_mm\":\"3AW4Cw==\"}}\n"),
					*Ns(6. + .5 * I));
			}
			return Text;
		}

		static bool Save(const FString& File, const FString& Text)
		{
			return FFileHelper::SaveStringToFile(Text, *File, FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
		}

		static FString Digest(const FString& Text)
		{
			const FTCHARToUTF8 Bytes(*Text);
			return FRecording::Sha256(MakeArrayView(reinterpret_cast<const uint8*>(Bytes.Get()), Bytes.Length()));
		}

		void Write(const FString& Folder) const
		{
			WriteWith(Folder, Track());
		}

		/** With other contents for the track, but the right digest for them. */
		void WriteWith(const FString& Folder, const FString& TrackText) const
		{
			IFileManager::Get().DeleteDirectory(*Folder, false, true);
			FString Touches;
			for (const auto& [T, Object] : Contacts)
			{
				Touches += FString::Printf(TEXT("%s{\"sim_ns\": %s, \"object\": \"%s\"}"), Touches.IsEmpty() ? TEXT("") : TEXT(", "), *Ns(T), *Object);
			}
			const FString Course = TEXT(R"({"schema": 1, "seed": 1, "settings": {"length_m": 10, "width_m": 16, "height_m": 8},
				"spheres": [{"position_ned_m": [5, 2, -2.2], "radius_m": 1}, {"position_ned_m": [8, -1.5, -2.2], "radius_m": 1}]})");
			Save(Folder / TEXT("track.csv"), TrackText);
			Save(Folder / TEXT("commands.jsonl"), Commands());
			Save(Folder / TEXT("decisions.jsonl"), Decisions());
			Save(Folder / TEXT("recording.json"), FString::Printf(TEXT(R"({"schema": 1, "run_id": "sample", "vehicle": "x650", "platform": "windows-x64",
				"started_utc": "%s", "status": "%s", "reason": %s, "course": %s, "body_height_m": 0.2, "wheelbase_m": %g, "contacts": [%s],
				"files": {"track.csv": "%s", "commands.jsonl": "%s", "decisions.jsonl": "%s"}})"),
				*Started, Contacts.IsEmpty() ? TEXT("pass") : TEXT("fail"), Contacts.IsEmpty() ? TEXT("null") : TEXT("\"the vehicle touched Sphere1\""),
				bCourse ? *Course : TEXT("null"), Wheelbase, *Touches, *Digest(TrackText), *Digest(Commands()), *Digest(Decisions())));
		}
	};

	inline FString Folder(const TCHAR* Name)
	{
		return FPaths::ConvertRelativePathToFull(FPaths::AutomationTransientDir() / TEXT("UaviaryViewer") / Name);
	}

	inline const TCHAR* const Files[] = {TEXT("recording.json"), TEXT("track.csv"), TEXT("commands.jsonl"), TEXT("decisions.jsonl")};
}
#endif
