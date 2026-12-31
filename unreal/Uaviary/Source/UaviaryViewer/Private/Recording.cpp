#include "Recording.h"

#include "Algo/BinarySearch.h"
#include "Dom/JsonObject.h"
#include "Misc/Base64.h"
#include "Misc/DefaultValueHelper.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"

THIRD_PARTY_INCLUDES_START
#include <openssl/sha.h>
THIRD_PARTY_INCLUDES_END

namespace
{
	constexpr double DecisionLastsS = 1.;
	const TCHAR* const HeaderName = TEXT("recording.json");
	const TCHAR* const DataFiles[] = {TEXT("track.csv"), TEXT("commands.jsonl"), TEXT("decisions.jsonl")};
	const TCHAR* const TrackColumns = TEXT("sim_ns,north,east,down,qw,qx,qy,qz,v_north,v_east,v_down");

	TSharedPtr<FJsonObject> ParseJson(const FString& Text)
	{
		TSharedPtr<FJsonObject> Object;
		FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Text), Object);
		return Object;
	}

	bool ReadTime(const FJsonObject& Object, double& Seconds)
	{
		int64 Nanoseconds = 0;
		const bool bFound = Object.TryGetNumberField(TEXT("sim_ns"), Nanoseconds);
		Seconds = Nanoseconds * 1e-9;
		return bFound;
	}

	bool ParseTrack(const TArray<FString>& Lines, FRecording& Out)
	{
		if (Lines.Num() < 2 || Lines[0] != TrackColumns)
		{
			return false;
		}
		TArray<FString> Cells;
		for (int32 Line = 1; Line < Lines.Num(); ++Line)
		{
			if (Lines[Line].ParseIntoArray(Cells, TEXT(","), false) != 11)
			{
				return false;
			}
			double V[11];
			for (int32 I = 0; I < 11; ++I)
			{
				if (!FDefaultValueHelper::ParseDouble(Cells[I], V[I]) || !FMath::IsFinite(V[I]))
				{
					return false;
				}
			}
			FQuat Attitude(V[5], V[6], V[7], V[4]);
			if (Attitude.SizeSquared() < .5 || (Out.Times.Num() && V[0] * 1e-9 <= Out.Times.Last()))
			{
				return false;
			}
			Out.Times.Add(V[0] * 1e-9);
			Out.Positions.Add({V[1], V[2], V[3]});
			Out.Attitudes.Add(Attitude.GetNormalized());
			Out.Velocities.Add({V[8], V[9], V[10]});
		}
		return true;
	}

	bool ParseCommand(const FJsonObject& Object, FCommandReport& Out)
	{
		FString Phase;
		if (!ReadTime(Object, Out.T) || !Object.TryGetStringField(TEXT("command"), Out.Name) || !Object.TryGetStringField(TEXT("phase"), Phase))
		{
			return false;
		}
		Out.bResult = Phase == TEXT("result");
		Object.TryGetBoolField(TEXT("ok"), Out.bOk);
		return true;
	}

	bool ParseDecision(const FJsonObject& Object, FDecision& Out)
	{
		const TArray<TSharedPtr<FJsonValue>>* Velocity = nullptr;
		if (!ReadTime(Object, Out.T) || !Object.TryGetArrayField(TEXT("velocity_ned_m_s"), Velocity) || Velocity->Num() != 3
			|| !(*Velocity)[0]->TryGetNumber(Out.VelocityNed.X) || !(*Velocity)[1]->TryGetNumber(Out.VelocityNed.Y)
			|| !(*Velocity)[2]->TryGetNumber(Out.VelocityNed.Z))
		{
			return false;
		}
		const TSharedPtr<FJsonObject>* Depth = nullptr;
		if (!Object.TryGetObjectField(TEXT("depth"), Depth))
		{
			return true;
		}
		FString Text;
		TArray<uint8> Bytes;
		if (!(*Depth)->TryGetNumberField(TEXT("width"), Out.Width) || !(*Depth)->TryGetNumberField(TEXT("height"), Out.Height)
			|| !(*Depth)->TryGetStringField(TEXT("depth_mm"), Text) || !FBase64::Decode(Text, Bytes)
			|| !FMath::IsWithinInclusive(Out.Width, 1, 640) || !FMath::IsWithinInclusive(Out.Height, 1, 640)
			|| Bytes.Num() != 2 * Out.Width * Out.Height)
		{
			return false;
		}
		Out.Depth.SetNumUninitialized(Out.Width * Out.Height);
		for (int32 I = 0; I < Out.Depth.Num(); ++I)
		{
			Out.Depth[I] = Bytes[2 * I] | Bytes[2 * I + 1] << 8;
		}
		return true;
	}

	/** Index of the last record at or before T, and how far T is towards the next one. */
	int32 Before(const TArray<double>& Times, double T, double& Share)
	{
		const int32 I = FMath::Clamp(Algo::UpperBound(Times, T) - 1, 0, Times.Num() - 1);
		Share = Times.IsValidIndex(I + 1) ? FMath::Clamp((T - Times[I]) / (Times[I + 1] - Times[I]), 0., 1.) : 0.;
		return I;
	}
}

FString FRecording::Sha256(TConstArrayView<uint8> Bytes)
{
	uint8 Digest[SHA256_DIGEST_LENGTH];
	SHA256(Bytes.GetData(), Bytes.Num(), Digest);
	return BytesToHexLower(Digest, SHA256_DIGEST_LENGTH);
}

bool FRecording::ReadHeader(const FString& Folder, FRecording& Out, FString& Error)
{
	FString Text;
	if (!FFileHelper::LoadFileToString(Text, *(Folder / HeaderName), FFileHelper::EHashOptions::None, FILEREAD_Silent))
	{
		Error = FString::Printf(TEXT("missing: %s"), HeaderName);
		return false;
	}
	const TSharedPtr<FJsonObject> Header = ParseJson(Text);
	int32 Schema = 0;
	if (Header && Header->TryGetNumberField(TEXT("schema"), Schema) && Schema != 1)
	{
		Error = FString::Printf(TEXT("%s was made by a newer version of Uaviary"), HeaderName);
		return false;
	}
	const TArray<TSharedPtr<FJsonValue>>* Touches = nullptr;
	if (Schema != 1 || !Header->TryGetStringField(TEXT("run_id"), Out.RunId) || !Header->TryGetStringField(TEXT("vehicle"), Out.Vehicle)
		|| !Header->TryGetStringField(TEXT("started_utc"), Out.StartedUtc) || !Header->TryGetStringField(TEXT("status"), Out.Status)
		|| !Header->TryGetNumberField(TEXT("body_height_m"), Out.BodyHeight) || !Header->TryGetNumberField(TEXT("wheelbase_m"), Out.Wheelbase)
		|| !(Out.BodyHeight > 0.) || !(Out.Wheelbase > 0.) || !Header->TryGetArrayField(TEXT("contacts"), Touches))
	{
		Error = FString::Printf(TEXT("damaged: %s: a part is missing"), HeaderName);
		return false;
	}
	Header->TryGetStringField(TEXT("reason"), Out.Reason);
	for (const TSharedPtr<FJsonValue>& Value : *Touches)
	{
		const TSharedPtr<FJsonObject>* Item = nullptr;
		FContact Contact;
		if (!Value->TryGetObject(Item) || !ReadTime(**Item, Contact.T) || !(*Item)->TryGetStringField(TEXT("object"), Contact.Object))
		{
			Error = FString::Printf(TEXT("damaged: %s: a contact is not valid"), HeaderName);
			return false;
		}
		Out.Contacts.Add(MoveTemp(Contact));
	}
	const TSharedPtr<FJsonObject>* Files = nullptr;
	if (!Header->TryGetObjectField(TEXT("files"), Files))
	{
		Error = FString::Printf(TEXT("damaged: %s: a part is missing"), HeaderName);
		return false;
	}
	for (const TCHAR* Name : DataFiles)
	{
		(*Files)->TryGetStringField(Name, Out.Digests.Add(Name));
	}
	const TSharedPtr<FJsonObject>* Course = nullptr;
	if (!Header->HasTypedField<EJson::Null>(TEXT("course")))
	{
		if (!Header->TryGetObjectField(TEXT("course"), Course))
		{
			Error = FString::Printf(TEXT("damaged: %s: the course is not valid"), HeaderName);
			return false;
		}
		FString Json, Why;
		const TSharedRef<TJsonWriter<>> Writer = TJsonWriterFactory<>::Create(&Json);
		FJsonSerializer::Serialize(Course->ToSharedRef(), Writer);
		if (!Uaviary::ParseCourse(Json, Out.Course.Emplace(), Why))
		{
			Error = FString::Printf(TEXT("damaged: %s: %s"), HeaderName, *Why);
			return false;
		}
	}
	return true;
}

TSharedPtr<FRecording> FRecording::Read(const FString& Folder, FString& Error)
{
	const TSharedRef<FRecording> Flight = MakeShared<FRecording>();
	if (!ReadHeader(Folder, *Flight, Error))
	{
		return nullptr;
	}
	auto Load = [&](const TCHAR* Name, TFunctionRef<bool(const TArray<FString>&)> Parse)
	{
		TArray<uint8> Bytes;
		if (!FFileHelper::LoadFileToArray(Bytes, *(Folder / Name), FILEREAD_Silent))
		{
			Error = FString::Printf(TEXT("missing: %s"), Name);
			return false;
		}
		if (Sha256(Bytes) != Flight->Digests[Name])
		{
			Error = FString::Printf(TEXT("damaged: %s: it is not the file that was recorded"), Name);
			return false;
		}
		TArray<FString> Lines;
		FString(FUTF8ToTCHAR(reinterpret_cast<const ANSICHAR*>(Bytes.GetData()), Bytes.Num())).ParseIntoArrayLines(Lines);
		if (!Parse(Lines))
		{
			Error = FString::Printf(TEXT("damaged: %s: a line is not valid"), Name);
			return false;
		}
		return true;
	};
	auto Objects = [](const TArray<FString>& Lines, auto& Out, auto Parse)
	{
		for (const FString& Line : Lines)
		{
			const TSharedPtr<FJsonObject> Object = ParseJson(Line);
			if (!Object || !Parse(*Object, Out.AddDefaulted_GetRef()))
			{
				return false;
			}
		}
		return true;
	};
	const bool bRead = Load(TEXT("track.csv"), [&](const TArray<FString>& Lines) { return ParseTrack(Lines, *Flight); })
		&& Load(TEXT("commands.jsonl"), [&](const TArray<FString>& Lines) { return Objects(Lines, Flight->Commands, ParseCommand); })
		&& Load(TEXT("decisions.jsonl"), [&](const TArray<FString>& Lines) { return Objects(Lines, Flight->Decisions, ParseDecision); });
	return bRead ? TSharedPtr<FRecording>(Flight) : nullptr;
}

FVector FRecording::Position(double T) const
{
	double Share;
	const int32 I = Before(Times, T, Share);
	return Share > 0. ? FMath::Lerp(Positions[I], Positions[I + 1], Share) : Positions[I];
}

FQuat FRecording::Attitude(double T) const
{
	double Share;
	const int32 I = Before(Times, T, Share);
	return Share > 0. ? FQuat::Slerp(Attitudes[I], Attitudes[I + 1], Share) : Attitudes[I];
}

FVector FRecording::Velocity(double T) const
{
	double Share;
	const int32 I = Before(Times, T, Share);
	return Share > 0. ? FMath::Lerp(Velocities[I], Velocities[I + 1], Share) : Velocities[I];
}

int32 FRecording::Decision(double T) const
{
	const int32 I = Algo::UpperBoundBy(Decisions, T, &FDecision::T) - 1;
	return I >= 0 && T - Decisions[I].T <= DecisionLastsS ? I : INDEX_NONE;
}

double FRecording::StepDecision(double T, bool bBack) const
{
	constexpr double Same = 1e-6;
	const int32 I = bBack ? Algo::LowerBoundBy(Decisions, T - Same, &FDecision::T) - 1 : Algo::UpperBoundBy(Decisions, T + Same, &FDecision::T);
	return Decisions.IsValidIndex(I) ? Decisions[I].T : T;
}

FString FRecording::Phase(double T) const
{
	const int32 I = Algo::UpperBoundBy(Commands, T, &FCommandReport::T) - 1;
	if (I < 0)
	{
		return TEXT("before the first command");
	}
	const FCommandReport& Report = Commands[I];
	return Report.Name + (!Report.bResult ? TEXT(" is running") : Report.bOk ? TEXT(" is done") : TEXT(" was refused"));
}

TOptional<double> FRecording::Clearance(const FVector& Position) const
{
	TOptional<double> Nearest;
	if (Course)
	{
		const FVector Centre = Position - FVector(0., 0., BodyHeight);
		for (const Uaviary::FSphere& Sphere : Course->Spheres)
		{
			Nearest = FMath::Min(Nearest.Get(TNumericLimits<double>::Max()), FVector::Dist(Centre, Sphere.PositionNed) - Sphere.Radius);
		}
	}
	return Nearest;
}

TOptional<double> FRecording::LowestClearance() const
{
	TOptional<double> Best;
	double Lowest = TNumericLimits<double>::Max();
	for (int32 I = 0; I < Times.Num(); ++I)
	{
		const TOptional<double> Here = Clearance(Positions[I]);
		if (Here && *Here < Lowest)
		{
			Lowest = *Here;
			Best = Times[I];
		}
	}
	return Best;
}

const FContact* FRecording::FirstContact() const
{
	// A flight that starts and ends well touches the ground, so the ground counts only from a finished takeoff to the next landing.
	auto InTheAir = [this](double T)
	{
		bool bFlying = false;
		for (const FCommandReport& Report : Commands)
		{
			if (Report.T > T)
			{
				break;
			}
			if (Report.Name == TEXT("takeoffAsync") && Report.bResult)
			{
				bFlying = true;
			}
			else if (Report.Name == TEXT("landAsync"))
			{
				bFlying = false;
			}
		}
		return bFlying;
	};
	return Contacts.FindByPredicate([&](const FContact& Contact) { return (Course && Contact.Object.StartsWith(TEXT("Sphere"))) || InTheAir(Contact.T); });
}
