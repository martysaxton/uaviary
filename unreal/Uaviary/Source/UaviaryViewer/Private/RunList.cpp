#include "UaviaryViewer.h"

#include "Dom/JsonObject.h"
#include "HAL/FileManager.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Recording.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"

namespace
{
	UaviaryViewer::FRun Describe(const FString& Folder, const FString& Title)
	{
		UaviaryViewer::FRun Run;
		Run.Folder = Folder;
		Run.Title = Title;
		FRecording Header;
		if (FRecording::ReadHeader(Folder, Header, Run.Problem))
		{
			Run.StartedUtc = Header.StartedUtc;
			Run.Status = Header.Status;
			for (const TCHAR* Name : {TEXT("track.csv"), TEXT("commands.jsonl"), TEXT("decisions.jsonl")})
			{
				if (Run.Problem.IsEmpty() && !FPaths::FileExists(Folder / Name))
				{
					Run.Problem = FString::Printf(TEXT("missing: %s"), Name);
				}
			}
		}
		return Run;
	}
}

bool UaviaryViewer::ListSamples(const FString& SamplesFile, TArray<FRun>& Out, FString& Error)
{
	Out.Reset();
	FString Text;
	if (!FFileHelper::LoadFileToString(Text, *SamplesFile, FFileHelper::EHashOptions::None, FILEREAD_Silent))
	{
		Error = TEXT("missing: samples.json");
		return false;
	}
	TSharedPtr<FJsonObject> List;
	const TArray<TSharedPtr<FJsonValue>>* Runs = nullptr;
	int32 Schema = 0;
	FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Text), List);
	bool bValid = List && List->TryGetNumberField(TEXT("schema"), Schema) && Schema == 1 && List->TryGetArrayField(TEXT("runs"), Runs);
	for (int32 I = 0; bValid && I < Runs->Num(); ++I)
	{
		const TSharedPtr<FJsonObject>* Item = nullptr;
		FString Folder, Title;
		bValid = (*Runs)[I]->TryGetObject(Item) && (*Item)->TryGetStringField(TEXT("folder"), Folder) && (*Item)->TryGetStringField(TEXT("title"), Title)
			&& !Folder.IsEmpty() && FPaths::GetCleanFilename(Folder) == Folder && Folder != TEXT("..");
		if (bValid)
		{
			Out.Add(Describe(FPaths::GetPath(SamplesFile) / Folder, Title));
		}
	}
	if (!bValid)
	{
		Out.Reset();
		Error = TEXT("damaged: samples.json");
	}
	return bValid;
}

TArray<UaviaryViewer::FRun> UaviaryViewer::ListFlights(const FString& Folder)
{
	if (Folder.IsEmpty())
	{
		return {};
	}
	TArray<FString> Names;
	IFileManager::Get().FindFiles(Names, *(Folder / TEXT("*")), false, true);
	TArray<FRun> Runs;
	for (const FString& Name : Names)
	{
		if (FPaths::FileExists(Folder / Name / TEXT("recording.json")))
		{
			Runs.Add(Describe(Folder / Name, Name));
		}
	}
	// The times are all UTC in one format, so their text sorts as they do.
	Runs.StableSort([](const FRun& A, const FRun& B) { return A.StartedUtc > B.StartedUtc; });
	return Runs;
}
